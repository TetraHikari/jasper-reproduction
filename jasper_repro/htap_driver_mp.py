"""Step 3b: multi-process version of htap_driver.py (CHANGES X4).

Identical workload: the TP/AP client functions, connection factory, clock shift, per-client seeded
RNGs, freshness probe and summary are imported from htap_driver.py unchanged. The only difference is
that every TP and every AP client runs in its OWN OS process (multiprocessing, fork start method),
so pure-Python mysql-connector work (packet parsing in fetchall(), upstream txn code) of one client
no longer competes for one GIL with the other clients. The parent process only runs the freshness
probe thread and an RSS sampler; it is otherwise idle.

Extra output (summary.json): "rss_peak_mb" per component (tikv, tiflash, tidb, pd, prometheus,
clients_total, client_max) sampled every 1 s from /proc during the run, and "driver": "mp".
CLI and file formats are the same as htap_driver.py.
"""
import argparse, csv, json, os, pickle, sys, threading, time, contextlib
import multiprocessing as mp

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import htap_driver as hd  # noqa: E402  (does the sys.path setup + collector monkeypatch)
import mysql.connector  # noqa: E402

COMPONENTS = {"tikv": "tikv-server", "tiflash": "TiFlashMain", "tidb": "tidb-server",
              "pd": "pd-server", "prometheus": "prometheus"}


