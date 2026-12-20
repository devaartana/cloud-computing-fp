#!/usr/bin/env python3
"""Send bounded HTTP GET traffic directly to an application. No CLI or control plane required."""

import argparse
import csv
import http.client
import json
import math
import os
import signal
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

# Phase, target requests per second, seconds. Keep probing during recovery.
REPORT = [("Baseline", 5, 30), ("Medium", 30, 60), ("High", 50, 120), ("Recovery", 1, 360)]
LIVE = [("Baseline", 5, 10), ("High", 50, 60), ("Recovery", 1, 180)]
WORKERS = 8
INTERVAL = 10


def utc(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def target(value):
    try:
        url = urlsplit(value)
        if (url.scheme in ("http", "https") and url.hostname and url.port != 0
                and url.username is None and not url.query and not url.fragment
                and not any(c.isspace() for c in value)):
            return url
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("Provide an HTTP(S) URL without credentials, query or fragment.")


def request(url):
    """Do not follow redirects, retry failures, or send login credentials."""
    client = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    conn = client(url.hostname, url.port, timeout=4.5)
    start = time.monotonic()
    error = ""
    try:
        conn.request("GET", url.path or "/login")
        response = conn.getresponse()
        response.read()
        code = response.status
    except (OSError, http.client.HTTPException) as exc:
        code, error = 0, type(exc).__name__
    finally:
        conn.close()
    return start, code, round((time.monotonic() - start) * 1000, 1), error


def collect(url, plan, folder):
    """Schedule against a monotonic clock. Never queue a backlog during outages."""
    started, clock = time.time(), time.monotonic()
    windows, pending, results = [], {}, []
    skipped = 0
    interrupted = False

    def record(job):
        phase = pending.pop(job)
        stamp, code, latency, error = job.result()
        elapsed = stamp - clock
        results.append((elapsed, code, latency))
        writer.writerow([utc(started + elapsed), phase, code, latency, int(200 <= code < 300), error])

    with (folder / "client.csv").open("w", newline="") as file, ThreadPoolExecutor(WORKERS) as pool:
        writer = csv.writer(file)
        writer.writerow(["utc", "phase", "http", "latencyMs", "valid", "error"])
        offset = 0
        try:
            for phase, rate, duration in plan:
                print(f"{phase} · target {rate} RPS for {duration}s", flush=True)
                windows.append((phase, rate, offset, offset + duration))
                for i in range(duration * rate):
                    due = clock + offset + i / rate
                    time.sleep(max(0, due - time.monotonic()))
                    for job in list(pending):
                        if job.done():
                            record(job)
                    if i % (rate * INTERVAL) == 0:
                        file.flush()
                        failed = sum(not 200 <= code < 300 for _, code, _ in results)
                        print(f"  +{offset + i // rate:3d}s · {len(results)-failed} OK · {failed} failed · "
                              f"{len(pending)} in flight · {skipped} skipped", flush=True)
                    if len(pending) >= WORKERS or time.monotonic() - due >= 1 / rate:
                        skipped += 1
                    else:
                        pending[pool.submit(request, url)] = phase
                offset += duration
            time.sleep(max(0, clock + offset - time.monotonic()))
        except KeyboardInterrupt:
            interrupted = True
            stopped = time.monotonic() - clock
            print("Interrupted. Saving partial evidence.", flush=True)
        for job in list(pending):
            record(job)
    if interrupted and windows:
        phase, rate, begin, end = windows[-1]
        windows[-1] = phase, rate, begin, min(end, stopped)
    return started, windows, sorted(results), skipped, interrupted


def summary(rows, duration):
    count = len(rows)
    ok = sum(200 <= code < 300 for _, code, _ in rows)
    latencies = sorted(ms for _, _, ms in rows)
    return dict(attempts=count, ok=ok, failed=count - ok,
                clientRps=round(count / duration, 2), successRps=round(ok / duration, 2),
                errorPct=round(100 * (count - ok) / count, 2) if count else None,
                p95Ms=latencies[math.ceil(.95 * count) - 1] if count else None)


def summarize(windows, results, started):
    phases, intervals = [], []
    for phase, rate, begin, end in windows:
        if end <= begin:
            continue
        rows = [r for r in results if begin <= r[0] < end]
        phases.append(dict(phase=phase, targetRps=rate, start=utc(started + begin),
                           end=utc(started + end), **summary(rows, end - begin)))
        for t in range(begin, math.ceil(end), INTERVAL):
            stop = min(t + INTERVAL, end)
            batch = [r for r in rows if t <= r[0] < stop]
            intervals.append(dict(utc=utc(started + t), elapsed=t, duration=round(stop-t, 3),
                                  phase=phase, targetRps=rate, **summary(batch, stop - t)))
    return phases, intervals


def graph(path, intervals):
    """Plot only observed client metrics. Empty latency/error intervals stay blank."""
    total = intervals[-1]["elapsed"] + intervals[-1]["duration"]
    if total <= 0:
        return
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="675" viewBox="0 0 1000 675" '
           'font-family="Arial, sans-serif" fill="#152c47"><rect width="100%" height="100%" fill="white"/>']

    def label(x, y, text, size=14, anchor="start"):
        svg.append(f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{anchor}">{text}</text>')

    def x(t):
        return round(95 + 850 * t / total, 2)

    label(40, 39, "Taskspace · Direct HTTP stress test", 25)
    label(40, 66, f'{intervals[0]["utc"]}   /   Client observations only   /   Shading = medium and high load')
    for i, (field, title, color, minimum) in enumerate([
        ("clientRps", "Client attempts per second   ·   dashed line = target", "#007566", 50),
        ("p95Ms", "P95 request duration (ms)", "#244dbe", 1),
        ("errorPct", "Failed requests (%)", "#b64620", 100),
    ]):
        top = 115 + 175 * i
        peak = max(minimum, max(row[field] or 0 for row in intervals))
        step = math.ceil(peak / 5)
        label(40, top - 12, title, 17)
        for row in intervals:
            if row["phase"] in ("Medium", "High"):
                a, b = x(row["elapsed"]), x(row["elapsed"] + row["duration"])
                svg.append(f'<rect x="{a}" y="{top}" width="{b-a:.2f}" height="120" fill="#eef2f8"/>')
        for j in range(6):
            y = top + 120 - j * 24
            svg.append(f'<path d="M95 {y}H945" stroke="#dae1eb"/>')
            label(80, y + 5, j * step, 13, "end")
        previous = None
        for row in intervals:
            a, b = x(row["elapsed"]), x(row["elapsed"] + row["duration"])
            if row[field] is None:
                previous = None
                continue
            y = top + 120 - row[field] * 24 / step
            previous = y if previous is None else previous
            svg.append(f'<path d="M{a} {previous:.2f}V{y:.2f}H{b}" fill="none" stroke="{color}" stroke-width="3"/>')
            previous = y
            if i == 0:
                target_y = top + 120 - row["targetRps"] * 24 / step
                svg.append(f'<path d="M{a} {target_y}H{b}" stroke="#172339" stroke-dasharray="5 4"/>')
    for j in range(7):
        t = j * total / 6
        label(x(t), 612, f"{round(t, 1):g}s", 13, "middle")
    label(40, 651, "Elapsed time   /   10-second intervals   /   Router RPS and VM counts were not measured.")
    path.write_text("\n".join(svg + ["</svg>"]), encoding="utf-8")


def save(folder, started, windows, results, skipped, interrupted):
    phases, intervals = summarize(windows, results, started)
    ok = sum(200 <= code < 300 for _, code, _ in results)
    status = "INTERRUPTED" if interrupted else "COMPLETED" if ok else "NO_SUCCESS"
    data = dict(status=status, started=utc(started), ended=utc(time.time()), attempts=len(results),
                ok=ok, failed=len(results)-ok, skipped=skipped, phases=phases,
                httpCounts=dict(Counter(code for _, code, _ in results)),
                routerRps=None, vmCount=None, scalingVerified=False)
    (folder / "hasil.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    if intervals:
        with (folder / "stress.csv").open("w", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=intervals[0].keys())
            writer.writeheader()
            writer.writerows(intervals)
        graph(folder / "stress.svg", intervals)
    lines = ["# Taskspace · Direct HTTP stress test", "",
             f"{status} · {data['started']} to {data['ended']} UTC", "",
             f"{ok} successful, {len(results)-ok} failed, {skipped} skipped.", "",
             "The workload assumes 1–3 VMs at 20 RPS per VM. No infrastructure settings were read or changed.",
             "Client measurements cannot verify router throughput, VM count or autoscaling decisions.", "",
             "| Phase | Target RPS | Client RPS | Successful RPS | Failed | P95 (ms) |",
             "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for p in phases:
        latency = p["p95Ms"] if p["p95Ms"] is not None else "—"
        lines.append(f"| {p['phase']} | {p['targetRps']} | {p['clientRps']} | "
                     f"{p['successRps']} | {p['failed']} | {latency} |")
    if (folder / "stress.svg").exists():
        lines += ["", "![Client observations](stress.svg)"]
    lines += ["", "HTTP 2xx counts as success. Code 0 means no complete HTTP response. "
              "P95 includes failures. Skipped slots did not launch a request."]
    (folder / "laporan.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{status} · {ok} OK · {len(results)-ok} failed · {skipped} skipped")
    return 130 if interrupted else 0 if ok else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, type=target,
                        help="application URL (uses /login if the path is omitted)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--run", action="store_true", help="full report (default, 9 min 30 s)")
    mode.add_argument("--live", action="store_true", help="short presentation (4 min 10 s)")
    args = parser.parse_args()
    root = Path(os.getenv("EVIDENCE_DIR") or Path(__file__).resolve().parents[1] / "evidence" / "saas")
    name = utc(time.time()).replace(":", "-").replace(".", "-") + "-stress-" + uuid4().hex[:5]
    folder = root / name
    folder.mkdir(mode=0o700, parents=True)
    print("Evidence", folder, flush=True)
    print("Direct GET only · assumed 1–3 VMs at 20 RPS each · no control plane calls", flush=True)
    return save(folder, *collect(args.url, LIVE if args.live else REPORT, folder))


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    raise SystemExit(main())
