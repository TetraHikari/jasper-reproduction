"""Step 3b plots (PNG + PDF) under results/step3/plots/. All benchmark numbers from htap_driver_mp.py
(one process per client) unless the panel says "threaded driver".
(a) a_e1_sync_impact      E1 like Fig 1b: OLAP latency OLAP-only / sync off / sync on, 4 wh (threaded + mp) and 50 wh
(b) b_e2_completion_time  completion time per method x setting (Fig 6) + % vs TiDB with the paper's band
(c) c_e3_olap_oltp        OLAP latency (incl. fetch, exec-only marked) and OLTP throughput per setting (Fig 7)
(d) d_scale_4wh_vs_50wh   E1 slowdown and Jasper-vs-TiDB completion change, 4 wh vs 50 wh
(e) e_search_stability    seeded MCTS search: reward and per-table layout decisions across seeds
"""
import json, os
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap
from matplotlib.patches import Patch

R = os.path.expanduser("~/Jasper-repro/results")
S3 = os.path.join(R, "step3")
OUT = os.path.join(S3, "plots")
os.makedirs(OUT, exist_ok=True)
BLUE, ORANGE, AQUA, YELLOW = "#257de0", "#f47230", "#00b894", "#f2a600"
TXT, TXT2, GRID, NEUT = "#191919", "#666666", "#e6e6e6", "#b0b0b0"
SYS = [("tidb", "TiDB default", BLUE), ("jasper_np", "Jasper split (no part.)", ORANGE),
       ("jasper", "Jasper split + part.", AQUA)]
PAPER_E1 = {1: 16.5, 10: 74.4}
BAND = (-40.59, -20.72)
plt.rcParams.update({"font.size": 8.5, "axes.edgecolor": TXT2, "axes.labelcolor": TXT, "xtick.color": TXT2,
                     "ytick.color": TXT2, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "axes.grid.axis": "y", "grid.color": GRID, "grid.linewidth": 0.6,
                     "axes.axisbelow": True, "legend.frameon": False, "axes.titlesize": 9})


def agg(*p):
    f = os.path.join(*p, "aggregate.json")
    return json.load(open(f)) if os.path.exists(f) else None


def m(a, s, k="ap_latency_avg_s"):
    return a[s][k][0], a[s][k][1]


def save(fig, name, rect=None):
    fig.tight_layout(rect=rect) if rect else fig.tight_layout()
    for ext in ("png", "pdf"):
        fig.savefig(os.path.join(OUT, f"{name}.{ext}"), dpi=170)
    plt.close(fig)
    print("wrote", name)


def pct(v, b):
    return (v - b) / b * 100


# ---- E1 data: {panel: {ratio: (olap_only, off, on) each (mean, sd)}} --------------------------------
def e1_panel(base, on_key, oo_dir=None):
    d = {}
    for r in (1, 10):
        a = agg(base, f"tpap{r}to1_t8")
        if not a or on_key not in a or "sync_off" not in a:
            continue
        oo = a.get("olap_only")
        if oo is None and r == 10 and not oo_dir:   # same AP clients/queries: reuse the 1:1 dir's OLAP-only runs
            a1 = agg(base, "tpap1to1_t8")
            oo = a1.get("olap_only") if a1 else None
        if oo is None and oo_dir:
            o = agg(oo_dir)
            oo = o.get("olap_only") if o else None
        d[r] = {"olap_only": oo["ap_latency_avg_s"] if oo else None, "sync_off": a["sync_off"]["ap_latency_avg_s"],
                "sync_on": a[on_key]["ap_latency_avg_s"],
                "x_olap_only": oo["ap_exec_only_avg_s(upstream timer)"] if oo else None,
                "x_sync_off": a["sync_off"]["ap_exec_only_avg_s(upstream timer)"],
                "x_sync_on": a[on_key]["ap_exec_only_avg_s(upstream timer)"]}
    return d


E1 = {"4 wh, threaded driver (step 3)": e1_panel(os.path.join(S3, "e1_4wh"), "sync_on"),
      "4 wh, multi-process driver": e1_panel(os.path.join(S3, "e1_4wh_mp"), "sync_on"),
      "50 wh, multi-process driver": e1_panel(os.path.join(S3, "e2_50wh"), "tidb", os.path.join(S3, "e2_50wh", "olap_only_t8"))}
E1 = {k: v for k, v in E1.items() if v}

