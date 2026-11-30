"""Run each of the 22 queries once per (db, sql-file) and compare result checksums + latency +
which engines the plan uses. Used to check that the rewritten Jasper SQL on ch_test returns the same
answers as workloadd.sql on the TiDB-default DB.
usage: query_check.py out.json db1:sqlfile1 db2:sqlfile2 ...
"""
import sys, json, time, hashlib
import mysql.connector


def run(db, path):
    sqls = [q.strip() for q in open(path).read().split(';') if q.strip()]
    c = mysql.connector.connect(host="127.0.0.1", port=4000, user="root", database=db, autocommit=True)
    cur = c.cursor()
    res = []
    for i, q in enumerate(sqls, 1):
        try:
            cur.execute("EXPLAIN FORMAT='brief' " + q)
            plan = cur.fetchall()
        except Exception as e:  # TiDB 8.1 evaluates uncorrelated subqueries during EXPLAIN; may hit a TiFlash bug
            plan = [("explain-error:" + str(e)[:80], "", "", "", "")]
        engines = sorted({r[2].split('[')[1].rstrip(']') for r in plan if r[2] and '[' in r[2]})
        t = time.time()
        try:
            cur.execute(q)
            rows = cur.fetchall()
        except Exception as e:
            rows = [("ERROR", str(e)[:100])]
        dt = time.time() - t
        h = hashlib.md5(repr(sorted(map(repr, rows))).encode()).hexdigest()[:10]
        res.append({"q": i, "latency_s": round(dt, 3), "rows": len(rows), "md5": h, "engines": engines,
                    "mpp": any('ExchangeSender' in r[0] for r in plan)})
        print(db, path.split('/')[-1], f"Q{i}", round(dt, 3), len(rows), h, engines, flush=True)
    return res


if __name__ == "__main__":
    out = {}
    for spec in sys.argv[2:]:
        db, path = spec.split(":", 1)
        out[spec] = run(db, path)
    json.dump(out, open(sys.argv[1], "w"), indent=1)
    specs = list(out)
    for i in range(22):
        print(f"Q{i+1:<3}", " | ".join(f"{out[s][i]['latency_s']:7.3f}s {out[s][i]['rows']:6d}r {out[s][i]['md5']} {'/'.join(out[s][i]['engines'])}" for s in specs))
