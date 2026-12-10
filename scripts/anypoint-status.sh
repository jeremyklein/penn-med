#!/bin/sh
# Read-only: lists the CloudHub 2 apps in Sandbox and saves their status and recent logs for debugging.
# Uses the workshop account in env.txt. Output goes to exports/anypoint-status/ (git-ignored).
cd "$(dirname "$0")/.."
set -a; . ./env.txt; set +a
export ANYPOINT_ORG=71ab9dda-aa31-4e63-9f07-3a9f05795cfd ANYPOINT_ENV=Sandbox NODE_NO_WARNINGS=1
OUT=exports/anypoint-status; mkdir -p "$OUT"
anypoint-cli-v4 runtime-mgr application list -o json > "$OUT/apps.json" 2> "$OUT/apps.err"
for id in $(python3 -c "import json,sys; [print(a.get('id','')) for a in json.load(open('$OUT/apps.json'))]" 2>/dev/null); do
  anypoint-cli-v4 runtime-mgr application describe "$id" -o json > "$OUT/app-$id.json" 2>&1
  spec=$(python3 -c "import json; print(json.load(open('$OUT/app-$id.json')).get('desiredVersion',''))" 2>/dev/null)
  ( anypoint-cli-v4 runtime-mgr application logs "$id" "$spec" > "$OUT/logs-$id.txt" 2>&1 & pid=$!; sleep 20; kill $pid 2>/dev/null )
  anypoint-cli-v4 runtime-mgr application download-logs "$id" "$spec" "$OUT" > "$OUT/download-$id.txt" 2>&1
done
echo "Saved to $OUT:"; ls "$OUT"
