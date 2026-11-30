#!/usr/bin/env bash
# Step 3b: log RSS (MB) of each cluster component + host used memory every 10 s (CHANGES E7)
while true; do
  l="$(date +%T)"
  for c in tikv-server TiFlashMain tidb-server pd-server; do
    l="$l $c=$(ps -C $c -o rss= | awk "{s+=\$1} END {printf \"%d\", s/1024}")"
  done
  l="$l host_used=$(free -m | awk "/Mem:/ {print \$3}")"
  echo "$l"; sleep 10
done
