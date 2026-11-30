#!/usr/bin/env bash
# Start a local TiDB v8.1.0 playground (1 PD, 1 TiKV, 1 TiDB, 1 TiFlash + Prometheus/Grafana).
# Data persists under ~/.tiup/data/jasper (delete that dir for a fresh cluster; data is NOT cross-version compatible). Paper (Sec 6.1) uses TiDB v8.1.0.
# Step 3b (CHANGES E7): explicit memory configs (configs/tikv.toml, configs/tiflash.toml) + tidb_server_memory_limit.
# Stop with: kill -INT $(pgrep -f tiup-playground)   (data dir is kept; restart with this script, same tag)
VER=${TIDB_VERSION:-v8.1.0}
C=$(cd "$(dirname "$0")/.." && pwd)/configs
ulimit -n 1000000 2>/dev/null || ulimit -n 65535
if ss -ltn | grep -q ":4000 "; then echo "TiDB already listening on 4000"; exit 0; fi
nohup ~/.tiup/bin/tiup playground "$VER" --tag jasper --db 1 --pd 1 --kv 1 --tiflash 1 --host 127.0.0.1 \
  --kv.config $C/tikv.toml --tiflash.config $C/tiflash.toml > ~/playground.log 2>&1 < /dev/null &
for i in $(seq 1 120); do
  if grep -q "Cluster is started" ~/playground.log; then
    mysql -h 127.0.0.1 -P 4000 -u root -e "SET GLOBAL tidb_server_memory_limit=16GB"
    echo "cluster up"; exit 0
  fi; sleep 5; done
echo "cluster did not come up; see ~/playground.log"; exit 1
