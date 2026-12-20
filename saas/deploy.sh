#!/usr/bin/env bash
# deploy.sh - deploy Taskspace on the team's PaaS with the paas CLI: its database, the schema
# migration, then a rolling update of the web app. Running it again with the same images
# changes nothing.
#
#   export PAAS_URL=http://<lab-pc>:<port> VDC_USER=... VDC_PASS=... JWT_SECRET=... METERING_API_TOKEN=...
#   saas/deploy.sh APP DATABASE IMAGE MIGRATION_IMAGE
#   saas/deploy.sh saas-staging saas-staging-db ghcr.io/<owner>/saas:<sha> ghcr.io/<owner>/saas:migrate-<sha>
#
# CAMPUS_PORT (optional) pins the app's URL to <lab-pc>:CAMPUS_PORT, also when the app has to be made
# again from nothing. An app running on another port is removed and started again on CAMPUS_PORT
# (its database stays). In GitHub Actions it also writes url=<the app's URL> to $GITHUB_OUTPUT.
set -euo pipefail

[ $# -eq 4 ] || { echo "usage: $0 APP DATABASE IMAGE MIGRATION_IMAGE" >&2; exit 2; }
appName=$1
databaseName=$2
image=$3
migrationImage=$4
migrationApp="$appName-migrate"

: "${JWT_SECRET:?set JWT_SECRET}" "${METERING_API_TOKEN:?set METERING_API_TOKEN}"
webSettings=(--port 3000 --memory 512 --cpus 0.5)
urlSettings=()
if [ -n "${CAMPUS_PORT:-}" ]; then
    urlSettings=(--campus-port "$CAMPUS_PORT")
fi

appInfo() {   # the app as JSON; nothing when it does not exist
    local answer
    if answer=$(paas info "$1" --json 2>&1); then
        echo "$answer"
        return
    fi
    case $answer in *"no app called"*) return ;; esac
    echo "$answer" >&2
    return 1
}

fieldOf() {   # FIELD: from the JSON on stdin; url, image, campusPort or runningReplicas
    python3 -c '
import json, sys
info = json.loads(sys.stdin.read().strip() or "null") or {}
if sys.argv[1] == "runningReplicas":
    print(sum(replica["status"] == "running" for replica in info.get("replicas", [])))
else:
    print(info.get(sys.argv[1]) or "")' "$1"
}


echo "== database $databaseName"
paas db create "$databaseName" --version 17


echo "== schema migration ($migrationApp)"
# The migration image runs "prisma migrate deploy" when it starts and answers /health only after
# that succeeded. It starts fresh with DATABASE_URL set, so it never needs two replicas at once.
leftover=$(appInfo "$migrationApp")
if [ -n "$leftover" ]; then
    paas delete "$migrationApp" --yes
fi

databaseUrl=$(paas db info "$databaseName" --json | fieldOf url)
if [ -n "${GITHUB_ACTIONS:-}" ]; then
    echo "::add-mask::$databaseUrl"
fi
paas deploy "$migrationApp" "$migrationImage" "${webSettings[@]}" --replicas 1 --health-path /health \
    --env "DATABASE_URL=$databaseUrl"

migrationUrl=$(appInfo "$migrationApp" | fieldOf url)
migrationState=$(curl -fsS --max-time 10 --retry 5 --retry-delay 3 --retry-all-errors "$migrationUrl/health")
if [ "$migrationState" != migrated ]; then
    echo "the migration did not finish ($migrationState); see: paas logs $migrationApp" >&2
    exit 1
fi
paas delete "$migrationApp" --yes


echo "== web app $appName"
current=$(appInfo "$appName")
currentPort=$(fieldOf campusPort <<<"$current")
if [ -n "${CAMPUS_PORT:-}" ] && [ -n "$currentPort" ] && [ "$currentPort" != "$CAMPUS_PORT" ]; then
    # its URL (APP_ORIGIN) changes with the port, so it starts again from nothing there
    echo "$appName is on campus port $currentPort, CAMPUS_PORT is $CAMPUS_PORT: starting it again on $CAMPUS_PORT"
    paas delete "$appName" --yes
    current=""
fi

running=$(fieldOf runningReplicas <<<"$current")
if [ "$running" -eq 0 ]; then
    # first deploy: only the liveness check, so the app gets its campus URL (APP_ORIGIN) first
    paas deploy "$appName" "$image" "${webSettings[@]}" "${urlSettings[@]}" --replicas 1 --health-path /api/health
fi

appUrl=$(appInfo "$appName" | fieldOf url)
paas db attach "$databaseName" "$appName"
paas deploy "$appName" "$image" "${webSettings[@]}" "${urlSettings[@]}" --health-path '/api/health?ready=1' \
    --env "APP_ORIGIN=$appUrl" --env ALLOW_INSECURE_HTTP=true \
    --env "JWT_SECRET=$JWT_SECRET" --env "METERING_API_TOKEN=$METERING_API_TOKEN"

echo "$appName runs $image at $appUrl"
if [ -n "${GITHUB_OUTPUT:-}" ]; then
    echo "url=$appUrl" >>"$GITHUB_OUTPUT"
fi
