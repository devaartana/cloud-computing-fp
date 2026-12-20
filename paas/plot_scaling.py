#!/usr/bin/env python3
"""plot_scaling.py CSV PNG - the elasticity graph (D4) from `paas metrics APP > CSV`.

Two panels on one time axis: the request rate at the router on top, the replicas and the
container hosts below (no second y-axis). Optional: --from/--to (HH:MM:SS, UTC) to crop, and
--load-start/--load-end to shade when the load test ran. Needs matplotlib.
    python3 plot_scaling.py loadtest-hello.csv scaling.png --load-start 20:00:45 --load-end 20:04:45
"""
import argparse
import csv
from datetime import datetime, time

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as dates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import MaxNLocator  # noqa: E402

surfaceColor = "#ffffff"
textPrimary = "#191919"
textSecondary = "#666666"
gridColor = "#e6e6e6"
loadBandColor = "#efefef"
replicaColor = "#257de0"
hostColor = "#f47230"


def readSamples(path):
    samples = []
    with open(path) as csvFile:
        for row in csv.DictReader(csvFile):
            samples.append({
                "time": datetime.fromisoformat(row["time"].replace("Z", "+00:00")),
                "rate": float(row["requestsPerSecond"]),
                "replicas": int(row["replicas"]),
                "hosts": int(row["hosts"]),
            })
    return samples


def atTime(day, clockText):
    return datetime.combine(day.date(), time.fromisoformat(clockText), tzinfo=day.tzinfo)


def styleAxes(axes):
    axes.set_facecolor(surfaceColor)
    for side in ("top", "right"):
        axes.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        axes.spines[side].set_color(gridColor)
    axes.grid(axis="y", color=gridColor, linewidth=0.8)
    axes.set_axisbelow(True)
    axes.tick_params(colors=textSecondary, labelsize=9, length=0)


def main():
    parser = argparse.ArgumentParser(description="plot the PaaS scaling samples")
    parser.add_argument("csv")
    parser.add_argument("png")
    parser.add_argument("--app", default="the app")
    parser.add_argument("--from", dest="fromTime")
    parser.add_argument("--to", dest="toTime")
    parser.add_argument("--load-start", dest="loadStart")
    parser.add_argument("--load-end", dest="loadEnd")
    arguments = parser.parse_args()

    samples = readSamples(arguments.csv)
    day = samples[0]["time"]
    if arguments.fromTime:
        samples = [sample for sample in samples if sample["time"] >= atTime(day, arguments.fromTime)]
    if arguments.toTime:
        samples = [sample for sample in samples if sample["time"] <= atTime(day, arguments.toTime)]
    times = [sample["time"] for sample in samples]

    figure, (rateAxes, countAxes) = plt.subplots(2, 1, sharex=True, figsize=(10, 6.2), dpi=150,
                                                  gridspec_kw={"height_ratios": [1, 1], "hspace": 0.28})
    figure.patch.set_facecolor(surfaceColor)
    figure.suptitle(f"Autoscaling of {arguments.app}: replicas and container hosts follow the request rate",
                    x=0.07, ha="left", fontsize=12, color=textPrimary)

    for axes in (rateAxes, countAxes):
        styleAxes(axes)
        if arguments.loadStart and arguments.loadEnd:
            axes.axvspan(atTime(day, arguments.loadStart), atTime(day, arguments.loadEnd), color=loadBandColor, zorder=0)

    rateAxes.plot(times, [sample["rate"] for sample in samples], color=replicaColor, linewidth=2)
    rateAxes.set_ylim(bottom=0)
    rateAxes.set_title("Requests per second at the router", loc="left", fontsize=10, color=textPrimary)

    replicas = [sample["replicas"] for sample in samples]
    hosts = [sample["hosts"] for sample in samples]
    countAxes.step(times, replicas, where="post", color=replicaColor, linewidth=2, label="replicas")
    countAxes.step(times, hosts, where="post", color=hostColor, linewidth=2, label="container hosts")
    countAxes.set_ylim(0, max(replicas + hosts) + 1)
    countAxes.yaxis.set_major_locator(MaxNLocator(integer=True))
    countAxes.set_title("Replicas and container hosts", loc="left", fontsize=10, color=textPrimary)
    countAxes.legend(loc="upper right", frameon=False, fontsize=9, labelcolor=textPrimary)

    if arguments.loadStart:
        countAxes.annotate("shaded: load test running", xy=(atTime(day, arguments.loadStart), 0), xytext=(6, 8),
                           textcoords="offset points", va="bottom", fontsize=9, color=textSecondary)
    for label, values in (("replicas", replicas), ("hosts", hosts)):
        countAxes.annotate(f"{label} {values[-1]}", xy=(times[-1], values[-1]), xytext=(6, 0),
                           textcoords="offset points", va="center", fontsize=9, color=textPrimary)

    countAxes.xaxis.set_major_formatter(dates.DateFormatter("%H:%M"))
    countAxes.set_xlabel("time (UTC)", fontsize=9, color=textSecondary)
    figure.subplots_adjust(left=0.07, right=0.9, top=0.88, bottom=0.09)
    figure.savefig(arguments.png, facecolor=surfaceColor)
    print(f"saved {arguments.png}")


if __name__ == "__main__":
    main()
