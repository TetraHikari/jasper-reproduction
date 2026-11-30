"""TiDB default layout (paper §6.1.1): no vertical split, no extra partitioning, full TiFlash replica."""
import json, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from apply_layout import TABLE_CLS
out = [{'name': t, 'columns': c().columns, 'partitionable_columns': c().partitionable_columns,
        'partition_keys': [], 'replicas': list(c().columns), 'replica_partition_keys': []}
       for t, c in sorted(TABLE_CLS.items())]
json.dump(out, open(sys.argv[1], 'w'), indent=4)
