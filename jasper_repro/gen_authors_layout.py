"""Task 5: derive the vertical-split layout that the hardcoded Jasper workload expects
(dev/workload/test_advisor.py OLTP statements + dev/workload/workloadd_rewrite_0325.sql),
write it in advisor-output JSON format, and compare it with our own MCTS search output.

part2 (= TiFlash replica part) columns below are exactly the non-PK columns that the hardcoded
OLTP/OLAP statements read/write through <t>_part2; part1 = the remaining columns + PK.
Horizontal partitioning is NOT expressed in the hardcoded SQL, so partition keys are taken from
our own search output (partition_keys -> part1, replica_partition_keys -> part2), i.e. ch_test =
authors' vertical split + our search's partitioning.  `force_split` makes the applier split even
when part2 holds every column (orders, order_line: hardcoded part1 is PK-only).

usage: gen_authors_layout.py <our_search_output.json> <out.json> [--no-partitions]
"""
import json, sys, re, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from apply_layout import TABLE_CLS  # noqa: E402

PART2 = {
    'customer': ['c_first', 'c_middle', 'c_last', 'c_city', 'c_state', 'c_phone', 'c_balance', 'c_ytd_payment', 'c_payment_cnt'],
    'district': ['d_ytd', 'd_next_o_id'],
    'history': ['h_amount'],
    'item': ['i_name', 'i_price', 'i_data'],
    'nation': ['n_name', 'n_regionkey'],
    'new_order': [],
    'order_line': ['ol_i_id', 'ol_supply_w_id', 'ol_delivery_d', 'ol_quantity', 'ol_amount', 'ol_dist_info'],
    'orders': ['o_c_id', 'o_entry_d', 'o_carrier_id', 'o_ol_cnt', 'o_all_local'],
    'region': [],            # OLAP reads region_part1 (r_regionkey, r_name) -> r_name not replicated
    'stock': ['s_quantity', 's_ytd', 's_order_cnt', 's_remote_cnt'],
    'supplier': ['s_name', 's_address', 's_nationkey', 's_phone', 's_comment'],
    'warehouse': ['w_ytd'],
}


def referenced_columns():
    """Cross-check: columns of each <t>_partN that the hardcoded SQL references (heuristic, by prefix)."""
    prefix = {'customer': 'c_', 'district': 'd_', 'history': 'h_', 'item': 'i_', 'nation': 'n_', 'new_order': 'no_',
              'order_line': 'ol_', 'orders': 'o_', 'region': 'r_', 'stock': 's_', 'supplier': 's_', 'warehouse': 'w_'}
    base = os.path.expanduser('~/Jasper/dev/workload/')
    txt = open(base + 'workloadd_rewrite_0325.sql').read() + open(base + 'test_advisor.py').read()
    used = {}
    for t in PART2:
        for part in ('part1', 'part2'):
            if f"{t}_{part}" in txt:
                used.setdefault(t, set()).add(part)
    return used


def main():
    ours = json.load(open(sys.argv[1]))
    nopart = '--no-partitions' in sys.argv
    out = []
    for t in ours:
        name = t['name']
        cols = TABLE_CLS[name]().columns  # output 'columns' is corrupted by the replicas aliasing bug
        pk = TABLE_CLS[name]().primary_keys
        rep = [c for c in cols if c in PART2[name] or c in pk]
        out.append({'name': name, 'columns': cols, 'partitionable_columns': t['partitionable_columns'],
                    'partition_keys': [] if nopart else t['partition_keys'],
                    'replicas': rep,
                    'replica_partition_keys': [] if nopart else t['replica_partition_keys'],
                    'force_split': True})
    json.dump(out, open(sys.argv[2], 'w'), indent=4)
    # comparison table
    print(f"{'table':11s} | ours: split? / part / replica-part           | authors(hardcoded): part1-only cols | part2 cols")
    used = referenced_columns()
    for o, a in zip(ours, out):
        allc = TABLE_CLS[o['name']]().columns
        full = set(o['replicas']) == set(allc)
        p1only = [c for c in a['columns'] if c not in a['replicas']]
        print(f"{o['name']:11s} | full={full} rm={[c for c in allc if c not in o['replicas']]} pk={o['partition_keys']} rpk={o['replica_partition_keys']}"
              f" | part1-only={p1only} | part2={PART2[o['name']]} | referenced parts={sorted(used.get(o['name'], []))}")


if __name__ == '__main__':
    sys.path.insert(0, os.path.expanduser('~/Jasper/dev'))
    main()
