#!/usr/bin/env bash
# Jasper (VLDB 2026, Ding et al.) reproducibility setup -- Ubuntu 22.04 x86_64, single node.
# Idempotent: safe to re-run. Tested on EC2 m6i.2xlarge (8 vCPU / 30 GB) on 2026-11-29 and on a fresh r6i.4xlarge on 2026-11-30.
set -euo pipefail
REPRO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
mkdir -p "$REPRO"

# --- 1. Base packages -------------------------------------------------------
# On this instance security.ubuntu.com was unreachable (apt update hung), so we use an
# alternate sources list that points every pocket (incl. -security) at the regional EC2 mirror.
# System files under /etc/apt are NOT modified.
if [ ! -f "$REPRO/sources.ec2.list" ]; then
  sed "s#http://security.ubuntu.com/ubuntu#http://ap-southeast-1.ec2.archive.ubuntu.com/ubuntu#" /etc/apt/sources.list \
    | grep "^deb " > "$REPRO/sources.ec2.list"
fi
APTO="-o Dir::Etc::SourceList=$REPRO/sources.ec2.list -o Dir::Etc::SourceParts=/dev/null -o Acquire::http::Timeout=20 -o Acquire::Retries=5"
sudo DEBIAN_FRONTEND=noninteractive apt-get $APTO update -qq
sudo DEBIAN_FRONTEND=noninteractive apt-get $APTO install -y -qq \
  git python3-pip python3-venv mysql-client build-essential curl unzip jq poppler-utils
# unixodbc-dev is needed only to compile chBenchmark_1_0 (SAP C++ generator). On 2026-11-29 the mirror
# returned 503 for every unixodbc .deb, so this step is best-effort. We use go-tpc (tiup bench ch) instead.
sudo DEBIAN_FRONTEND=noninteractive apt-get $APTO install -y -qq unixodbc-dev || echo "WARN: unixodbc-dev not installed"

# --- 2. Python venv ---------------------------------------------------------
[ -d ~/venv ] || python3 -m venv ~/venv
~/venv/bin/pip -q install --upgrade pip
# Imports used by dev/advisor.py, dev/workload/test_*.py, collectors, baselines and helper scripts.
# (torch / torch_geometric are only used by dev/vgae*.py and dev/graph.py -- not installed.)
~/venv/bin/pip -q install mysql-connector-python prometheus-api-client numpy pandas scikit-learn scipy \
  sqlparse sqlglot matplotlib scikit-optimize tomli fpdf

# --- 3. Clone the artifact (pinned commit) ----------------------------------
JASPER_COMMIT=b173951e8737d4545e06fa94268495abb8ec1331
[ -d ~/Jasper/.git ] || git clone -q https://github.com/DBXAI/Jasper ~/Jasper
git -C ~/Jasper checkout -q "$JASPER_COMMIT"

