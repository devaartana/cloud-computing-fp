#!/usr/bin/env python3
"""Run the Taskspace autoscaling demo using the tenant's paas CLI."""

import argparse
import csv
import http.client
import json
import os
import re
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from scale_report import chart, events, report, samples, save_json, seconds, utc

APP = "saas"
DATABASE = "saas-db"
RULE = {"min": 1, "max": 3, "rps": 20}
PROFILES = {"report": [(30, 60), (50, 120)], "live": [(50, 60)]}
ROOT = Path(__file__).resolve().parents[1]


def paas(*args):
    try:
        return subprocess.run(
            ["paas", *args], check=True, capture_output=True, text=True,
            timeout=180 if args[0] in ("autoscale", "scale") else 30,
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"paas {args[0]} failed. Check CLI login and connectivity.") from exc


def info():
    return json.loads(paas("info", APP, "--json"))


def validate(app):
    if app["name"] != APP or app["database"] != DATABASE:
        raise ValueError(f"Expected {APP} attached to {DATABASE}.")
    if not app["replicas"] or any(r["status"] != "running" for r in app["replicas"]):
        raise ValueError("All replicas must be running.")
    url = urlsplit(app["url"])
    if (url.scheme not in ("http", "https") or not url.hostname or url.username is not None
            or url.path not in ("", "/") or url.query or url.fragment):
        raise ValueError("Expected an HTTP(S) origin without credentials.")
    if app["autoscale"] not in (None, RULE):
        raise ValueError("A different policy is active. Leaving it unchanged.")


def snapshot(app, folder):
    hosts = {}

    def alias(container):
        host = (container or {}).get("host")
        return hosts.setdefault(host, f"host-{len(hosts)+1}") if host else None

    tag = re.search(r":([a-f0-9]{7,64})$", app.get("image", ""))
    data = {key: app.get(key) for key in ("release", "port", "cpus", "memoryMb", "autoscale")}
    data.update(utc=utc(time.time()), app=APP, dbAttached=True, tag=tag[1] if tag else None,
                readinessProbe=app.get("healthPath") == "/api/health?ready=1",
                routerHost=alias(app.get("router")),
                replicas=[dict(host=alias(r), running=True, release=r.get("release"))
                          for r in app["replicas"]])
    save_json(folder / "deployment.json", data)


def get(origin, path):
    url = urlsplit(origin)
    connection = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    conn = connection(url.hostname, url.port, timeout=4.5)
    try:
        conn.request("GET", path)
        res = conn.getresponse()
        return res.status, res.read(), res.headers
    except (OSError, http.client.HTTPException):
        return 0, b"", {}
    finally:
        conn.close()


def smoke(origin, log):
    for path, status, marker in [
        ("/api/health", 200, "ok"), ("/api/health?ready=1", 200, "ready"),
        ("/login", 200, "Sign in"), ("/register", 200, "Create workspace"),
        ("/api/tasks", 401, ""), ("/api/usage", 401, ""), ("/api/metrics", 401, ""),
        ("/dashboard", 307, "/login"),
    ]:
        code, body, headers = get(origin, path)
        if code != status:
            raise ValueError(f"GET {path} returned {code}, expected {status}.")
        if path.startswith("/api/"):
            payload = json.loads(body)
            valid = "no-store" in headers.get("Cache-Control", "") and (not marker or payload.get("status") == marker)
        elif code == 307:
            valid = urlsplit(headers.get("Location", "")).path == marker
        else:
            valid = marker.encode() in body
        if not valid:
            raise ValueError(f"Unexpected response from {path}.")
    log("Smoke checks passed · health, readiness, login and anonymous access")


def login(origin):
    stamp, start = utc(time.time()), time.monotonic()
    code, body, _ = get(origin, "/login")
    return stamp, code, round((time.monotonic() - start) * 1000), int(code == 200 and b"Sign in" in body)


def traffic(origin, rate, duration, writer):
    """Keep at most eight requests in flight and never replay missed slots."""
    stats = dict(planned=rate * duration, ok=0, failed=0, skipped=0)
    pending = set()

    def record(job):
        row = job.result()
        writer.writerow(row)
        stats["ok" if row[-1] else "failed"] += 1

    with ThreadPoolExecutor(max_workers=8) as pool:
        start = time.monotonic()
        for i in range(stats["planned"]):
            due = start + i / rate
            time.sleep(max(0, due - time.monotonic()))
            for job in list(pending):
                if job.done():
                    pending.remove(job)
                    record(job)
            if len(pending) >= 8 or time.monotonic() - due >= 1 / rate:
                stats["skipped"] += 1
            else:
                pending.add(pool.submit(login, origin))
        for job in pending:
            record(job)
    return stats