# (a) ------------------------------------------------------------------------------------------------
if E1:
    fig, axes = plt.subplots(1, len(E1), figsize=(3.5 * len(E1), 3.3), squeeze=False)
    conds = [("olap_only", "OLAP only (no OLTP)", NEUT), ("sync_off", "OLTP, sync off", BLUE), ("sync_on", "OLTP, sync on", ORANGE)]
    for ax, (title, d) in zip(axes[0], E1.items()):
        xs = sorted(d); w = 0.27
        top = 0
        for j, (c, lab, col) in enumerate(conds):
            for i, r in enumerate(xs):
                if d[r][c] is None:
                    continue
                v, sd = d[r][c]; x = i + (j - 1) * w
                ax.bar(x, v, w * 0.92, yerr=sd, color=col, label=lab if i == 0 else None, capsize=2,
                       error_kw={"elinewidth": 0.8, "ecolor": TXT2})
                ex = d[r]["x_" + c][0]
                ax.plot([x - w * 0.42, x + w * 0.42], [ex, ex], color=TXT, lw=1.2,
                        label="exec-only (before fetch)" if (i == 0 and j == 0) else None)
                top = max(top, v + sd)
        top = max([top] + [d[r]["sync_off"][0] * (1 + PAPER_E1[r] / 100) for r in xs])
        for i, r in enumerate(xs):
            off = d[r]["sync_off"][0]; on = d[r]["sync_on"][0]
            ax.scatter([i + w], [off * (1 + PAPER_E1[r] / 100)], marker="D", s=22, color=TXT, zorder=5,
                       label="paper sync-on = off x (1+%)" if i == 0 else None)
            ax.text(i, top * 1.08, f"on vs off: {pct(on, off):+.1f}%\npaper +{PAPER_E1[r]}%", ha="center", fontsize=7, color=TXT)
        ax.set_xticks(range(len(xs)), [f"TP:AP {r}:1" for r in xs])
        ax.set_ylabel("OLAP latency, avg incl. fetch (s)")
        ax.set_title(title, color=TXT)
        ax.set_ylim(0, top * 1.45)
    h, l = axes[0][0].get_legend_handles_labels()
    fig.legend(h, l, loc="lower center", ncol=5, fontsize=7)
    fig.suptitle("E1 (Fig 1b): OLAP latency with/without TiFlash sync, TiDB default, 4 TP + 4 AP clients (mean ± std, 3 reps)",
                 fontsize=9, color=TXT)
    save(fig, "a_e1_sync_impact", rect=(0, 0.07, 1, 1))

# ---- E2 settings ------------------------------------------------------------------------------------
E2 = os.path.join(S3, "e2_50wh")
settings = []
for T in (4, 8, 16):
    for r, lab in ((10, "10:1"), (1, "1:1")):
        a = agg(E2, f"tpap{r}to1_t{T}")
        if a:
            settings.append((lab, T, a))
a = agg(E2, "tpap1to10_t8")
if a:
    settings.append(("1:10", 8, a))

