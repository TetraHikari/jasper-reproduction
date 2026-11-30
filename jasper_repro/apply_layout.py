"""Task 4: apply an advisor layout (Output/best_advisor_*.txt JSON) to a new TiDB database.

Re-implements dev/tools/reorganize/table_data_modify.py + tools/repartitioning.py without the
authors' hardcoded paths/IPs/Dumpling dumps: data is copied from a source DB with INSERT...SELECT.

Semantics mirrored from table_data_modify.modify_table_data():
  * replicas != columns  (or "force_split": true, see CHANGES.md)  -> vertical split
      <t>_part1 = columns NOT in (replicas minus PKs)           (row store only)
      <t>_part2 = (replicas minus PKs) + PK columns             (row store + TiFlash replica)
      part1 gets PARTITION BY RANGE COLUMNS(partition_keys)
      part2 gets PARTITION BY RANGE COLUMNS(replica_partition_keys)
      `ALTER TABLE <t>_part2 SET TIFLASH REPLICA 1`
    (replicas == [] therefore gives part2 = PK only with a TiFlash replica, exactly as upstream.)
  * replicas == columns -> single table <t> partitioned by partition_keys.
      Upstream sets no TiFlash replica in this branch; we DO set one (the advisor models this case
      as "full column-store replica", and the TiDB baseline has one). replica_partition_keys is
      ignored here (upstream ignores it too; TiDB's TiFlash replica always follows the row
      table's partitioning).
  * PK columns: estimator/ch_columns_ranges_meta.py <Table>_columns().primary_keys (as upstream).
  * Partition bounds (as generate_partition_sql): per key min/max from the source DB,
    step=round((max-min)/4) (seconds for datetimes), bounds min+1..3*step, then MAXVALUE.
Deviations (documented in CHANGES.md):
  * DDL comes from SHOW CREATE TABLE of the source DB (go-tpc schema, with PK + secondary
    indexes) instead of repartitioning.get_create_table_sql() (no keys). Column membership uses
    exact column names, not upstream's substring test on DDL lines. A PK/index is kept in a part
    iff all its columns are in that part.
  * TiDB requires every UNIQUE/PRIMARY key of a partitioned table to contain all partition
    columns; when it does not, that key is demoted to a plain (non-unique) secondary index.
"""
import argparse, json, re, sys, time, os
from datetime import datetime, timedelta
import mysql.connector

sys.path.insert(0, os.path.expanduser("~/Jasper/dev"))
from estimator import ch_columns_ranges_meta as M  # noqa: E402

TABLE_CLS = {
    'customer': M.Customer_columns, 'warehouse': M.Warehouse_columns, 'supplier': M.Supplier_columns,
    'stock': M.Stock_columns, 'region': M.Region_columns, 'orders': M.Orders_columns,
    'order_line': M.Order_line_columns, 'new_order': M.New_order_columns, 'nation': M.Nation_columns,
    'item': M.Item_columns, 'history': M.History_columns, 'district': M.District_columns,
}
# chunking column for INSERT...SELECT (keeps each txn well under TiDB's txn size limit)
CHUNK = {'customer': 'c_w_id', 'district': 'd_w_id', 'history': 'h_w_id', 'new_order': 'no_w_id',
         'order_line': 'ol_w_id', 'orders': 'o_w_id', 'stock': 's_w_id', 'warehouse': 'w_id'}


def conn(db=None):
    return mysql.connector.connect(host="127.0.0.1", port=4000, user="root", database=db, autocommit=True)


def parse_ddl(ddl):
    """-> (ordered list of (colname_lower, line)), list of keys {kind,name,cols,line}, table_opts"""
    body = ddl.split('(', 1)[1].rsplit(')', 1)[0]
    opts = ddl.rsplit(')', 1)[1]
    cols, keys = [], []
    for raw in body.splitlines():
        line = raw.strip().rstrip(',')
        if not line:
            continue
        m = re.match(r"`([^`]+)`\s", line)
        if m:
            cols.append((m.group(1).lower(), line))
            continue
        km = re.match(r"(PRIMARY KEY|UNIQUE KEY|KEY)\s*(`[^`]+`)?\s*\(([^)]*)\)", line)
        if km:
            kcols = [c.strip().strip('`').lower() for c in km.group(3).split(',')]
            keys.append({'kind': km.group(1), 'name': (km.group(2) or '').strip('`'), 'cols': kcols, 'line': line})
        else:
            raise ValueError("unparsed DDL line: " + line)
    opts = re.sub(r"/\*T!\[[^\]]*\][^*]*\*/", "", opts).strip()
    return cols, keys, opts