def baseline_ready(rows, now):
    recent = rows[-3:]
    return (len(recent) == 3 and now - recent[-1].time <= 30
            and 15 <= recent[-1].time - recent[0].time <= 60
            and all(r.replicas == 1 and r.rps <= 20 and r.hosts == recent[0].hosts for r in recent))


def show_sample(log, stage, row):
    log(f"{stage} · {row.rps:.2f} router RPS · {row.replicas} replicas · {row.hosts} ready hosts")


def baseline(log):
    log("Waiting for three stable samples at one replica.")
    began = time.time()
    while time.time() - began < 360:
        time.sleep(10)
        now = time.time()
        rows = samples(paas("metrics", APP), began, now)
        if not rows and now - began >= 90:
            raise ValueError("No fresh router samples. Check paas metrics saas and UTC clocks.")
        if rows:
            show_sample(log, "Baseline", rows[-1])
        if baseline_ready(rows, now):
            empty = sum(bool(re.search(r"\sready\s+\d+\s+\d+\s+-\s*$", line))
                        for line in paas("hosts").splitlines())
            if empty <= 1 or now - began >= 300:
                return rows[-3].time
    raise ValueError("Baseline did not stabilize in six minutes.")


def observe(folder, log, window):
    began, start, end = (seconds(window[key]) for key in ("from", "start", "end"))
    cooldown = window["cool"]
    log(f"Load stopped. Observing automatic scale-down for {cooldown} seconds.")
    deadline = time.monotonic() + cooldown
    rows = []
    while time.monotonic() < deadline:
        time.sleep(max(0, min(15, deadline - time.monotonic())))
        until = time.time()
        window["to"] = utc(until)
        save_json(folder / "window.json", window)
        try:
            rows = samples(paas("metrics", APP), began, until)
        except RuntimeError:
            log("Router metrics temporarily unavailable.")
            continue
        if rows:
            show_sample(log, "Observation", rows[-1])
            chart(folder / "scaling.svg", rows, start, end)
    decisions = []
    for project in (APP, "-"):
        try:
            text = paas("events", "--project", project, "--limit", "200")
            decisions.extend(events(text, began, until))
        except RuntimeError:
            log(f"Events unavailable for project {project}.")
    report(folder, rows, window, sorted(decisions), log)


def check_deployment(initial):
    current = info()
    validate(current)
    if (current["release"] != initial["release"] or current["url"] != initial["url"]
            or current["autoscale"] != RULE):
        raise ValueError("Release, URL or scaling policy changed. Check paas info saas.")
    return current


def measure(app, profile, cooldown, folder, log):
    began = baseline(log)
    if profile == "live" and sys.stdin.isatty():
        input("Ready. Press Enter to start 50 RPS. ")
        check_deployment(app)
        now = time.time()
        rows = samples(paas("metrics", APP), now - 90, now)
        began = rows[-3].time if baseline_ready(rows, now) else baseline(log)
    check_deployment(app)
    window = {"app": APP, "profile": profile, "rule": RULE, "cool": cooldown,
              "from": utc(began), "start": utc(time.time()), "phases": [],
              "client": dict(planned=0, ok=0, failed=0, skipped=0)}
    with (folder / "client.csv").open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["utc", "http", "latencyMs", "valid"])
        for rate, duration in PROFILES[profile]:
            log(f"GET /login · target {rate} RPS for {duration}s · up to 8 concurrent requests")
            phase_start = utc(time.time())
            stats = traffic(app["url"], rate, duration, writer)
            file.flush()
            window["phases"].append(dict(rps=rate, seconds=duration, start=phase_start,
                                         end=utc(time.time()), **stats))
            for key, count in stats.items():
                window["client"][key] += count
            save_json(folder / "window.json", window)
            log("Phase complete · {ok} OK · {failed} failed · {skipped} skipped".format(**stats))
    window["end"] = utc(time.time())
    save_json(folder / "window.json", window)
    observe(folder, log, window)


