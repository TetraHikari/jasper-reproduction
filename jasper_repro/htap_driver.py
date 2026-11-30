"""Task 6: one HTAP driver for both TiDB-default and Jasper (same code path, same mix).

* OLTP: the upstream transaction functions themselves (TP_Workload_Genrator.generate_* from
  dev/workload/test_tidb.py for TiDB default, dev/workload/test_advisor.py for Jasper; the two
  differ only in the table names they use). Txn-type mix = upstream Workload_Parameter
  (45/43/4/4/4). One new connection per txn, as upstream.
* OLAP: the upstream 22-query files (workloadd.sql for TiDB, the rewritten file for Jasper),
  query chosen uniformly at random like upstream generate_ap(), but from a per-client seeded RNG
  so both systems execute the identical query sequence. Latency includes fetchall() (upstream
  stops its timer before fetchall(); we also record that "exec-only" time).
* Paper §6.1/6.2: clients each send either TP or AP requests; fixed number of operations per
  client; Balanced = 1:1 TP:AP operations. Completion time = time until every client finished.
* NOW() inside the upstream txns is mapped into the authors' date window with SET @@timestamp
  (clock = CLOCK_BASE + elapsed real time) so new rows fall inside the queries' windows as they
  did for the authors in Oct/Nov 2024 (see CHANGES.md).
* Freshness: Prometheus TiFlash histograms over the run window + an insert-then-read-from-TiFlash
  probe on a 1-row-per-second probe table in the same DB.
"""
import argparse, csv, io, json, os, random, sys, threading, time, contextlib, statistics
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
DEV = os.path.expanduser("~/Jasper/dev")
sys.path[:0] = [HERE, DEV, os.path.join(DEV, "workload")]

import mysql.connector  # noqa: E402
import sync_metrics_collector_local as smc  # noqa: E402
import collector  # noqa: E402,F401
sys.modules["collector.sync_metrics_collector"] = smc   # task 2 monkeypatch (before importing test_*.py)
collector.sync_metrics_collector = smc

CLOCK_BASE = datetime(2024, 10, 31, 0, 0, 0).timestamp()
T0 = time.time()


def shifted_epoch():
    return CLOCK_BASE + (time.time() - T0)


def make_conn_factory(db):
    def get_connection(autocommit: bool = True):
        c = mysql.connector.connect(host="127.0.0.1", port=4000, user="root", database=db,
                                    autocommit=autocommit, use_pure=True)
        cur = c.cursor()
        cur.execute(f"SET @@timestamp = {shifted_epoch():.6f}")
        cur.close()
        return c
    return get_connection


class Recorder:
    def __init__(self):
        self.rows, self.lock = [], threading.Lock()

    def add(self, **kw):
        with self.lock:
            self.rows.append(kw)


def tp_client(wl, cid, n_ops, rec, seed):
    param = wl.Workload_Parameter()
    gen = wl.TP_Workload_Genrator(param.max_w_id)
    rng = random.Random(seed * 7919 + cid)
    kinds = [("new_order", param.new_order_ratio, gen.generate_new_order),
             ("payment", param.payment_ratio, gen.generate_payment),
             ("order_status", param.order_status_ratio, gen.generate_order_status),
             ("delivery", param.delivery_ratio, gen.generate_delivery),
             ("stock_level", param.stock_level_ratio, gen.generate_stock_level)]
    for i in range(n_ops):
        x, acc = rng.random(), 0.0
        for name, p, fn in kinds:
            acc += p
            if x <= acc:
                break
        t = time.time()
        ok, err = 1, ""
        try:
            fn()
        except Exception as e:
            ok, err = 0, type(e).__name__ + ":" + str(e)[:120]
        rec.add(kind="tp", client=cid, op=name, seq=i, t_start=t - T_RUN0, latency_s=time.time() - t,
                exec_only_s="", rows="", ok=ok, err=err)


def ap_client(get_conn, sqls, cid, n_ops, rec, seed):
    rng = random.Random(seed * 104729 + 1000 + cid)
    for i in range(n_ops):
        qn = rng.randint(1, 22)
        t = time.time()
        ok, err, nrows, t_exec = 1, "", -1, float("nan")
        try:
            with get_conn(autocommit=False) as c:
                with c.cursor() as cur:
                    cur.execute(sqls[qn - 1])
                    t_exec = time.time() - t
                    nrows = len(cur.fetchall())
        except Exception as e:
            ok, err = 0, type(e).__name__ + ":" + str(e)[:120]
        rec.add(kind="ap", client=cid, op=f"Q{qn}", seq=i, t_start=t - T_RUN0, latency_s=time.time() - t,
                exec_only_s=t_exec, rows=nrows, ok=ok, err=err)


