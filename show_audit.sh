#!/bin/sh
# Show the last N audit-log lines as a table (default 6). Needs jq.
#   ./show_audit.sh        ./show_audit.sh 10
cd "$(dirname "$0")" || exit 1
[ -f audit_log.jsonl ] || { echo "No audit_log.jsonl yet."; exit 0; }
tail -n "${1:-6}" audit_log.jsonl | jq -r '[
  (.time | sub("\\+00:00$"; "Z") | fromdateiso8601 | localtime | strftime("%H:%M")),
  (.user // "NO USER"),
  .tool,
  (if .args.manager then .args.manager
   elif .args.manager_a then "\(.args.manager_a) + \(.args.manager_b)"
   else "all funds" end),
  (if (.denied | length) > 0 then "DENIED"
   else ((.returned[0] // "-") | split(" | ") | .[1:] | join(" ")) end),
  "\(.latency_ms) ms"
] | @tsv' | column -t -s "$(printf '\t')"
