# CHANGES.md: deviations from the paper and the artifact (Jasper, VLDB 2026)

Artifact: https://github.com/DBXAI/Jasper @ b173951. No upstream file is modified in place. All our code
is in `~/Jasper-repro/` (mirrored to `shortproject/repro/`). The only things added inside `~/Jasper` are the
missing `dev/log/logging_config.py` stub and the empty `dev/Output/` directory (both from Step 1).

## Environment (Step 1)
| # | Paper / artifact | Ours | Why |
|---|---|---|---|
| E1 | 3 TiKV + 1 TiFlash on 2 machines (2x Xeon 5220, 128 GB, 1 Gbps) | `tiup playground v8.1.0`: 1 PD / 1 TiKV / 1 TiDB / 1 TiFlash on one 8 vCPU / 30 GB EC2 VM | budget |
| E2 | CH-benCHmark 200 warehouses (50 GB) | 4 warehouses (~1 GB) | the artifact's estimator metadata and OLTP parameters are hardcoded for 4 wh (`ch_partition_meta.py`, `ch_columns_ranges_meta.py`, `Workload_Parameter.max_w_id=4`) |
| E3 | data generator `chBenchmark_1_0` (C++, needs unixodbc) | go-tpc (`tiup bench tpcc/ch prepare`) | unixodbc-dev was not installable from the mirror. go-tpc's nation keys are 0..24, the same as in the authors' metadata (`n_nationkey: [0, 24]`). So Q5/Q7/Q8/Q10 (`ascii(substr(c_state,1,1)) = s_nationkey/n_nationkey`) return 0 rows for us, as they did in the authors' data |
| E4 | go-tpc schema has PRIMARY KEYs + secondary indexes | the authors' DDL (`tools/repartitioning.get_create_table_sql`) has no keys at all | we keep the keys for every system. Without them the OLTP point lookups become full scans |

## Data (task 1)
| # | Change | Why |
|---|---|---|
| D1 | `date_fix.py`: `o_entry_d = 2024-10-23 17:03:47 + (CRC32(w-d-o) mod 601538 s)` (uniform over 7 days, independent of o_id); `ol_delivery_d = o_entry_d` of the parent order where it was not NULL; `h_date = c_since = 2024-10-23 17:03:47` | go-tpc stamped every row with the load time (2026-11-29), outside every query window. The authors' metadata gives range [2024-10-23 17:03:47, 2024-11-06 15:15:03] with 4-bucket counts o_entry_d [62012, 61956, 525, 545], ol_delivery_d [437420, 438568, 4465, 4609], h_date [123883, 0, 0, 1030]. That means the loaded rows were spread evenly over the first 7 days, and history rows sat at load time. Result: `o_entry_d > '2024-10-28 17:00'` selects 28.0% of rows, `ol_delivery_d` in [10-23 17:00, 10-28 17:00) selects 72% of delivered lines |
| D2 | During the benchmark, `NOW()` in the upstream transactions is mapped into the authors' window (`SET @@timestamp = 2024-10-31 00:00:00 + elapsed`, set on every new connection, for both systems) | with the real clock (2026), new rows would fail every `< '2025-10-23'` predicate. The authors ran in Oct/Nov 2024, so their new rows fell inside the windows |

## Monitoring / freshness (task 2)
| # | Change | Why |
|---|---|---|
| M1 | `sync_metrics_collector_local.py` is injected as `collector.sync_metrics_collector` (sys.modules monkeypatch) and uses `http://127.0.0.1:9090` with a 5 s timeout | upstream hardcodes `10.77.110.144:9090` with no timeout, so it hangs |
| M2 | upstream "Sync LATENCY" is recorded as `upstream_sync_latency_wallclock_s` | it is only end minus start Prometheus sample timestamp, i.e. the run's wall-clock length, not a freshness measure |
| M3 | added freshness measures: (a) Prometheus histograms over the run window: `tiflash_syncing_data_freshness`, `tiflash_raft_wait_index_duration_seconds`, `tiflash_raft_read_index_duration_seconds` (mean/p50/p95/p99); (b) a probe that inserts 1 row/s into `<db>.fresh_probe` (TiFlash replica) and times until a TiFlash-only read (`tidb_isolation_read_engines='tiflash'`) returns it | the paper measures freshness only inside H-Score; TiDB reads are always consistent, so the cost of staleness shows up as wait-index time |