def freshness_probe(db, stop, out):
    w = mysql.connector.connect(host="127.0.0.1", port=4000, user="root", database=db, autocommit=True)
    r = mysql.connector.connect(host="127.0.0.1", port=4000, user="root", database=db, autocommit=True)
    wc, rc = w.cursor(), r.cursor()
    rc.execute("SET SESSION tidb_isolation_read_engines = 'tiflash'")
    rc.execute("SELECT COALESCE(MAX(id),0) FROM fresh_probe")
    pid = rc.fetchone()[0]
    while not stop.is_set():
        pid += 1
        wc.execute(f"INSERT INTO fresh_probe VALUES ({pid}, {time.time()})")
        t = time.time()
        polls = 0
        while True:
            polls += 1
            rc.execute(f"SELECT COUNT(*) FROM fresh_probe WHERE id = {pid}")
            if rc.fetchone()[0] == 1 or time.time() - t > 60:
                break
        out.append({"id": pid, "visible_after_s": time.time() - t, "polls": polls, "t": t - T_RUN0})
        stop.wait(1.0)
    w.close(); r.close()


def summarize(rows, wall, tp_end, fresh_probe, prom):
    tp = [r for r in rows if r["kind"] == "tp"]
    ap = [r for r in rows if r["kind"] == "ap"]
    tp_ok = [r for r in tp if r["ok"]]
    ap_ok = [r for r in ap if r["ok"]]

    def pct(v, q):
        v = sorted(v)
        return v[min(len(v) - 1, int(round(q * (len(v) - 1))))] if v else float("nan")
    s = {"completion_time_s": wall, "tp_phase_s": tp_end,
         "tp_committed": len(tp_ok), "tp_failed": len(tp) - len(tp_ok),
         "tp_throughput_tps": len(tp_ok) / tp_end if tp_end else float("nan"),
         "tp_latency_avg_s": statistics.mean(r["latency_s"] for r in tp_ok) if tp_ok else float("nan"),
         "tp_latency_p95_s": pct([r["latency_s"] for r in tp_ok], 0.95),
         "ap_done": len(ap_ok), "ap_failed": len(ap) - len(ap_ok),
         "ap_latency_avg_s": statistics.mean(r["latency_s"] for r in ap_ok) if ap_ok else float("nan"),
         "ap_latency_p95_s": pct([r["latency_s"] for r in ap_ok], 0.95),
         "ap_exec_only_avg_s": statistics.mean(r["exec_only_s"] for r in ap_ok) if ap_ok else float("nan"),
         "ap_throughput_qps": len(ap_ok) / wall,
         # step 3: AP queries that STARTED while TP clients were still running (= ran under OLTP writes)
         "ap_during_tp_n": len([r for r in ap_ok if r["t_start"] < tp_end]),
         "ap_during_tp_latency_avg_s": (statistics.mean(r["latency_s"] for r in ap_ok if r["t_start"] < tp_end)
                                        if any(r["t_start"] < tp_end for r in ap_ok) else float("nan")),
         "per_txn": {}, "per_query": {}, "errors": {}}
    for r in tp + ap:
        if not r["ok"]:
            k = r["err"].split(":")[0] + ":" + r["op"]
            s["errors"][k] = s["errors"].get(k, 0) + 1
    for name in sorted({r["op"] for r in tp_ok}):
        v = [r["latency_s"] for r in tp_ok if r["op"] == name]
        s["per_txn"][name] = {"n": len(v), "avg_s": statistics.mean(v), "p95_s": pct(v, 0.95)}
    for q in range(1, 23):
        v = [r["latency_s"] for r in ap_ok if r["op"] == f"Q{q}"]
        if v:
            s["per_query"][f"Q{q}"] = {"n": len(v), "avg_s": statistics.mean(v), "p95_s": pct(v, 0.95),
                                       "rows": [r["rows"] for r in ap_ok if r["op"] == f"Q{q}"][0]}
    fv = [x["visible_after_s"] for x in fresh_probe]
    s["freshness_probe"] = {"n": len(fv), "avg_s": statistics.mean(fv) if fv else float("nan"),
                            "p95_s": pct(fv, 0.95), "max_s": max(fv) if fv else float("nan")}
    s["prometheus"] = prom
    return s