def partition_clause(cur, src_table, keys, pname):
    if not keys:
        return ""
    bounds = []
    for k in keys:
        cur.execute(f"SELECT MIN({k}), MAX({k}) FROM {src_table}")
        lo, hi = cur.fetchone()
        if lo is None:
            raise ValueError(f"{src_table}.{k} has no data")
        if isinstance(lo, int) and isinstance(hi, int):
            step = round((hi - lo) / 4)
            if step == 0:   # step 3 (A8): degenerate key range (e.g. d_next_o_id all 3001 in fresh 50-wh data)
                print(f"NOTE {src_table}.{k}: MIN=MAX range ({lo}..{hi}), 4 range partitions impossible -> table left unpartitioned", flush=True)
                return ""
            bounds.append([str(int(lo + i * step)) for i in range(1, 5)])
        elif isinstance(lo, datetime):
            step = round((hi - lo).total_seconds() / 4)
            bounds.append([f"'{(lo + timedelta(seconds=i * step)).strftime('%Y-%m-%d %H:%M:%S')}'" for i in range(1, 5)])
        else:
            raise ValueError(f"Unsupported type for partition key {k}: {type(lo)}")
    parts = []
    for p in range(3):
        parts.append(f"PARTITION `{pname}_p{p}` VALUES LESS THAN ({', '.join(b[p] for b in bounds)})")
    parts.append(f"PARTITION `{pname}_p3` VALUES LESS THAN ({', '.join(['MAXVALUE'] * len(keys))})")
    return f"\nPARTITION BY RANGE COLUMNS({', '.join(keys)})\n(" + ",\n ".join(parts) + ")"


def build_ddl(name, col_lines, keys, opts, part_keys, notes):
    colset = {c for c, _ in col_lines}
    lines = [l for _, l in col_lines]
    for k in keys:
        if not set(k['cols']) <= colset:
            continue
        line = k['line']
        if k['kind'] in ('PRIMARY KEY', 'UNIQUE KEY') and part_keys and not set(part_keys) <= set(k['cols']):
            kname = k['name'] or 'pk_' + name
            line = f"KEY `{kname}` (" + ", ".join(f"`{c}`" for c in k['cols']) + ")"
            notes.append(f"{name}: {k['kind']} {k['cols']} demoted to non-unique KEY (partition cols {part_keys} not contained)")
        lines.append(line)  # keeps /*T![clustered_index] CLUSTERED */ so PKs stay clustered as in `ch`
    return f"CREATE TABLE `{name}` (\n  " + ",\n  ".join(lines) + f"\n) {opts}"


def copy_rows(cur, src_db, dst_db, t, dst, cols):
    collist = ", ".join(f"`{c}`" for c in cols)
    if t in CHUNK:
        cur.execute(f"SELECT DISTINCT {CHUNK[t]} FROM {src_db}.{t}")
        stmts = [f"INSERT INTO {dst_db}.{dst} ({collist}) SELECT {collist} FROM {src_db}.{t} WHERE {CHUNK[t]}={v}"
                 for (v,) in sorted(cur.fetchall())]
    elif t == 'item':
        stmts = [f"INSERT INTO {dst_db}.{dst} ({collist}) SELECT {collist} FROM {src_db}.{t} WHERE i_id > {lo} AND i_id <= {lo + 25000}"
                 for lo in range(0, 100001, 25000)]
    else:
        stmts = [f"INSERT INTO {dst_db}.{dst} ({collist}) SELECT {collist} FROM {src_db}.{t}"]
    nthr = int(os.environ.get("APPLY_THREADS", "1"))   # step 3: parallel chunk copy (same statements)
    if nthr <= 1 or len(stmts) == 1:
        for q in stmts:
            cur.execute(q)
        return
    from concurrent.futures import ThreadPoolExecutor
    import threading
    local = threading.local()

    def ex(q):
        if not hasattr(local, "c"):
            local.c = conn()
            local.cur = local.c.cursor()
        local.cur.execute(q)
    with ThreadPoolExecutor(nthr) as pool:
        list(pool.map(ex, stmts))