if settings:
    fig, (ax, bx) = plt.subplots(2, 1, figsize=(max(6.5, 1.8 + 1.25 * len(settings)), 5.2), gridspec_kw={"height_ratios": [3, 2]}, sharex=True)
    w = 0.26
    for j, (s, lab, col) in enumerate(SYS):
        for i, (rl, T, a) in enumerate(settings):
            if s not in a:
                continue
            v, sd = m(a, s, "completion_time_s")
            ax.bar(i + (j - 1) * w, v, w * 0.92, yerr=sd, color=col, label=lab if i == 0 else None, capsize=2,
                   error_kw={"elinewidth": 0.8, "ecolor": TXT2})
            if s != "tidb":
                b = m(a, "tidb", "completion_time_s")[0]
                p = pct(v, b)
                bx.bar(i + (j - 1) * w, p, w * 0.92, color=col)
                bx.text(i + (j - 1) * w, p + (1 if p >= 0 else -1), f"{p:+.0f}", ha="center",
                        va="bottom" if p >= 0 else "top", fontsize=6.5, color=TXT)
    ax.set_ylabel("Completion time (s)")
    ax.set_title("E2 (Fig 6): completion time, CH-benCHmark 50 wh, mean ± std of 3 reps", color=TXT)
    ax.legend(fontsize=7, ncol=3, loc="upper left")
    ax.set_ylim(0, ax.get_ylim()[1] * 1.15)
    bx.axhspan(*BAND, color=NEUT, alpha=0.35, label="paper: Jasper -20.7% .. -40.6%")
    bx.axhline(0, color=TXT2, lw=0.8)
    bx.set_ylabel("vs TiDB default (%)")
    bx.legend(fontsize=7, loc="lower left")
    lo = min(-45, bx.get_ylim()[0]); hi = max(15, bx.get_ylim()[1] + 5)
    bx.set_ylim(lo, hi)
    bx.set_xticks(range(len(settings)), [f"TP:AP {rl}\n{T} threads" for rl, T, _ in settings])
    save(fig, "b_e2_completion_time")

    # (c) OLAP latency + OLTP throughput
    fig, (ax, bx) = plt.subplots(1, 2, figsize=(max(7.0, 3.2 + 2.0 * len(settings)), 3.3))
    for j, (s, lab, col) in enumerate(SYS):
        for i, (rl, T, a) in enumerate(settings):
            if s not in a:
                continue
            x = i + (j - 1) * w
            v, sd = m(a, s, "ap_latency_avg_s")
            ax.bar(x, v, w * 0.92, yerr=sd, color=col, label=lab if i == 0 else None, capsize=2, error_kw={"elinewidth": 0.8, "ecolor": TXT2})
            ex = m(a, s, "ap_exec_only_avg_s(upstream timer)")[0]
            ax.plot([x - w * 0.42, x + w * 0.42], [ex, ex], color=TXT, lw=1.1, label="exec-only" if (i == 0 and j == 0) else None)
            if s != "tidb":
                p = pct(v, m(a, "tidb", "ap_latency_avg_s")[0])
                ax.text(x, v + sd, f"{p:+.0f}%", ha="center", va="bottom", fontsize=6, color=TXT)
            t, tsd = m(a, s, "tp_throughput_tps")
            bx.bar(x, t, w * 0.92, yerr=tsd, color=col, capsize=2, error_kw={"elinewidth": 0.8, "ecolor": TXT2})
            if s != "tidb":
                p = pct(t, m(a, "tidb", "tp_throughput_tps")[0])
                bx.text(x, t + tsd, f"{p:+.0f}%", ha="center", va="bottom", fontsize=6, color=TXT)
    for z in (ax, bx):
        z.set_xticks(range(len(settings)), [f"{rl}\n{T} thr" for rl, T, _ in settings])
    ax.set_ylabel("OLAP latency, avg incl. fetch (s)")
    ax.set_title("OLAP latency (paper: Jasper -39.7% vs TiDB)", color=TXT)
    bx.set_ylabel("OLTP throughput (txn/s, during TP phase)")
    bx.set_title("OLTP throughput (paper: comparable)", color=TXT)
    ax.legend(fontsize=6.5, loc="upper left")
    ax.set_ylim(0, ax.get_ylim()[1] * 1.15); bx.set_ylim(0, bx.get_ylim()[1] * 1.12)
    fig.suptitle("E3 (Fig 7): 50 wh, mean ± std of 3 reps, % vs TiDB default", fontsize=9, color=TXT)
    save(fig, "c_e3_olap_oltp")

# (d) 4 wh vs 50 wh ----------------------------------------------------------------------------------
fig, (ax, bx) = plt.subplots(1, 2, figsize=(8.6, 3.3))
rows = []
for k, col in (("4 wh, multi-process driver", BLUE), ("50 wh, multi-process driver", ORANGE)):
    for r in (1, 10):
        if k in E1 and r in E1[k]:
            rows.append((k.split(",")[0], r, pct(E1[k][r]["sync_on"][0], E1[k][r]["sync_off"][0]), col))
seen = set()
for i, r in enumerate((1, 10)):
    for j, sc in enumerate(("4 wh", "50 wh")):
        v = [x for x in rows if x[0] == sc and x[1] == r]
        if v:
            x = i + (j - 0.5) * 0.36
            ax.bar(x, v[0][2], 0.34, color=v[0][3], label=sc if sc not in seen else None)
            seen.add(sc)
            ax.text(x, v[0][2], f"{v[0][2]:+.1f}%", ha="center", va="bottom" if v[0][2] >= 0 else "top", fontsize=7, color=TXT)
    ax.plot([i - 0.4, i + 0.4], [PAPER_E1[r]] * 2, color=TXT, lw=1.2, ls="--", label="paper (200 wh)" if i == 0 else None)
ax.axhline(0, color=TXT2, lw=0.8)
ax.set_xticks([0, 1], ["TP:AP 1:1", "TP:AP 10:1"])
ax.set_ylabel("OLAP latency, sync on vs off (%)")
ax.set_title("E1 sync slowdown by scale (8 clients)", color=TXT)
ax.legend(fontsize=7, loc="upper left")
cmp_ = []
s2 = agg(S3, "step2_balanced_mp", "tpap1to1_t8")
if s2:
    for s in ("jasper_np", "jasper"):
        if s in s2:
            cmp_.append(("4 wh", "1:1 (n=200)", s, pct(m(s2, s, "completion_time_s")[0], m(s2, "tidb", "completion_time_s")[0])))
