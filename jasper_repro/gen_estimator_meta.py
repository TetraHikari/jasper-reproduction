"""Step 3 task 3: regenerate the advisor's hardcoded estimator metadata for another database.

The upstream estimator hardcodes 4-warehouse statistics in
  dev/estimator/ch_columns_ranges_meta.py  (keys_ranges: [min, max] per partitionable column)
  dev/estimator/ch_partition_meta.py       (self.count = COUNT(*), keys_partition_cnt: 4 bucket counts)
This script builds a SHADOW copy of the whole `estimator` package under OUT/estimator/ (the
upstream tree is never modified), with the numbers in those two files replaced by values queried
from --db. Put OUT first on sys.path (run_advisor_seeded.py does that) and advisor.py imports it.

Bucket semantics = the (commented-out) upstream query code in ch_partition_meta.update_partition_metadata
together with advisor.update_meta's range computation:
  ints:  step = (max-min)/4, upper bounds b_i = min + i*step (i = 1..4)
  dates: step = (max-min).days / 4 days, b_i = min + i*step days
  bucket_0 = COUNT(key <= b_1), bucket_i = COUNT(b_i-1 < key <= b_i)
(The authors' own 4-wh numbers are not consistent with any single semantics, e.g. w_id [0,1,1,2]
for w_id in 1..4, and bucket sums exceed COUNT(*) for several columns; see --compare output.)

--scale-card also rescales the hardcoded row-count literals `self.rows_<op>_<table>... = N` in
ch_query_params.py and ch_query_card.py by COUNT(db.table)/COUNT(ref_db.table) (ref_db = the 4-wh `ch`).

usage: gen_estimator_meta.py --db ch50 --out ~/Jasper-repro/shadow/ch50 [--scale-card --ref-db ch]
       gen_estimator_meta.py --db ch --compare      # print ours vs authors' numbers at 4 wh
"""
import argparse, json, os, re, shutil, sys
from datetime import datetime, timedelta
from decimal import Decimal
import mysql.connector

UP = os.path.expanduser("~/Jasper/dev/estimator")
META_TABLE = {"Customer": "customer", "District": "district", "History": "history", "Item": "item",
              "Nation": "nation", "New_Order": "new_order", "Order_Line": "order_line", "Orders": "orders",
              "Region": "region", "Stock": "stock", "Supplier": "supplier", "Warehouse": "warehouse"}


def q1(cur, sql):
    cur.execute(sql)
    return cur.fetchone()


def num(v):
    if isinstance(v, datetime):
        return v
    if isinstance(v, Decimal):
        v = float(v)
    return int(round(v))


def lit(v):
    if isinstance(v, datetime):
        return f"datetime({v.year}, {v.month}, {v.day}, {v.hour}, {v.minute}, {v.second})"
    return str(v)


def bounds(mn, mx):
    if isinstance(mn, datetime):
        step = (mx - mn).days / 4
        return [mn + timedelta(days=i * step) for i in range(1, 5)]
    step = (mx - mn) / 4
    return [mn + i * step for i in range(1, 5)]


def sqlv(v):
    return f"'{v.strftime('%Y-%m-%d %H:%M:%S')}'" if isinstance(v, datetime) else repr(float(v))


def parse_ranges_file(txt):
    """-> {table: {key: (line_index, [min,max] literal)}}"""
    out, cur_t, in_kr = {}, None, False
    lines = txt.split("\n")
    for i, ln in enumerate(lines):
        m = re.match(r'\s*self\.name = "(\w+)"', ln)
        if m:
            cur_t = m.group(1); out[cur_t] = {}
        if "self.keys_ranges" in ln:
            in_kr = True; continue
        if in_kr:
            if ln.strip().startswith("}"):
                in_kr = False; continue
            m = re.match(r'(\s*)"(\w+)":\s*\[(.*)\](,?)\s*$', ln)
            if m:
                out[cur_t][m.group(2)] = i
    return lines, out


