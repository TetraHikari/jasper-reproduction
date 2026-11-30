"""Step 3b: markdown summary tables (E1 at 4/50 wh, step-2 balanced old vs new driver, E2/E3 at 50 wh)
-> results/step3/summary_step3b.md"""
import json, os

R = os.path.expanduser("~/Jasper-repro/results")
S3 = os.path.join(R, "step3")
PAPER_E1 = {1: 16.5, 10: 74.4}
out = []


def agg(*p):
    f = os.path.join(*p, "aggregate.json")
    return json.load(open(f)) if os.path.exists(f) else None


def paired(path, s, b, key):
    """mean ± std over reps of the per-rep % difference s vs b (same seed => same query/txn sequence)."""
    import glob, statistics
    v = []
    for f in sorted(glob.glob(os.path.join(path, f"{s}_rep*.summary.json"))):
        g = f.replace(f"/{s}_rep", f"/{b}_rep")
        if os.path.exists(g):
            x, y = json.load(open(f))[key], json.load(open(g))[key]
            v.append((x - y) / y * 100)
    if not v:
        return "-"
    return f"{statistics.mean(v):+.1f} ± {statistics.stdev(v) if len(v) > 1 else 0:.1f}%"


def ms(a, s, k):
    v = a[s][k]
    return f"{v[0]:.3f} ± {v[1]:.3f}"


def pct(a, s, b, k):
    return (a[s][k][0] - a[b][k][0]) / a[b][k][0] * 100


AL, EX, CT = "ap_latency_avg_s", "ap_exec_only_avg_s(upstream timer)", "completion_time_s"
out.append("## E1 (Fig 1b): OLAP latency, TiDB default, 4 TP + 4 AP clients\n")
out.append("| scale / driver | TP:AP | OLAP only (s) | sync off (s) | sync on (s) | on vs off | paired per rep | paper | OLTP-running vs OLAP-only (on) | exec-only: only / off / on (s) |")
out.append("|---|---|---|---|---|---|---|---|---|---|")
for lab, base, on, oo_dir in (("4 wh, threaded (step 3)", os.path.join(S3, "e1_4wh"), "sync_on", None),
                              ("4 wh, multi-process", os.path.join(S3, "e1_4wh_mp"), "sync_on", None),
                              ("50 wh, multi-process", os.path.join(S3, "e2_50wh"), "tidb", os.path.join(S3, "e2_50wh", "olap_only_t8"))):
    for r in (1, 10):
        a = agg(base, f"tpap{r}to1_t8")
        if not a or on not in a or "sync_off" not in a:
            continue
        oo = a.get("olap_only") or ((agg(oo_dir) or {}).get("olap_only") if oo_dir else None)
        if oo is None and r == 10:
            a1 = agg(base, "tpap1to1_t8")
            oo = a1.get("olap_only") if a1 else None
        oos = f"{oo[AL][0]:.3f} ± {oo[AL][1]:.3f}" if oo else "-"
        oon = f"{(a[on][AL][0] - oo[AL][0]) / oo[AL][0] * 100:+.1f}%" if oo else "-"
        exs = f"{oo[EX][0]:.3f} / " if oo else "- / "
        exs += f"{a['sync_off'][EX][0]:.3f} / {a[on][EX][0]:.3f}"
        out.append(f"| {lab} | {r}:1 | {oos} | {ms(a, 'sync_off', AL)} | {ms(a, on, AL)} | "
                   f"{pct(a, on, 'sync_off', AL):+.1f}% | {paired(os.path.join(base, 'tpap%dto1_t8' % r), on, 'sync_off', 'ap_latency_avg_s')} | +{PAPER_E1[r]}% | {oon} | {exs} |")

out.append("\n## Step-2 balanced 4 wh (4TP+4AP, 200 ops/client): threaded vs multi-process driver\n")
out.append("| driver | system | completion (s) | % vs TiDB | OLAP avg (s) | OLAP exec-only (s) | OLTP tps | OLTP lat (s) |")
out.append("|---|---|---|---|---|---|---|---|")
for lab, a, names in (("threaded", agg(R, "step2", "balanced_4tp_4ap_n200"), ("tidb", "jasper_nopart", "jasper")),
                      ("multi-process", agg(S3, "step2_balanced_mp", "tpap1to1_t8"), ("tidb", "jasper_np", "jasper"))):
    if not a:
        continue
    for s in names:
        if s in a:
            out.append(f"| {lab} | {s} | {ms(a, s, CT)} | {pct(a, s, 'tidb', CT):+.1f}% | {ms(a, s, AL)} | {ms(a, s, EX)} | "
                       f"{ms(a, s, 'tp_throughput_tps')} | {ms(a, s, 'tp_latency_avg_s')} |")

out.append("\n## E2/E3 at 50 wh (T threads = T/2 TP + T/2 AP clients; 20 AP queries per AP client, TP txns = ratio x 20)\n")
out.append("Paper: Jasper -20.72% .. -40.59% completion time (Fig 6), -39.7% OLAP latency with comparable OLTP throughput (Fig 7).\n")
out.append("| setting | system | completion (s) | % vs TiDB | paired % | OLAP avg (s) | % | OLAP p95 (s) | exec-only (s) | OLTP tps | % | NewOrder / Payment / Delivery lat (s) | probe fresh (ms) | peak RSS TiKV/TiFlash/TiDB (GB) |")
out.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
E2 = os.path.join(S3, "e2_50wh")
for T in (8, 16, 4):
    for d, lab in ((f"tpap10to1_t{T}", f"10:1 @{T}"), (f"tpap1to1_t{T}", f"1:1 @{T}"), (f"tpap1to10_t{T}", f"1:10 @{T}")):
        a = agg(E2, d)
        if not a:
            continue
        for s in ("tidb", "jasper_np", "jasper", "sync_off"):
            if s not in a:
                continue
            pt = a[s]["per_txn_avg_s"]
            rss = "/".join(f"{a[s][k][0] / 1024:.1f}" for k in ("rss_peak_tikv_mb", "rss_peak_tiflash_mb", "rss_peak_tidb_mb")) if "rss_peak_tikv_mb" in a[s] else "-"
            out.append(f"| {lab} | {s} | {ms(a, s, CT)} | {pct(a, s, 'tidb', CT):+.1f}% | {paired(os.path.join(E2, d), s, 'tidb', 'completion_time_s') if s != 'tidb' else '-'} | {ms(a, s, AL)} | {pct(a, s, 'tidb', AL):+.1f}% | "
                       f"{a[s]['ap_latency_p95_s'][0]:.2f} | {a[s][EX][0]:.3f} | {ms(a, s, 'tp_throughput_tps')} | {pct(a, s, 'tidb', 'tp_throughput_tps'):+.1f}% | "
                       f"{pt['new_order'][0]:.3f} / {pt['payment'][0]:.3f} / {pt['delivery'][0]:.3f} | {a[s]['probe_visible_avg_s'][0] * 1000:.0f} | {rss} |")
txt = "\n".join(out)
open(os.path.join(S3, "summary_step3b.md"), "w").write(txt + "\n")
print(txt)
