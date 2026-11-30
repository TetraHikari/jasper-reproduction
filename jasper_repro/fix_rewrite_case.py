"""workloadd_rewrite_0325.sql was produced by a rewriter that lower-cased the whole statement,
including string literals ('EUROPE' -> 'europe', 'GERMANY' -> 'germany', 'PR%' -> 'pr%', ...).
All CH tables use COLLATE utf8mb4_bin (also in the authors' own DDL, tools/repartitioning.py),
so these predicates become case-sensitive mismatches and the Jasper queries return different
(mostly empty) results than the TiDB-default queries in workloadd.sql.
This script restores each query's string literals from workloadd.sql (same query, same literal
order, case-insensitively equal) and writes workloadd_rewrite_0325_casefixed.sql.
"""
import re, sys, os

base = os.path.expanduser('~/Jasper/dev/workload/')
orig = [q.strip() for q in open(base + 'workloadd.sql').read().split(';') if q.strip()]
rew = [q.strip() for q in open(base + 'workloadd_rewrite_0325.sql').read().split(';') if q.strip()]
assert len(orig) == len(rew) == 22
LIT = re.compile(r"'[^']*'")
out, changed = [], []
for i, (o, r) in enumerate(zip(orig, rew), 1):
    lo, lr = LIT.findall(o), LIT.findall(r)
    assert len(lo) == len(lr) and all(a.lower() == b.lower() for a, b in zip(lo, lr)), (i, lo, lr)
    it = iter(lo)
    fixed = LIT.sub(lambda m: next(it), r)
    diffs = [(b, a) for a, b in zip(lo, lr) if a != b]
    if diffs:
        changed.append((i, sorted(set(diffs))))
    out.append(fixed)
dst = sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser('~/Jasper-repro/sql/workloadd_rewrite_0325_casefixed.sql')
os.makedirs(os.path.dirname(dst), exist_ok=True)
open(dst, 'w').write(';\n'.join(out) + ';\n')
for i, d in changed:
    print(f"Q{i}: " + ", ".join(f"{a} -> {b}" for a, b in d))
print("wrote", dst)
