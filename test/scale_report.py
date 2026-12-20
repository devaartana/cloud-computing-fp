"""Read PaaS samples and build the D4 evidence without plotting dependencies."""

import csv
import json
import math
import re
from datetime import datetime, timezone
from typing import NamedTuple

HEADER = ["time", "requestsPerSecond", "replicas", "hosts"]


def utc(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def seconds(stamp):
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()


def save_json(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


class Sample(NamedTuple):
    time: float
    rps: float
    replicas: int
    hosts: int


def samples(text, start, end):
    reader = csv.reader(text.strip().splitlines())
    if next(reader, None) != HEADER:
        raise ValueError("Unexpected CSV header from paas metrics.")
    rows = []
    for stamp, rate, replicas, hosts in reader:
        t = seconds(stamp)
        if start <= t <= end:
            row = Sample(t, float(rate), int(replicas), int(hosts))
            if not math.isfinite(row.rps) or min(row[1:]) < 0:
                raise ValueError("Invalid PaaS sample.")
            rows.append(row)
    return sorted(rows)


def events(text, start, end):
    """Keep the decision and timestamp only, without infrastructure names."""
    for line in text.splitlines():
        fields = line.split(maxsplit=2)
        if len(fields) != 3:
            continue
        stamp, project, message = fields
        t = seconds(stamp)
        if not start <= t <= end:
            continue
        match = re.search(r"^autoscaler:.*-> (\d+)\s*$", message)
        if match and project == "saas":
            yield t, "target " + match[1]
        elif "adding a spare container host" in message:
            yield t, "add spare host"
        elif "removing idle container host" in message:
            yield t, "remove idle host"


def assess(rows, start, end, until, decisions, ok):
    before = [r for r in rows if r.time < start]
    active = [r for r in rows if start <= r.time < end]
    tail = [r for r in rows if r.time >= end][-2:]
    if not before or not active or not tail:
        raise ValueError("Missing router samples before, during or after load.")

    result = {}
    for key in ("replicas", "hosts"):
        base = getattr(before[-1], key)
        peak = max(getattr(row, key) for row in active)
        last = getattr(tail[-1], key)
        result[key] = dict(baseline=base, peak=peak, last=last, up=peak > base, down=last < peak)

    fresh = (len(tail) == 2 and until - tail[-1].time <= 35
             and 0 < tail[-1].time - tail[0].time <= 35)
    high = next((row.time for row in active if row.rps > 40), None)
    scaled = (before[-1].replicas == 1 and fresh and high is not None
              and any(r.time >= high and r.replicas == 3 for r in active)
              and all(1 <= r.replicas <= 3 for r in rows)
              and all(r.replicas == 1 and r.rps <= 20 for r in tail))
    hosts = result["hosts"]
    host_change = hosts["up"] and fresh and all(r.hosts < hosts["peak"] for r in tail)
    up = any(start <= t <= end and action == "target 3" for t, action in decisions)
    down = any(end <= t <= until and action == "target 1" for t, action in decisions)
    verified = scaled and up and down
    result["assessment"] = dict(
        peakRps=max(r.rps for r in active), decisionUp=up, decisionDown=down,
        appScaled=scaled, autoVerified=verified, hostsScaled=host_change, fresh=fresh,
        complete=verified and host_change and ok > 0,
    )
    return result


def chart(path, rows, start, end):
    first, last = rows[0].time, rows[-1].time
    if not first < start < end <= last:
        return
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="690" '
           'viewBox="0 0 1000 690" font-family="Arial, sans-serif" fill="#16243a">',
           '<rect width="100%" height="100%" fill="white"/>']

    def x(t):
        return round(90 + 830 * (t - first) / (last - first), 1)

    def label(left, top, text, size=14, anchor="start"):
        svg.append(f'<text x="{left}" y="{top}" font-size="{size}" text-anchor="{anchor}">{text}</text>')

    label(40, 40, "Taskspace · Autoscaling on PaaS", 25)
    label(40, 68, f"{utc(first)[:10]} UTC   /   20 RPS per replica   /   1–3 replicas   /   Shaded area = load active")
    for i, (title, color) in enumerate([
        ("Router RPS", "#00665e"), ("Application replicas", "#234ec0"),
        ("Ready container hosts across the tenant", "#a04216"),
    ], 1):
        top = 120 + (i - 1) * 177
        peak = max(40 if i == 1 else 1, max(r[i] for r in rows))
        step = math.ceil(peak / 5)
        limit = math.ceil(peak / step) * step

        def y(value):
            return round(top + 125 - 125 * value / limit, 1)

        label(40, top - 12, title, 17)
        svg.append(f'<rect x="{x(start)}" y="{top}" width="{x(end)-x(start):.1f}" height="125" fill="#edf0f5"/>')
        for v in range(0, limit + 1, step):
            svg.append(f'<path d="M90 {y(v)}H920" stroke="#d8dee7"/>')
            label(76, y(v) + 5, v, 13, "end")
        if i == 1:
            for v in (20, 40):
                svg.append(f'<path d="M90 {y(v)}H920" stroke="#627289" stroke-dasharray="6 4"/>')
                label(930, y(v) + 4, v, 12)
        points = []
        for j, row in enumerate(rows):
            a, b = x(row.time), y(row[i])
            if j == 0 or row.time - rows[j-1].time > 30:
                points.append(f"M{a} {b}")
            else:
                points.append(f"L{a} {b}" if i == 1 else f"H{a}V{b}")
            svg.append(f'<circle cx="{a}" cy="{b}" r="2.4" fill="{color}"/>')
        svg.append(f'<path d="{" ".join(points)}" fill="none" stroke="{color}" stroke-width="2.5"/>')
    for i in range(7):
        t = first + (last - first) * i / 6
        label(x(t), 628, utc(t)[11:19], 13, "middle")
    label(40, 669, "Source · paas metrics saas   /   Dots show observations. Gaps exceed 30 seconds.", 13)
    path.write_text("\n".join(svg + ["</svg>"]), encoding="utf-8")


def report(folder, rows, window, decisions, log):
    start, end, until = (seconds(window[k]) for k in ("start", "end", "to"))
    with (folder / "scaling.csv").open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(HEADER)
        writer.writerows((utc(r.time), r.rps, r.replicas, r.hosts) for r in rows)
    with (folder / "events.csv").open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["utc", "action"])
        writer.writerows((utc(t), action) for t, action in decisions)
    result = assess(rows, start, end, until, decisions, window["client"]["ok"])
    save_json(folder / "trend.json", result)
    chart(folder / "scaling.svg", rows, start, end)
    m = result["assessment"]
    lines = [
        "# Taskspace · D4 autoscaling", "",
        f"Window in UTC from {window['from']} to {window['to']}.",
        f"GET /login from {window['start']} to {window['end']} ({window['profile']}).",
        "Policy for saas uses 1–3 replicas at 20 RPS each.", "",
        "![Router RPS, replicas and hosts](scaling.svg)", "",
        "| Measurement | Result |", "| --- | --- |",
        f"| Router samples | {len(rows)} |", f"| Peak router RPS | {m['peakRps']:.2f} |",
    ]
    for key in ("replicas", "hosts"):
        trend = result[key]
        series = " → ".join(str(trend[k]) for k in ("baseline", "peak", "last"))
        log(f"{key.title()} · baseline → peak → final · {series}")
        lines.append(f"| {key.title()} (baseline → peak → final) | {series} |")
    for key, name in [("decisionUp", "Automatic target 3"), ("decisionDown", "Automatic target 1"),
                      ("fresh", "Fresh final samples"), ("autoVerified", "Automatic replica scaling"),
                      ("hostsScaled", "Host count rose and fell"), ("complete", "Complete evidence")]:
        lines.append(f"| {name} | {'Yes' if m[key] else 'No'} |")
    lines += ["", "| Target RPS | Seconds | OK | Failed | Skipped |", "| --- | --- | --- | --- | --- |"]
    for p in window["phases"]:
        lines.append(f"| {p['rps']} | {p['seconds']} | {p['ok']} | {p['failed']} | {p['skipped']} |")
    lines += ["", "Sources include paas metrics, paas events and client.csv. Host counts include all "
              "ready hosts in the tenant. Policy restoration takes place after the observation window."]
    (folder / "laporan.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    log(f"Peak router rate {m['peakRps']:.2f} RPS · see laporan.md and scaling.svg")
    if not window["client"]["ok"]:
        raise ValueError("No load requests succeeded.")
    if not m["autoVerified"]:
        raise ValueError("Automatic 1 → 3 → 1 scaling is unconfirmed. Check samples and events.")
    if not m["hostsScaled"]:
        raise ValueError("Replica scaling verified. Host scaling is unconfirmed.")