# --- 4. Repo fix-ups (missing, gitignored files) -----------------------------
# dev/log/logging_config.py is imported by advisor.py, mcts/mcts.py, estimator/ch_query_cost.py but
# dev/log/ is in .gitignore, so it is absent upstream. Install a minimal stub.
mkdir -p "$REPRO/patches/log"
if [ ! -f "$REPRO/patches/log/logging_config.py" ]; then
cat > "$REPRO/patches/log/logging_config.py" <<"PY"
# Stub for the missing dev/log/logging_config.py (dev/log/ is in the upstream .gitignore).
# Writes INFO logs to dev/Output/jasper.log (override with JASPER_LOG env var).
import logging, os
def setup_logging(level=logging.INFO):
    path = os.environ.get("JASPER_LOG", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Output", "jasper.log"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    root = logging.getLogger()
    if not root.handlers:
        logging.basicConfig(filename=path, level=level, format="%(asctime)s %(levelname)s %(message)s")
PY
touch "$REPRO/patches/log/__init__.py"
fi
mkdir -p ~/Jasper/dev/log ~/Jasper/dev/Output    # advisor.py writes Output/best_advisor_0717_6000.txt
cp "$REPRO/patches/log/"*.py ~/Jasper/dev/log/

# --- 5. TiUP + TiDB v8.1.0 playground (paper Sec 6.1: TiDB v8.1.0) -----------
[ -x ~/.tiup/bin/tiup ] || curl --proto "=https" --tlsv1.2 -sSf https://tiup-mirrors.pingcap.com/install.sh | sh
# Step 3b (CHANGES E7): explicit memory limits, sized for r6i.4xlarge (16 vCPU / 123 GB); scale down on smaller boxes.
mkdir -p "$REPRO/configs"
cat > "$REPRO/configs/tikv.toml" <<"T"
# Step 3b (CHANGES E7): explicit memory limits for the 16 vCPU / 123 GB box
memory-usage-limit = "40GiB"
[storage.block-cache]
capacity = "24GiB"
T
cat > "$REPRO/configs/tiflash.toml" <<"T"
# Step 3b (CHANGES E7): cap memory of all TiFlash queries at 25% of RAM (~31 GB)
[profiles.default]
max_memory_usage_for_all_queries = 0.25
T
cat > "$REPRO/scripts/start_cluster.sh" <<"SH"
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
SH
chmod +x "$REPRO/scripts/start_cluster.sh"
"$REPRO/scripts/start_cluster.sh"

# --- 6. Smoke test: version, topology, TiFlash replica -----------------------
M="mysql -h 127.0.0.1 -P 4000 -u root"
$M -N -e "SELECT tidb_version()" | head -1
$M -e "SELECT TYPE,INSTANCE,VERSION FROM information_schema.cluster_info"
$M -e "CREATE DATABASE IF NOT EXISTS smoke; CREATE TABLE IF NOT EXISTS smoke.t(id INT PRIMARY KEY, v INT);
       REPLACE INTO smoke.t VALUES (1,1),(2,2),(3,3); ALTER TABLE smoke.t SET TIFLASH REPLICA 1;"
for i in $(seq 1 60); do
  s=$($M -N -e "SELECT AVAILABLE FROM information_schema.tiflash_replica WHERE TABLE_SCHEMA='smoke' AND TABLE_NAME='t'")
  [ "$s" = "1" ] && { echo "TiFlash replica AVAILABLE"; break; }; sleep 3
done
# Prometheus metric used by dev/collector/sync_metrics_collector.py (exists on the playground):
curl -s "http://127.0.0.1:9090/api/v1/query?query=tiflash_syncing_data_freshness_count" | head -c 300; echo

# --- 7. (optional, LOAD_CH=1) tiny CH-benCHmark dataset in DB `ch` -------------
# chBenchmark_1_0 cannot be compiled here (needs unixodbc-dev), so we use PingCAP go-tpc via TiUP.
# 4 warehouses = the scale hard-coded in the artifact (Workload_Parameter.max_w_id=4, estimator/ch_partition_meta.py
# counts: customer 120000, stock 400000, orders 120000, ...). Takes ~1 min. tpcc prepare MUST run before ch prepare.
# NOTE: all timestamps = load time; the workload SQL uses fixed 2024-10-23..2025-10-23 windows (see report).
if [ "${LOAD_CH:-0}" = "1" ]; then
  WH=${WAREHOUSES:-4}
  if [ "$($M -N -e "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='ch' AND table_name='order_line'")" = "0" ]; then
    ~/.tiup/bin/tiup bench tpcc prepare -H 127.0.0.1 -P 4000 -D ch --warehouses "$WH" -T 4
  fi
  if [ "$($M -N -e "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='ch' AND table_name='supplier'")" = "0" ]; then
    ~/.tiup/bin/tiup bench ch prepare -H 127.0.0.1 -P 4000 -D ch --warehouses "$WH" -T 4
  fi
  # TiDB default baseline: TiFlash replica for every table.
  for t in warehouse district customer history new_order orders order_line item stock nation region supplier; do
    $M -D ch -e "ALTER TABLE $t SET TIFLASH REPLICA 1"
  done
  until [ "$($M -N -e "SELECT COUNT(*) FROM information_schema.tiflash_replica WHERE TABLE_SCHEMA='ch' AND AVAILABLE=1")" = "12" ]; do sleep 5; done
  $M -D ch -e "ANALYZE TABLE warehouse, district, customer, history, new_order, orders, order_line, item, stock, nation, region, supplier" >/dev/null
  echo "CH data loaded and TiFlash replicas available"
  # Smoke: run all 22 baseline AP queries once (stock schema, workload/workloadd.sql):
  (cd ~/Jasper/dev/workload && PYTHONPATH=~/Jasper/dev ~/venv/bin/python -c "import test_tidb; test_tidb.test_ap(22)" | tail -23)
fi

# --- 8. (optional, STEP2=1) Step-2 pipeline: date fix, Prometheus fix, full search, layouts, benchmark ---
# Code lives in ~/Jasper-repro/jasper_repro/ (no upstream file is modified). See CHANGES.md.
#   date_fix.py                    shift o_entry_d/ol_delivery_d/h_date/c_since of `ch` into the authors' window
#   sync_metrics_collector_local.py  local Prometheus (127.0.0.1:9090, timeout) + freshness histograms
#   apply_layout.py                advisor JSON -> new DB (vertical split / RANGE COLUMNS partitions / TiFlash)
#   gen_authors_layout.py          layout implied by the hardcoded Jasper workload (test_advisor.py + rewrite SQL)
#   fix_rewrite_case.py            restore literal case in workloadd_rewrite_0325.sql
#   htap_driver.py / aggregate.py  one driver for TiDB default and Jasper; mean ± std summaries
if [ "${STEP2:-0}" = "1" ]; then
  [ -f "$REPRO/scripts/run_step2.sh" ] && bash "$REPRO/scripts/run_step2.sh"
fi

# --- 9. (optional, STEP3=1) Step-3 pipeline: 50 warehouses (ch50), E1 sync on/off, estimator metadata for
#        ch50 + seeded search, Jasper DBs at 50 wh, E2/E3 benchmark, plots. See CHANGES.md "Step 3".
#   scripts/load_ch50.sh + scripts/post_load_ch50.sh go-tpc load (WH=50, -T 8), date fix, TiFlash replicas, ANALYZE, stats
#   gen_estimator_meta.py           shadow estimator package with ch50 COUNT/MIN/MAX/bucket metadata
#   run_advisor_seeded.py           seeded run of the unmodified advisor.py (+ scripts/run_advisor_step3.sh, compare_search.py)
#   bench_step3.py                  E1 (sync on/off) and E2 orchestration (resumable)
#   htap_driver_mp.py               step 3b: one OS process per client (CHANGES X4); plot_step3b.py plots
# Needs >= ~64 GB RAM at 50 wh: on 8 vCPU / 30 GB TiKV was OOM-killed (CHANGES X2). Use r6i.4xlarge or similar.
if [ "${STEP3:-0}" = "1" ]; then
  [ -f "$REPRO/scripts/run_step3.sh" ] && bash "$REPRO/scripts/run_step3.sh"
fi