def _rss_kb(pid):
    try:
        with open(f"/proc/{pid}/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1])
    except OSError:
        pass
    return 0


def _component_pids():
    out = {}
    for p in os.listdir("/proc"):
        if not p.isdigit():
            continue
        try:
            comm = open(f"/proc/{p}/comm").read().strip()
        except OSError:
            continue
        for name, c in COMPONENTS.items():
            if comm == c[:15]:
                out.setdefault(name, []).append(int(p))
    return out


def rss_sampler(stop, child_pids, peak):
    comp = _component_pids()
    while True:
        for name, pids in comp.items():
            v = sum(_rss_kb(p) for p in pids) / 1024
            peak[name] = max(peak.get(name, 0.0), v)
        cl = [_rss_kb(p) / 1024 for p in child_pids]
        peak["clients_total"] = max(peak.get("clients_total", 0.0), sum(cl))
        peak["client_max"] = max(peak.get("client_max", 0.0), max(cl) if cl else 0.0)
        try:
            mem = {l.split(":")[0]: int(l.split()[1]) for l in open("/proc/meminfo")}
            peak["host_used"] = max(peak.get("host_used", 0.0), (mem["MemTotal"] - mem["MemAvailable"]) / 1024)
        except Exception:
            pass
        if stop.wait(1.0):
            break


def _child(kind, cid, a, wl, sqls, log_path, res_path):
    # the upstream txns draw their parameters from the global `random` module. After fork every child
    # would inherit the same state (identical w_id/d_id/c_id streams), so reseed it per client. This also
    # makes the TP parameter streams identical across systems for a given --seed (threaded driver: shared,
    # time-seeded global RNG).
    import random
    random.seed(a.seed * 1000003 + cid * 101 + (0 if kind == "tp" else 50))
    rec = hd.Recorder()
    with open(log_path, "a") as log, contextlib.redirect_stdout(log):   # upstream txns print per txn
        t0 = time.time()
        if kind == "tp":
            hd.tp_client(wl, cid, a.tp_ops, rec, a.seed)
        else:
            hd.ap_client(hd.make_conn_factory(a.db), sqls, cid, a.ap_ops, rec, a.seed)
        t1 = time.time()
    with open(res_path, "wb") as f:
        pickle.dump({"rows": rec.rows, "t_begin": t0, "t_end": t1}, f)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--system", required=True)
    p.add_argument("--db", required=True)
    p.add_argument("--oltp-module", required=True, choices=["test_tidb", "test_advisor"])
    p.add_argument("--olap-sql", required=True)
    p.add_argument("--tp-clients", type=int, default=4)
    p.add_argument("--ap-clients", type=int, default=4)
    p.add_argument("--tp-ops", type=int, default=100)
    p.add_argument("--ap-ops", type=int, default=100)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--tag", default="")
    p.add_argument("--out", required=True)
    p.add_argument("--max-w-id", type=int, default=4)
    p.add_argument("--tp-db", default=None)
    a = p.parse_args()
    a.tp_db = a.tp_db or a.db
    a.out = os.path.abspath(a.out)
    os.makedirs(a.out, exist_ok=True)
    wl = __import__(a.oltp_module)
    wl.get_connection = hd.make_conn_factory(a.tp_db)
    _orig_init = wl.Workload_Parameter.__init__

    def _init(self, _o=_orig_init, _w=a.max_w_id):
        _o(self)
        self.max_w_id = _w
    wl.Workload_Parameter.__init__ = _init
    sqls = [q.strip() for q in open(a.olap_sql).read().split(";") if q.strip()]
    assert len(sqls) == 22
    c = mysql.connector.connect(host="127.0.0.1", port=4000, user="root", database=a.db, autocommit=True)
    cur = c.cursor()
    cur.execute("SELECT COUNT(*) FROM information_schema.tiflash_replica WHERE TABLE_SCHEMA=%s AND AVAILABLE=0", (a.db,))
    assert cur.fetchone()[0] == 0, "TiFlash replicas not available"
    c.close()

    log_path = os.path.join(a.out, f"{a.tag}.stdout.log")
    open(log_path, "w").close()
    tmp = os.path.join(a.out, f".{a.tag}.parts")
    os.makedirs(tmp, exist_ok=True)
    ctx = mp.get_context("fork")
    hd.T_RUN0 = time.time()          # inherited by the forked children (t_start offsets)
    t_start = hd.T_RUN0
    procs = []
    for kind, n in (("tp", a.tp_clients), ("ap", a.ap_clients)):
        for i in range(n):
            rp = os.path.join(tmp, f"{kind}{i}.pkl")
            procs.append((kind, rp, ctx.Process(target=_child, args=(kind, i, a, wl, sqls, log_path, rp))))
    for _, _, pr in procs:            # fork before any thread exists in the parent
        pr.start()
    probe, stop, peak = [], threading.Event(), {}
    pth = threading.Thread(target=hd.freshness_probe, args=(a.db, stop, probe), daemon=True)
    rth = threading.Thread(target=rss_sampler, args=(stop, [pr.pid for _, _, pr in procs], peak), daemon=True)
    pth.start(); rth.start()
    for kind, _, pr in procs:
        if kind == "tp":
            pr.join()
    for kind, _, pr in procs:
        pr.join()
    wall = time.time() - t_start
    stop.set(); pth.join(timeout=70); rth.join(timeout=5)
    t_end = time.time()
    rows, tp_ends, bad = [], [], []
    for kind, rp, pr in procs:
        if pr.exitcode != 0 or not os.path.exists(rp):
            bad.append((kind, pr.exitcode))
            continue
        d = pickle.load(open(rp, "rb"))
        rows += d["rows"]
        if kind == "tp":
            tp_ends.append(d["t_end"] - t_start)
        os.remove(rp)
    os.rmdir(tmp)
    assert not bad, f"client processes failed: {bad}"
    tp_end = max(tp_ends) if tp_ends else 0.0
    time.sleep(16)   # let Prometheus scrape the last interval
    prom = hd.smc.freshness_report(t_start, t_end)
    rows.sort(key=lambda r: r["t_start"])
    s = hd.summarize(rows, wall, tp_end, probe, prom)
    s.update({"system": a.system, "db": a.db, "oltp_module": a.oltp_module, "olap_sql": a.olap_sql,
              "tp_clients": a.tp_clients, "ap_clients": a.ap_clients, "tp_ops": a.tp_ops, "ap_ops": a.ap_ops,
              "seed": a.seed, "tag": a.tag, "max_w_id": a.max_w_id, "tp_db": a.tp_db,
              "t_start_unix": t_start, "t_end_unix": t_end, "driver": "mp",
              "rss_peak_mb": {k: round(v, 1) for k, v in peak.items()}})
    with open(os.path.join(a.out, f"{a.tag}.ops.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["kind", "client", "op", "seq", "t_start", "latency_s", "exec_only_s", "rows", "ok", "err"])
        w.writeheader(); w.writerows(rows)
    json.dump(probe, open(os.path.join(a.out, f"{a.tag}.probe.json"), "w"))
    json.dump(s, open(os.path.join(a.out, f"{a.tag}.summary.json"), "w"), indent=2)
    print(json.dumps({k: v for k, v in s.items() if k not in ("per_query", "per_txn", "prometheus")}, indent=1))


if __name__ == "__main__":
    main()
