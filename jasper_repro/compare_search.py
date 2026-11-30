"""Step 3 task 3: compare seeded advisor outputs (layout per run, reward, wall/CPU time, determinism).
usage: compare_search.py results/step3/search > results/step3/search/comparison.txt"""
import json, os, re, sys, glob, hashlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from apply_layout import TABLE_CLS  # noqa: E402

d = sys.argv[1]
runs = {}
for wd in sorted(glob.glob(os.path.join(d, "*"))):
    f = os.path.join(wd, "Output", "best_advisor_0717_6000.txt")
    if not os.path.exists(f):
        continue
    lay = json.load(open(f))
    log = open(os.path.join(wd, "advisor.log")).read()
    rj = json.load(open(os.path.join(wd, "run.json"))) if os.path.exists(os.path.join(wd, "run.json")) else {}
    rew = re.search(r"最佳收益:\s*([-\d.eE]+)", log)
    dep = re.search(r"层数:\s*(\d+)", log)
    summ = {}
    for t in lay:
        cols = TABLE_CLS[t["name"]]().columns
        removed = [c for c in cols if c not in t["replicas"]]   # S2: compare with the true column list
        summ[t["name"]] = {"split": bool(removed), "row_only_cols": removed,
                           "pk": t["partition_keys"], "rpk": t["replica_partition_keys"]}
    h = hashlib.md5(json.dumps(summ, sort_keys=True).encode()).hexdigest()[:8]
    runs[os.path.basename(wd)] = {"reward": float(rew.group(1)) if rew else None, "depth": int(dep.group(1)) if dep else None,
                                  "wall_s": rj.get("wall_s"), "cpu_s": rj.get("cpu_s"), "load1": rj.get("loadavg1_at_end"),
                                  "layout_md5": h, "tables": summ}
print(f"{'run':22s} {'reward':>10s} {'depth':>5s} {'wall_s':>7s} {'cpu_s':>7s} {'load1':>6s} layout_md5 #split #partitioned")
for k, r in runs.items():
    ns = sum(v["split"] for v in r["tables"].values())
    npart = sum(bool(v["pk"] or v["rpk"]) for v in r["tables"].values())
    print(f"{k:22s} {r['reward'] if r['reward'] is not None else float('nan'):10.4f} {r['depth'] or -1:5d} "
          f"{(r['wall_s'] or float('nan')):7.1f} {(r['cpu_s'] or float('nan')):7.1f} {(r['load1'] or float('nan')):6.1f} {r['layout_md5']}   {ns:5d} {npart:5d}")
print()
tables = list(next(iter(runs.values()))["tables"])
for t in tables:
    print(f"== {t}")
    for k, r in runs.items():
        v = r["tables"][t]
        print(f"   {k:22s} split={str(v['split']):5s} row_only={v['row_only_cols']} pk={v['pk']} rpk={v['rpk']}")
json.dump(runs, open(os.path.join(d, "comparison.json"), "w"), indent=1)