def main():
    global T_RUN0
    ap = argparse.ArgumentParser()
    ap.add_argument("--system", required=True)
    ap.add_argument("--db", required=True)
    ap.add_argument("--oltp-module", required=True, choices=["test_tidb", "test_advisor"])
    ap.add_argument("--olap-sql", required=True)
    ap.add_argument("--tp-clients", type=int, default=4)
    ap.add_argument("--ap-clients", type=int, default=4)
    ap.add_argument("--tp-ops", type=int, default=100, help="txns per TP client")
    ap.add_argument("--ap-ops", type=int, default=100, help="queries per AP client")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--tag", default="")
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-w-id", type=int, default=4,
                    help="step 3: warehouses the upstream OLTP txns draw w_id from (upstream hardcodes 4)")
    ap.add_argument("--tp-db", default=None,
                    help="step 3 / E1 sync-off: DB the TP clients write to (default = --db). The AP clients "
                         "and the freshness probe always use --db")
    a = ap.parse_args()
    a.tp_db = a.tp_db or a.db
    os.makedirs(a.out, exist_ok=True)
    wl = __import__(a.oltp_module)
    get_conn = make_conn_factory(a.db)
    wl.get_connection = make_conn_factory(a.tp_db)   # upstream txns hardcode ch_test / ch; redirect + clock shift
    _orig_init = wl.Workload_Parameter.__init__

    def _init(self, _o=_orig_init, _w=a.max_w_id):
        _o(self)
        self.max_w_id = _w
    wl.Workload_Parameter.__init__ = _init          # every upstream txn builds its own Workload_Parameter()
    sqls = [q.strip() for q in open(a.olap_sql).read().split(";") if q.strip()]
    assert len(sqls) == 22
    c = mysql.connector.connect(host="127.0.0.1", port=4000, user="root", database=a.db, autocommit=True)
    cur = c.cursor()
    cur.execute("SELECT COUNT(*) FROM information_schema.tiflash_replica WHERE TABLE_SCHEMA=%s AND AVAILABLE=0", (a.db,))
    assert cur.fetchone()[0] == 0, "TiFlash replicas not available"
    c.close()

    rec, probe, stop = Recorder(), [], threading.Event()
    log = open(os.path.join(a.out, f"{a.tag}.stdout.log"), "w")
    T_RUN0 = time.time()
    t_start = time.time()
    pth = threading.Thread(target=freshness_probe, args=(a.db, stop, probe), daemon=True)
    pth.start()
    tps = [threading.Thread(target=tp_client, args=(wl, i, a.tp_ops, rec, a.seed)) for i in range(a.tp_clients)]
    aps = [threading.Thread(target=ap_client, args=(get_conn, sqls, i, a.ap_ops, rec, a.seed)) for i in range(a.ap_clients)]
    with contextlib.redirect_stdout(log):   # upstream txns print a line per txn
        for th in tps + aps:
            th.start()
        for th in tps:
            th.join()
        tp_end = time.time() - t_start
        for th in aps:
            th.join()
    wall = time.time() - t_start
    stop.set(); pth.join(timeout=70)
    t_end = time.time()
    time.sleep(16)   # let Prometheus scrape the last interval
    prom = smc.freshness_report(t_start, t_end)
    s = summarize(rec.rows, wall, tp_end, probe, prom)
    s.update({"system": a.system, "db": a.db, "oltp_module": a.oltp_module, "olap_sql": a.olap_sql,
              "tp_clients": a.tp_clients, "ap_clients": a.ap_clients, "tp_ops": a.tp_ops, "ap_ops": a.ap_ops,
              "seed": a.seed, "tag": a.tag, "max_w_id": a.max_w_id, "tp_db": a.tp_db, "t_start_unix": t_start, "t_end_unix": t_end})
    with open(os.path.join(a.out, f"{a.tag}.ops.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["kind", "client", "op", "seq", "t_start", "latency_s", "exec_only_s", "rows", "ok", "err"])
        w.writeheader(); w.writerows(rec.rows)
    json.dump(probe, open(os.path.join(a.out, f"{a.tag}.probe.json"), "w"))
    json.dump(s, open(os.path.join(a.out, f"{a.tag}.summary.json"), "w"), indent=2)
    print(json.dumps({k: v for k, v in s.items() if k not in ("per_query", "per_txn", "prometheus")}, indent=1))


T_RUN0 = time.time()
if __name__ == "__main__":
    main()