for rl, T, a in settings:
    if T == 8 and rl in ("1:1", "10:1"):
        for s in ("jasper_np", "jasper"):
            if s in a:
                cmp_.append(("50 wh", rl, s, pct(m(a, s, "completion_time_s")[0], m(a, "tidb", "completion_time_s")[0])))
groups = []
for sc, rl, s, v in cmp_:
    if (sc, rl) not in groups:
        groups.append((sc, rl))
for sc, rl, s, v in cmp_:
    i = groups.index((sc, rl)); j = 0 if s == "jasper_np" else 1
    col = ORANGE if s == "jasper_np" else AQUA
    x = i + (j - 0.5) * 0.36
    bx.bar(x, v, 0.34, color=col, label={a: b for a, b, _ in SYS}[s] if i == 0 else None)
    bx.text(x, v, f"{v:+.1f}%", ha="center", va="bottom" if v >= 0 else "top", fontsize=7, color=TXT)
bx.axhspan(*BAND, color=NEUT, alpha=0.35, label="paper Fig 6 range")
bx.axhline(0, color=TXT2, lw=0.8)
bx.set_xticks(range(len(groups)), [f"{sc}\nTP:AP {rl}" for sc, rl in groups])
bx.set_ylabel("Completion time vs TiDB default (%)")
bx.set_title("Jasper vs TiDB by scale (8 clients)", color=TXT)
bx.set_ylim(min(-45, bx.get_ylim()[0]), max(10, bx.get_ylim()[1] + 4))
bx.legend(fontsize=7, loc="lower right")
save(fig, "d_scale_4wh_vs_50wh")

# (e) search stability -------------------------------------------------------------------------------
cj = os.path.join(S3, "search", "comparison.json")
if os.path.exists(cj):
    C = json.load(open(cj))
    runs = [k for k in C if not k.startswith("upstream")]
    tables = sorted({t for k in runs for t in C[k]["tables"]})
    M = np.zeros((len(tables), len(runs)), int)
    for j, k in enumerate(runs):
        for i, t in enumerate(tables):
            d = C[k]["tables"].get(t, {})
            M[i, j] = (1 if d.get("split") else 0) + (2 if (d.get("pk") or d.get("rpk")) else 0)
    fig, (ax, bx) = plt.subplots(1, 2, figsize=(8.6, 3.6), gridspec_kw={"width_ratios": [1, 1.5]})
    labs = [("M" if k.startswith("meta_") else "C") + k.split("seed")[1].replace("_repeat", "\nrep.") for k in runs]
    cols = [BLUE if k.startswith("meta_") else ORANGE for k in runs]
    ax.bar(range(len(runs)), [C[k]["reward"] for k in runs], 0.6, color=cols)
    for j, k in enumerate(runs):
        ax.text(j, C[k]["reward"], f"{C[k]['layout_md5'][:4]}", ha="center", va="top", fontsize=6, color=TXT)
    ax.axhline(0, color=TXT2, lw=0.8)
    ax.set_xticks(range(len(runs)), labs, fontsize=7)
    ax.set_ylabel("best reward (higher = better)")
    ax.set_title("MCTS reward per seed, ch50 metadata\n(label = layout hash)", color=TXT)
    ax.set_xlabel("seed (M = meta: real ranges/counts; C = metacard: + rescaled cardinalities)", fontsize=7)
    cmap = ListedColormap(["#f3f3f3", "#9dc8f7", "#f9b98f", "#1b64be"])
    bx.imshow(M, cmap=cmap, vmin=-0.5, vmax=3.5, aspect="auto")
    bx.set_xticks(range(len(runs)), labs, fontsize=7)
    bx.set_xlabel("seed", fontsize=7)
    bx.set_yticks(range(len(tables)), tables, fontsize=7)
    bx.grid(False)
    bx.set_xticks(np.arange(-0.5, len(runs)), minor=True); bx.set_yticks(np.arange(-0.5, len(tables)), minor=True)
    bx.grid(which="minor", color="white", linewidth=1.5); bx.tick_params(which="minor", length=0)
    bx.legend(handles=[Patch(color=c, label=l) for c, l in zip(cmap.colors, ["unchanged", "vertical split", "partitioned", "split + partitioned"])],
              fontsize=6.5, loc="upper left", bbox_to_anchor=(1.0, 1.0))
    bx.set_title("Per-table decision across seeds", color=TXT)
    save(fig, "e_search_stability")
print(sorted(os.listdir(OUT)))
