#!/usr/bin/env bash
# loadtest.sh APP URL [SECONDS] [CONCURRENCY] [WAIT] - the load test for the elasticity graph (D4).
# Runs ab against the app for SECONDS, waits WAIT seconds for the scale down, then saves the
# PaaS's samples (time, requests per second, replicas, container hosts) and its events.
# The app needs autoscaling first, e.g.: paas autoscale APP --min 1 --max 5 --rps 20
#   ./loadtest.sh hello http://<lab-pc>:47011/ 300 20 360
set -euo pipefail
app=$1
url=$2
seconds=${3:-300}
concurrency=${4:-20}
wait=${5:-360}
stamp=$(date +%Y%m%d-%H%M)

echo "$(date -u +%T) load for $seconds s, $concurrency requests at a time, on $url"
ab -r -q -t "$seconds" -n 100000000 -c "$concurrency" -s 10 "$url" \
    | grep -E "Complete requests|Failed requests|Requests per second" || true
echo "$(date -u +%T) load stopped; waiting $wait s for the scale down (watch: paas events --project $app)"
sleep "$wait"
paas metrics "$app" >"loadtest-$app-$stamp.csv"
paas events --project "$app" --limit 200 >"loadtest-$app-$stamp-events.txt"
paas events --project - --limit 50 >>"loadtest-$app-$stamp-events.txt"
echo "$(date -u +%T) saved loadtest-$app-$stamp.csv and loadtest-$app-$stamp-events.txt"