def restore(initial, log):
    count = len(initial["replicas"])
    log("Checking the deployment before restoring the original settings.")
    check_deployment(initial)
    paas("autoscale", APP, "--off")
    current = info()
    if (current["autoscale"] is not None or current["release"] != initial["release"]
            or current["url"] != initial["url"] or current["database"] != DATABASE):
        raise ValueError("Unexpected policy or release after turning autoscaling off.")
    if len(current["replicas"]) != count:
        paas("scale", APP, str(count))
        current = info()
    validate(current)
    if (current["autoscale"] is not None or len(current["replicas"]) != count
            or current["release"] != initial["release"] or current["url"] != initial["url"]):
        raise ValueError("Could not verify the original replica count and policy.")
    smoke(current["url"], log)
    log(f"Restored · autoscaling OFF · replicas {count}")


def run(profile, folder, log):
    initial = info()
    running = sum(r["status"] == "running" for r in initial["replicas"])
    log(f"{APP} · release {initial['release']} · {running}/{len(initial['replicas'])} replicas running")
    if profile == "status":
        now = time.time()
        rows = samples(paas("metrics", APP), now - 60, now)
        policy = initial["autoscale"]
        state = (f"ON · {policy['min']}–{policy['max']} replicas at {policy['rps']} RPS each"
                 if policy else "OFF")
        log(f"Autoscaling {state} · {len(rows)} samples in the last minute")
        if rows:
            show_sample(log, "Latest", rows[-1])
        save_json(folder / "status.json", dict(at=utc(now), autoscale=policy,
                  recentSamples=len(rows), last=rows[-1]._asdict() if rows else None))
        log("Status only. No load sent or policy changes made.")
        return
    validate(initial)
    cooldown = int(os.environ.get("COOLDOWN_SECONDS", "360"))
    if not 180 <= cooldown <= 900:
        raise ValueError("COOLDOWN_SECONDS must be between 180 and 900.")
    smoke(initial["url"], log)
    temporary = initial["autoscale"] is None
    try:
        if temporary:
            log("Enabling temporary autoscaling · 1–3 replicas at 20 RPS each")
            paas("autoscale", APP, "--min", "1", "--max", "3", "--rps", "20")
        else:
            log("Keeping the active policy · 1–3 replicas at 20 RPS each")
        current = check_deployment(initial)
        snapshot(current, folder)
        if temporary:
            smoke(current["url"], log)
        measure(current, profile, cooldown, folder, log)
    finally:
        if temporary:
            try:
                restore(initial, log)
            except (RuntimeError, ValueError, KeyError, TypeError, OSError) as exc:
                log("Restoration not verified. Check paas info saas and test/AUTOSCALING.md.")
                raise RuntimeError(f"Restoration failed. {exc}") from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--status", dest="profile", action="store_const", const="status",
                      help="show the policy and latest router sample without sending load")
    mode.add_argument("--run", dest="profile", action="store_const", const="report",
                      help="send 30 RPS for 60s, then 50 RPS for 120s")
    mode.add_argument("--live", dest="profile", action="store_const", const="live",
                      help="wait for Enter in a terminal, then send 50 RPS for 60s")
    args = parser.parse_args()
    started = utc(time.time())
    name = started.replace(":", "-").replace(".", "-") + "-scale-" + uuid4().hex[:5]
    folder = Path(os.environ.get("EVIDENCE_DIR") or ROOT / "evidence" / "saas") / name
    folder.mkdir(parents=True, mode=0o700)
    print("Evidence", folder, flush=True)
    steps = []

    def log(message):
        print(message, flush=True)
        stamp = utc(time.time())
        steps.append(dict(utc=stamp, message=message))
        with (folder / "hasil.md").open("a", encoding="utf-8") as file:
            file.write(f"- {stamp} · {message}\n")

    status = "FAIL"
    try:
        run(args.profile, folder, log)
        status = "PASS"
    except (KeyboardInterrupt, EOFError):
        log("Demo interrupted.")
    except (ValueError, RuntimeError) as exc:
        log(str(exc))
    except (KeyError, TypeError, OSError):
        log("Check the PaaS response format and evidence directory.")
    log("Result " + status)
    save_json(folder / "hasil.json", dict(mode="scale", started=started, ended=utc(time.time()),
                                         status=status, steps=steps))
    return 0 if status == "PASS" else 1


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    sys.exit(main())