## Search (task 3)
| # | Finding / change | Effect |
|---|---|---|
| S1 | `advisor.py` run **unmodified** (6000 iterations, max_depth 25) | 125 s, 127 s, 143 s wall for 3 runs |
| S2 | **Upstream bug:** `dict_tmp['replicas'] = table_column.columns` makes `replicas` and `columns` the same list, so every "remove replica" action also removes the column from `columns` in the output JSON. As a result `table_data_modify.py`'s `replica_columns != columns` test is always False and the upstream applier would never split a table | our applier uses the metadata class's `.columns` as the true column list |
| S3 | MCTS is unseeded, and 3 full runs gave 3 different layouts (see results/step2/layout_comparison.txt and results/best_advisor_0717_6000*.txt) | "the" Jasper layout is not reproducible run to run |
| S4 | the logging calls at the end of advisor.py raise `TypeError: not all arguments converted` (logging.info with extra args) | harmless. The JSON output is written before them |
| S5 | there is no complete optimizer-based ("Jasper-Optimizer") search in the repo. `test_optimizer_latency.py` only times 22 `EXPLAIN`s, and `estimator/get_ch_plan.py` only prints `EXPLAIN ANALYZE` operators | not run. 22 EXPLAINs take 0.14 s here, so 6000 evaluations x 22 EXPLAINs is about 14 min, but EXPLAIN only sees physically existing layouts (TiDB has no hypothetical partitions or column replicas), so each candidate would have to be materialised (about 1-2 min per layout at 4 wh) |