def apply(cfg, src_db, dst_db, wait=True, log=lambda *x: print(*x, flush=True), no_tiflash=False):
    c = conn(src_db)
    cur = c.cursor()
    cur.execute(f"DROP DATABASE IF EXISTS {dst_db}")
    cur.execute(f"CREATE DATABASE {dst_db}")
    notes, created, tiflash_tables = [], [], []
    for tcfg in cfg:
        t = tcfg['name']
        # NOTE upstream bug: advisor.py sets dict_tmp['replicas'] = table_column.columns (same list
        # object), so every 'remove replica' action also shrinks 'columns' in the output JSON and
        # table_data_modify.py's `replica_columns != columns` test is then always False. The true
        # column list is the metadata class's .columns; we compare replicas against that.
        columns = TABLE_CLS[t]().columns
        replicas = tcfg['replicas']
        pk = [p.lower() for p in TABLE_CLS[t]().primary_keys]
        cur.execute(f"SHOW CREATE TABLE {src_db}.{t}")
        col_lines, keys, opts = parse_ddl(cur.fetchone()[1])
        src_cols = [cname for cname, _ in col_lines]
        assert set(src_cols) == set(x.lower() for x in columns), (t, src_cols, columns)
        split = (set(replicas) != set(columns)) or tcfg.get('force_split', False)
        if split:
            rep_np = [x.lower() for x in replicas if x.lower() not in pk]
            p1 = [(cn, l) for cn, l in col_lines if cn not in rep_np]
            p2 = [(cn, l) for cn, l in col_lines if cn in rep_np or cn in pk]
            specs = [(f"{t}_part1", p1, tcfg['partition_keys'], False),
                     (f"{t}_part2", p2, tcfg['replica_partition_keys'], True)]
        else:
            if tcfg['replica_partition_keys']:
                notes.append(f"{t}: full replica -> replica_partition_keys {tcfg['replica_partition_keys']} ignored (as upstream)")
            specs = [(t, col_lines, tcfg['partition_keys'], True)]
        for name, cl, pkeys, tiflash in specs:
            pkeys = [k.lower() for k in pkeys]
            present = {cn for cn, _ in cl}
            if any(k not in present for k in pkeys):
                notes.append(f"{name}: partition keys {[k for k in pkeys if k not in present]} not in this part -> dropped (upstream DDL would fail)")
                pkeys = [k for k in pkeys if k in present]
            ddl = build_ddl(name, cl, keys, opts, pkeys, notes) + partition_clause(cur, f"{src_db}.{t}", pkeys, name)
            cur.execute(f"USE {dst_db}")
            cur.execute(ddl)
            t0 = time.time()
            copy_rows(cur, src_db, dst_db, t, name, [cn for cn, _ in cl])
            if no_tiflash:   # step 3: row-only copy (E1 sync-off OLTP target)
                tiflash = False
            if tiflash:
                cur.execute(f"ALTER TABLE {dst_db}.{name} SET TIFLASH REPLICA 1")
                tiflash_tables.append(name)
            created.append({'table': name, 'columns': [cn for cn, _ in cl], 'partition_keys': pkeys,
                            'tiflash': tiflash, 'ddl': ddl})
            log(f"created {dst_db}.{name} cols={len(cl)} part={pkeys} tiflash={tiflash} load={time.time() - t0:.1f}s")
    if wait:
        t0 = time.time()
        while True:
            cur.execute(f"SELECT TABLE_NAME, AVAILABLE, PROGRESS FROM information_schema.tiflash_replica WHERE TABLE_SCHEMA='{dst_db}'")
            rows = cur.fetchall()
            pending = [r for r in rows if not r[1]]
            if len(rows) >= len(tiflash_tables) and not pending:
                break
            if time.time() - t0 > 1800:
                raise TimeoutError(f"TiFlash replicas not available: {pending}")
            time.sleep(5)
        log(f"TiFlash replicas available after {time.time() - t0:.0f}s")
    for x in created:
        cur.execute(f"ANALYZE TABLE {dst_db}.{x['table']}")
    log("ANALYZE done")
    for n in notes:
        log("NOTE " + n)
    return created, notes


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--src", default="ch")
    ap.add_argument("--dst", default="ch_test")
    ap.add_argument("--no-wait", action="store_true")
    ap.add_argument("--no-tiflash", action="store_true", help="step 3: create no TiFlash replicas (row-store-only copy)")
    ap.add_argument("--manifest", default=None, help="write created-table manifest JSON here")
    a = ap.parse_args()
    cfg = json.load(open(a.config))
    created, notes = apply(cfg, a.src, a.dst, wait=not a.no_wait, no_tiflash=a.no_tiflash)
    if a.manifest:
        json.dump({'config': a.config, 'src': a.src, 'dst': a.dst, 'tables': created, 'notes': notes},
                  open(a.manifest, 'w'), indent=2, default=str)
