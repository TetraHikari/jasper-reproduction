"""Aggregate htap_driver summaries: mean ± std over measured reps (warm-up excluded), % vs TiDB."""
import json, glob, os, sys, statistics, csv

d = sys.argv[1]
S = {}
for f in sorted(glob.glob(os.path.join(d, "*.summary.json"))):
    s = json.load(open(f))
    if s["tag"].startswith("warmup") or s["tag"].startswith("smoke"):
        continue
    S.setdefault(s["system"], []).append(s)

METRICS = [
    ("completion_time_s", lambda s: s["completion_time_s"]),
    ("ap_latency_avg_s", lambda s: s["ap_latency_avg_s"]),
    ("ap_latency_p95_s", lambda s: s["ap_latency_p95_s"]),
    ("ap_exec_only_avg_s(upstream timer)", lambda s: s["ap_exec_only_avg_s"]),
    ("ap_during_tp_latency_avg_s", lambda s: s.get("ap_during_tp_latency_avg_s", float("nan"))),
    ("ap_during_tp_n", lambda s: s.get("ap_during_tp_n", float("nan"))),
    ("tp_phase_s", lambda s: s["tp_phase_s"]),
    ("tp_throughput_tps", lambda s: s["tp_throughput_tps"]),
    ("tp_latency_avg_s", lambda s: s["tp_latency_avg_s"]),
    ("tp_latency_p95_s", lambda s: s["tp_latency_p95_s"]),
    ("tp_failed", lambda s: s["tp_failed"]),
    ("probe_visible_avg_s", lambda s: s["freshness_probe"]["avg_s"]),
    ("probe_visible_p95_s", lambda s: s["freshness_probe"]["p95_s"]),
    ("prom_syncing_freshness_mean_s", lambda s: s["prometheus"]["tiflash_syncing_data_freshness_s"]["mean"]),
    ("prom_syncing_freshness_p99_s", lambda s: s["prometheus"]["tiflash_syncing_data_freshness_s"]["p99"]),
    ("prom_wait_index_mean_s", lambda s: s["prometheus"]["tiflash_raft_wait_index_duration_s"]["mean"]),
    ("rss_peak_tikv_mb", lambda s: s.get("rss_peak_mb", {}).get("tikv", float("nan"))),
    ("rss_peak_tiflash_mb", lambda s: s.get("rss_peak_mb", {}).get("tiflash", float("nan"))),
    ("rss_peak_tidb_mb", lambda s: s.get("rss_peak_mb", {}).get("tidb", float("nan"))),
    ("rss_peak_clients_total_mb", lambda s: s.get("rss_peak_mb", {}).get("clients_total", float("nan"))),
    ("rss_peak_host_used_mb", lambda s: s.get("rss_peak_mb", {}).get("host_used", float("nan"))),
    ("upstream_sync_latency_wallclock_s", lambda s: s["prometheus"]["upstream_sync_latency_wallclock_s"]),
]


def ms(v):
    v = [x for x in v if x == x]
    if not v:
        return float("nan"), float("nan")
    return statistics.mean(v), (statistics.stdev(v) if len(v) > 1 else 0.0)


agg = {}
for sysname, runs in S.items():
    agg[sysname] = {"n_reps": len(runs)}
    for name, fn in METRICS:
        agg[sysname][name] = ms([fn(r) for r in runs])
    agg[sysname]["per_query_avg_s"] = {q: ms([r["per_query"].get(q, {}).get("avg_s", float("nan")) for r in runs])
                                       for q in [f"Q{i}" for i in range(1, 23)]}
    agg[sysname]["per_txn_avg_s"] = {t: ms([r["per_txn"].get(t, {}).get("avg_s", float("nan")) for r in runs])
                                     for t in ["new_order", "payment", "order_status", "delivery", "stock_level"]}

BASE = "tidb" if "tidb" in agg else ("sync_on" if "sync_on" in agg else None)   # step 3: E1 baseline = sync_on
systems = sorted(agg, key=lambda x: (x != BASE, x))
if not systems:
    sys.exit("no measured runs found in " + d)
print("config:", {k: S[systems[0]][0][k] for k in ("tp_clients", "ap_clients", "tp_ops", "ap_ops")})
print(f"{'metric':38s}" + "".join(f"{s:>30s}" for s in systems) + "".join(f"{'%vs tidb ' + s:>28s}" for s in systems[1:]))
for name, _ in METRICS:
    row = f"{name:38s}"
    for s in systems:
        m, sd = agg[s][name]
        row += f"{m:>18.4f} ± {sd:<9.4f}"
    base = agg[BASE][name][0] if BASE else float("nan")
    for s in systems[1:]:
        row += f"{(agg[s][name][0] - base) / base * 100 if base else float('nan'):>27.1f}%"
    print(row)
print("\nper-query avg latency (s), mean over reps")
for q in [f"Q{i}" for i in range(1, 23)]:
    print(f"{q:5s}" + "".join(f"{agg[s]['per_query_avg_s'][q][0]:>12.3f}" for s in systems))
print("\nper-txn avg latency (s)")
for t in ["new_order", "payment", "order_status", "delivery", "stock_level"]:
    print(f"{t:13s}" + "".join(f"{agg[s]['per_txn_avg_s'][t][0]:>12.4f}" for s in systems))
json.dump(agg, open(os.path.join(d, "aggregate.json"), "w"), indent=1)
with open(os.path.join(d, "runs.csv"), "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["system", "tag"] + [n for n, _ in METRICS])
    for s in systems:
        for r in S[s]:
            w.writerow([s, r["tag"]] + [fn(r) for _, fn in METRICS])