## Layout application (task 4, `apply_layout.py`)
| # | Upstream (`table_data_modify.py` + `repartitioning.py`) | Ours | Why |
|---|---|---|---|
| A1 | Dumpling dumps + `mysql <` load, hardcoded paths/IP | `CREATE TABLE` + chunked `INSERT ... SELECT` from `ch` | portability. Same rows |
| A2 | DDL from `get_create_table_sql` (no keys). Columns assigned to parts by a substring test on DDL lines | DDL from `SHOW CREATE TABLE ch.<t>`. Columns assigned by exact name. A PK/index is kept in a part iff all its columns are in that part (PKs stay CLUSTERED) | E4. Substring matching is fragile (e.g. index lines would be duplicated) |
| A3 | partitioned tables get no special key handling (their tables had no keys) | when a PRIMARY/UNIQUE key does not contain all partition columns (a TiDB requirement), it is demoted to a non-unique KEY. This happened for `orders_part2` (o_ol_cnt,o_id), `order_line_part2` (ol_delivery_d), `supplier_part2` (s_nationkey) | otherwise TiDB rejects the DDL |
| A4 | full-replica table: single table, **no** `SET TIFLASH REPLICA` | single table **with** a TiFlash replica. `replica_partition_keys` is ignored (as upstream; TiFlash replicas follow the row table's partitioning in TiDB) | the advisor models this case as a full column replica, and TiDB default has one |
| A5 | a partition key that is not a column of that part makes the DDL fail | the key is dropped with a NOTE | happens for our own run-1 output (orders: replica partition key o_ol_cnt was removed from the replica) |
| A6 | partition bounds: min/max from `ch_bak`, 4 equal-width ranges, RANGE COLUMNS | same, but min/max read from `ch` | |
| A7 | `force_split` flag (ours) | split even when part2 holds every column | the hardcoded workload has `orders_part1` / `order_line_part1` = PK only, which the upstream JSON cannot express once S2 is fixed |

## Jasper layout used for the benchmark (task 5)
| # | Choice | Why |
|---|---|---|
| L1 | `ch_test` = the vertical split implied by the hardcoded Jasper workload (`test_advisor.py` OLTP + `workloadd_rewrite_0325.sql`): part2 (TiFlash) = exactly the columns these statements use through `<t>_part2`, part1 = the rest + PK. Horizontal partitioning is taken from **our** run-1 search (partition_keys → part1, replica_partition_keys → part2) | the hardcoded workload only runs against that split. Partitioning is not visible in the SQL |
| L2 | `region`: `r_comment` placed in part1 (row-only), part2 = PK only | the SQL reads `region_part1` (r_regionkey, r_name), so r_comment's placement is unknown |
| L2b | sensitivity DB `ch_test_np` = the same vertical split with no horizontal partitions (system `jasper_nopart`, `run_bench_step2_np.sh`) | separates the effect of the vertical split from our partition keys, whose PK demotions (A3) slow down Delivery |
| L3 | our own search layout differs completely from the hardcoded one (only 5 tables split, with different columns). It is built as `ch_own` (applier check only) but not benchmarked, because the hardcoded SQL/txns cannot run on it and the repo has no query rewriter for it | |

## Workload / driver (task 6, `htap_driver.py`)
| # | Upstream | Ours | Why |
|---|---|---|---|
| W1 | `workloadd_rewrite_0325.sql` lower-cases **string literals** ('EUROPE'→'europe', 'GERMANY'→'germany', 'PR%'→'pr%', '%BB'→'%bb', 'A%'→'a%', ...). The columns are `utf8mb4_bin` (also in the authors' DDL), so these predicates stop matching | main Jasper runs use `sql/workloadd_rewrite_0325_casefixed.sql` (literals restored from workloadd.sql). Verified: all 22 queries return results identical (md5) to TiDB default. The upstream file is run as a sensitivity system `jasper_upstreamsql` | with the upstream file, Q2/Q3/Q9/Q11/Q20/Q21 return different (mostly empty) results, which makes Jasper look faster for the wrong reason |
| W2 | `test_tidb.py` / `test_advisor.py` mains use different thread counts (20/5 vs 3/1) | one driver: 4 TP + 4 AP clients for both, 200 ops per client (Balanced = 1:1 TP:AP operations, paper §6.1.2 / §6.2), completion time = until all clients finish | fair comparison |
| W3 | OLAP timer stops before `fetchall()` | latency includes `fetchall()` (upstream-style exec-only time also recorded) | |
| W4 | AP query = `random.randint(1,22)` from the shared global RNG | the same distribution, from a per-client seeded RNG, so both systems run identical query sequences | |
| W5 | AP threads stop when the first TP thread finishes | every client runs its fixed number of ops | paper: fixed number of operations per client |
| W6 | OLTP: the upstream transaction functions, unchanged (`TP_Workload_Genrator.generate_*` from test_tidb.py for TiDB and test_advisor.py for Jasper; they differ only in table names), with the upstream mix 45/43/4/4/4 and one connection per txn. Only `get_connection` is redirected (DB name + clock, D2) | | |
| W7 | known upstream txn quirks kept: New-Order reads `d_next_o_id` without `FOR UPDATE`, so concurrent New-Orders can hit duplicate keys (counted as failed txns). `max_ol_cnt=1` (1 line per order). The swapped `o_ol_cnt`/`o_all_local` in the Jasper New-Order is harmless because both are 1 | | |
| W8 | each system runs on its own copy (`ch_tidb`, `ch_test`) built from the date-fixed `ch`. 1 warm-up (discarded) + 3 measured reps, interleaved TiDB / Jasper / Jasper-upstream-SQL. DBs are not reset between reps (OLTP adds about 0.5% rows per run, the same for both) | | |