def parse_meta_file(txt):
    """-> lines, {table: {"count": idx, "keys": {key: idx}}}"""
    out, cur_t, in_k = {}, None, False
    lines = txt.split("\n")
    for i, ln in enumerate(lines):
        m = re.match(r"class (\w+)_Meta\b", ln)
        if m:
            cur_t = META_TABLE[m.group(1)]; out[cur_t] = {"count": None, "keys": {}}
        if cur_t and re.match(r"^    self\.count = \d+", ln) and out[cur_t]["count"] is None:
            out[cur_t]["count"] = i
        if re.match(r"^    self\.keys_partition_cnt = \{", ln):
            in_k = True; continue
        if in_k:
            if ln.strip().startswith("}"):
                in_k = False; continue
            m = re.match(r'(\s*)"(\w+)":\s*\[(.*)\](,?)\s*$', ln)
            if m:
                out[cur_t]["keys"][m.group(2)] = i
    return lines, out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--out")
    ap.add_argument("--scale-card", action="store_true")
    ap.add_argument("--ref-db", default="ch")
    ap.add_argument("--compare", action="store_true")
    a = ap.parse_args()
    c = mysql.connector.connect(host="127.0.0.1", port=4000, user="root", database=a.db, autocommit=True)
    cur = c.cursor()
    cur.execute("SET SESSION tidb_isolation_read_engines = 'tikv,tiflash,tidb'")

    rtxt = open(os.path.join(UP, "ch_columns_ranges_meta.py")).read()
    ptxt = open(os.path.join(UP, "ch_partition_meta.py")).read()
    rlines, rmap = parse_ranges_file(rtxt)
    plines, pmap = parse_meta_file(ptxt)
    stats = {"db": a.db, "tables": {}}
    for t in pmap:
        cnt = q1(cur, f"SELECT COUNT(*) FROM {t}")[0]
        st = stats["tables"][t] = {"count": cnt, "ranges": {}, "buckets": {}}
        keys = sorted(set(rmap.get(t, {})) | set(pmap[t]["keys"]))
        for k in keys:
            mn, mx = map(num, q1(cur, f"SELECT MIN({k}), MAX({k}) FROM {t}"))
            st["ranges"][k] = [mn, mx]
            b = bounds(mn, mx)
            cum = [q1(cur, f"SELECT COUNT(*) FROM {t} WHERE {k} <= {sqlv(x)}")[0] for x in b]
            st["buckets"][k] = [cum[0]] + [cum[i] - cum[i - 1] for i in range(1, 4)]
            if k in rmap.get(t, {}):
                i = rmap[t][k]
                ind = re.match(r"(\s*)", rlines[i]).group(1)
                comma = "," if rlines[i].rstrip().endswith(",") else ""
                old = rlines[i].strip()
                rlines[i] = f'{ind}"{k}": [{lit(mn)}, {lit(mx)}]{comma}  # regenerated from {a.db}; upstream: {old}'
            if k in pmap[t]["keys"]:
                i = pmap[t]["keys"][k]
                ind = re.match(r"(\s*)", plines[i]).group(1)
                comma = "," if plines[i].rstrip().endswith(",") else ""
                old = plines[i].strip()
                plines[i] = f'{ind}"{k}": {st["buckets"][k]}{comma}  # regenerated from {a.db}; upstream: {old}'
        i = pmap[t]["count"]
        old = plines[i].strip()
        plines[i] = f"    self.count = {cnt}  # regenerated from {a.db}; upstream: {old}"

    if a.compare:
        up_lines, up_map = plines, pmap
        ulines = ptxt.split("\n")
        _, umap = parse_meta_file(ptxt)
        print(f"{'table.key':26s} {'authors (4wh)':40s} ours({a.db})")
        for t in umap:
            print(f"{t + '.count':26s} {ulines[umap[t]['count']].split('=')[1].split('#')[0].strip():40s} {stats['tables'][t]['count']}")
            for k, i in umap[t]["keys"].items():
                print(f"{t + '.' + k:26s} {ulines[i].split(':', 1)[1].strip().rstrip(','):40s} {stats['tables'][t]['buckets'][k]}")
        return

    out = os.path.expanduser(a.out)
    dst = os.path.join(out, "estimator")
    if os.path.exists(dst):
        shutil.rmtree(dst)
    shutil.copytree(UP, dst, ignore=shutil.ignore_patterns("__pycache__"))
    open(os.path.join(dst, "ch_columns_ranges_meta.py"), "w").write("\n".join(rlines))
    open(os.path.join(dst, "ch_partition_meta.py"), "w").write("\n".join(plines))

    if a.scale_card:
        rconn = mysql.connector.connect(host="127.0.0.1", port=4000, user="root", database=a.ref_db)
        rc = rconn.cursor()
        fac = {}
        for t in META_TABLE.values():
            rc.execute(f"SELECT COUNT(*) FROM {t}")
            fac[t] = stats["tables"][t]["count"] / rc.fetchone()[0]
        stats["card_scale_factors_vs_" + a.ref_db] = fac
        alias = [("order_line", "order_line"), ("orderline", "order_line"), ("new_order", "new_order"),
                 ("neworder", "new_order"), ("orders", "orders"), ("customer", "customer"), ("stock", "stock"),
                 ("history", "history"), ("district", "district"), ("warehouse", "warehouse"), ("item", "item"),
                 ("supplier", "supplier"), ("nation", "nation"), ("region", "region")]
        n_sub = {}
        for fn in ("ch_query_params.py", "ch_query_card.py"):
            p = os.path.join(dst, fn)
            txt = open(p).read()

            def rep(m):
                name = m.group(2)
                for al, t in alias:
                    if al in name:
                        n_sub[fn] = n_sub.get(fn, 0) + 1
                        return f"{m.group(1)}{int(round(int(m.group(3)) * fac[t]))}"
                return m.group(0)
            txt = re.sub(r"(self\.(rows_\w+)\s*=\s*)(\d+)", rep, txt)
            open(p, "w").write(txt)
        stats["card_literals_scaled"] = n_sub
    json.dump(stats, open(os.path.join(out, "estimator_meta_stats.json"), "w"), indent=1, default=str)
    print(json.dumps({t: v["count"] for t, v in stats["tables"].items()}))
    print("shadow estimator written to", dst)


if __name__ == "__main__":
    main()
