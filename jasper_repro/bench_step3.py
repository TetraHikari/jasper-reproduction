"""Step 3 benchmark orchestrator (E1 sync on/off, E2/E3 TiDB vs Jasper). Resumable: a run whose
<tag>.summary.json exists is skipped. Every setting: 1 warm-up per system (discarded, seed 0) and
REPS measured reps (seeds 1..REPS), systems interleaved within a rep.

Workload definition (paper §6.1.2/§6.2): each client sends only TP or only AP requests; we use
T/2 TP + T/2 AP clients; "TP:AP = r:1" = ratio of TP operations to AP queries, realised as
tp_ops_per_client = r * ap_ops_per_client (fixed number of ops per client; completion time = until
all clients finish).

E1 (Fig 1b): TiDB default layout. sync=on : TP and AP clients on --db (TiFlash replicas receive
the OLTP writes, and TiDB's learner read must wait for them). sync=off: identical OLTP load, but the
TP clients write to a row-store-only copy (--tp-db <db>_row, no TiFlash replica), so the TiFlash
replicas the AP queries read receive no updates (nothing to synchronise).

usage:
  bench_step3.py e1 --db ch50 --row-db ch50_row --wh 50 --ratios 1,10 --threads 8 --ap-ops 20 --out DIR
  bench_step3.py e2 --wh 50 --ratios 10,1 --threads 8,4 --ap-ops 20 --systems tidb:ch50,jasper_np:ch50_test_np,jasper:ch50_test --out DIR
"""
import argparse, os, subprocess, sys, time, json

R = os.path.expanduser("~/Jasper-repro")
W = os.path.expanduser("~/Jasper/dev/workload")
DRV = os.path.join(R, "jasper_repro", "htap_driver_mp.py")   # step 3b (X4): one process per client
if os.environ.get("DRIVER") == "thread":
    DRV = os.path.join(R, "jasper_repro", "htap_driver.py")
PY = os.path.expanduser("~/venv/bin/python")
SQL = {"tidb": os.path.join(W, "workloadd.sql"),
       "jasper": os.path.join(R, "sql", "workloadd_rewrite_0325_casefixed.sql")}
MOD = {"tidb": "test_tidb", "jasper": "test_advisor"}


def run(system, kind, db, tp_db, tpc, apc, tp_ops, ap_ops, wh, tag, seed, out):
    if os.path.exists(os.path.join(out, f"{tag}.summary.json")):
        print(time.strftime("%T"), "skip", tag, flush=True)
        return
    os.makedirs(out, exist_ok=True)
    cmd = [PY, DRV, "--system", system, "--db", db, "--tp-db", tp_db, "--oltp-module", MOD[kind],
           "--olap-sql", SQL[kind], "--tp-clients", str(tpc), "--ap-clients", str(apc),
           "--tp-ops", str(tp_ops), "--ap-ops", str(ap_ops), "--max-w-id", str(wh),
           "--seed", str(seed), "--tag", tag, "--out", out]
    print(time.strftime("%T"), "start", tag, " ".join(cmd[2:]), flush=True)
    t = time.time()
    with open(os.path.join(out, f"{tag}.console.log"), "w") as f:
        rc = subprocess.call(cmd, stdout=f, stderr=subprocess.STDOUT, cwd=W)
    print(time.strftime("%T"), "done", tag, f"rc={rc} {time.time() - t:.0f}s", flush=True)
    time.sleep(5)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("exp", choices=["e1", "e2"])
    ap.add_argument("--db", default="ch50")
    ap.add_argument("--row-db", default="ch50_row")
    ap.add_argument("--wh", type=int, default=50)
    ap.add_argument("--ratios", default="1,10")
    ap.add_argument("--threads", default="8")
    ap.add_argument("--ap-ops", type=int, default=20)
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--ap-div", type=int, default=1, help="for 1toN ratios: ap_ops = ap_ops*N/ap_div")
    ap.add_argument("--systems", default="tidb:ch50,jasper_np:ch50_test_np,jasper:ch50_test")
    ap.add_argument("--olap-only", action="store_true", help="E1: also one OLAP-only reference run set (0 TP clients)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    a.out = os.path.abspath(os.path.expanduser(a.out))   # the driver runs with cwd = upstream workload dir
    for T in [int(x) for x in a.threads.split(",")]:
        for rs in a.ratios.split(","):
            tpc = apc = T // 2
            if "to" in rs:            # "1to10" = TP:AP 1:10: TP clients run --ap-ops txns, AP clients 10x... see W13
                rt, ra = map(int, rs.split("to"))
                tp_ops, ap_ops = a.ap_ops * rt, a.ap_ops * ra // a.ap_div
                out = os.path.join(a.out, f"tpap{rt}to{ra}_t{T}")
            else:
                r = int(rs)
                tp_ops, ap_ops = r * a.ap_ops, a.ap_ops
                out = os.path.join(a.out, f"tpap{r}to1_t{T}")
            if a.exp == "e1":
                systems = [("sync_on", "tidb", a.db, a.db), ("sync_off", "tidb", a.db, a.row_db)]
            else:
                systems = []
                for s in a.systems.split(","):       # name:db[:tp_db]  (step 3b: E1 sync_off can be interleaved with E2)
                    f = s.split(":")
                    name, db, tp_db = f[0], f[1], (f[2] if len(f) > 2 else f[1])
                    kind = "tidb" if name in ("tidb", "sync_on", "sync_off") else "jasper"
                    systems.append((name, kind, db, tp_db))
            for name, kind, db, tp_db in systems:
                run(name, kind, db, tp_db, tpc, apc, tp_ops, ap_ops, a.wh, f"warmup_{name}", 0, out)
            for rep in range(1, a.reps + 1):
                for name, kind, db, tp_db in systems:
                    run(name, kind, db, tp_db, tpc, apc, tp_ops, ap_ops, a.wh, f"{name}_rep{rep}", rep, out)
            if a.exp == "e2" and a.olap_only and "to" not in rs and not os.path.exists(os.path.join(a.out, f"olap_only_t{T}", "aggregate.txt")):
                oo = os.path.join(a.out, f"olap_only_t{T}")   # step 3b: OLAP-only reference once per thread count
                for rep in range(1, a.reps + 1):
                    run("olap_only", "tidb", a.db, a.db, 0, apc, 0, ap_ops, a.wh, f"olap_only_rep{rep}", rep, oo)
                subprocess.call([PY, os.path.join(R, "jasper_repro", "aggregate.py"), oo],
                                stdout=open(os.path.join(oo, "aggregate.txt"), "w"), stderr=subprocess.STDOUT)
            if a.exp == "e1" and a.olap_only:
                for rep in range(1, a.reps + 1):
                    run("olap_only", "tidb", a.db, a.db, 0, apc, 0, ap_ops, a.wh, f"olap_only_rep{rep}", rep, out)
            subprocess.call([PY, os.path.join(R, "jasper_repro", "aggregate.py"), out],
                            stdout=open(os.path.join(out, "aggregate.txt"), "w"), stderr=subprocess.STDOUT)
    print(time.strftime("%T"), "ALL DONE", flush=True)


if __name__ == "__main__":
    main()
