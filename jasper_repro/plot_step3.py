"""Step 3 task 6: plots (PNG + PDF) under results/step3/plots/.
(a) E1 OLAP latency, sync off vs on, per TP:AP ratio (like Fig 1b), 50 wh (+4 wh), paper % as reference
(b) completion time per method x setting (like Fig 6)
(c) OLAP latency vs OLTP throughput (like Fig 7)
(d) 4 wh vs 50 wh: E1 slowdown and Jasper completion-time change vs TiDB, with paper references
Palette: validated default categorical slots (blue, orange, aqua); text in neutral inks.
"""
import json, os, glob, sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

R = os.path.expanduser("~/Jasper-repro/results")
OUT = os.path.join(R, "step3", "plots")
os.makedirs(OUT, exist_ok=True)
C = {"blue": "#257de0", "orange": "#f47230", "aqua": "#00b894"}
TXT, TXT2, GRID = "#191919", "#666666", "#e6e6e6"
SYS = [("tidb", "TiDB default", C["blue"]), ("jasper_np", "Jasper split (no part.)", C["orange"]),
       ("jasper", "Jasper split + part.", C["aqua"])]
PAPER_E1 = {1: 16.5, 10: 74.4}
plt.rcParams.update({"font.size": 9, "axes.edgecolor": TXT2, "axes.labelcolor": TXT, "xtick.color": TXT2,
                     "ytick.color": TXT2, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "axes.grid.axis": "y", "grid.color": GRID, "grid.linewidth": 0.6,
                     "axes.axisbelow": True, "legend.frameon": False})


def agg(path):
    f = os.path.join(path, "aggregate.json")
    return json.load(open(f)) if os.path.exists(f) else None


def save(fig, name):
    fig.tight_layout()
    for ext in ("png", "pdf"):
        fig.savefig(os.path.join(OUT, f"{name}.{ext}"), dpi=160)
    plt.close(fig)


def e1_data(base):
    d = {}
    for r in (1, 10):
        a = agg(os.path.join(base, f"tpap{r}to1_t8"))
        if a and "sync_on" in a and "sync_off" in a:
            d[r] = a
    return d


# (a) E1 -------------------------------------------------------------------
e1 = {"50 wh": e1_data(os.path.join(R, "step3", "e1_50wh")), "4 wh": e1_data(os.path.join(R, "step3", "e1_4wh"))}
panels = [k for k in e1 if e1[k]]
if panels:
    fig, axes = plt.subplots(1, len(panels), figsize=(4.2 * len(panels), 3.3), squeeze=False)
    for ax, scale in zip(axes[0], panels):
        d = e1[scale]
        xs = sorted(d)
        w = 0.36
        for j, (cond, lab, col) in enumerate([("sync_off", "Sync off", C["blue"]), ("sync_on", "Sync on", C["orange"])]):
            m = [d[r][cond]["ap_latency_avg_s"][0] for r in xs]
            sd = [d[r][cond]["ap_latency_avg_s"][1] for r in xs]
            pos = [i + (j - 0.5) * w for i in range(len(xs))]
            ax.bar(pos, m, w * 0.94, yerr=sd, color=col, label=lab, capsize=3, error_kw={"elinewidth": 1, "ecolor": TXT2})
            for p, v in zip(pos, m):
                ax.text(p, v * 0.5, f"{v:.2f}", ha="center", va="center", fontsize=7.5, color="white", fontweight="bold")
        for i, r in enumerate(xs):
            off = d[r]["sync_off"]["ap_latency_avg_s"][0]
            on = d[r]["sync_on"]["ap_latency_avg_s"][0]
            ours = (on - off) / off * 100
            ax.scatter([i + 0.5 * w], [off * (1 + PAPER_E1[r] / 100)], marker="D", s=28, color=TXT, zorder=5,
                       label="Paper's sync-on (off x (1+%))" if i == 0 else None)
            ax.text(i, max(on, off * (1 + PAPER_E1[r] / 100)) * 1.12, f"ours {ours:+.1f}%\npaper +{PAPER_E1[r]}%",
                    ha="center", fontsize=7.5, color=TXT)
        oo = [d[r]["olap_only"]["ap_latency_avg_s"][0] for r in xs if "olap_only" in d[r]]
        if oo:   # same AP clients/queries, 0 TP clients
            ax.axhline(oo[0], color=TXT2, lw=1, ls=":", label=f"OLAP only, no OLTP ({oo[0]:.2f} s)")
        ax.set_xticks(range(len(xs)), [f"TP:AP {r}:1" for r in xs])
        ax.set_ylabel("OLAP latency, avg (s)")
        ax.set_title(f"E1 sync impact, TiDB default, {scale}, 4TP+4AP", fontsize=9, color=TXT)
        ax.set_ylim(0, ax.get_ylim()[1] * 1.25)
        ax.legend(fontsize=7, loc="upper left")
    save(fig, "a_e1_sync_impact")

# (b)/(c) E2/E3 ----------------------------------------------------------
E2 = os.path.join(R, "step3", "e2_50wh")
settings = []
for r in (10, 1):
    for T in (4, 8, 16):
        a = agg(os.path.join(E2, f"tpap{r}to1_t{T}"))
        if a:
            settings.append((r, T, a))
if settings:
    fig, ax = plt.subplots(figsize=(1.6 + 1.5 * len(settings), 3.4))
    w = 0.26
    for j, (s, lab, col) in enumerate(SYS):
        pos, m, sd = [], [], []
        for i, (r, T, a) in enumerate(settings):
            if s in a:
                pos.append(i + (j - 1) * w); m.append(a[s]["completion_time_s"][0]); sd.append(a[s]["completion_time_s"][1])
        ax.bar(pos, m, w * 0.92, yerr=sd, color=col, label=lab, capsize=2.5, error_kw={"elinewidth": 1, "ecolor": TXT2})
        for i, (r, T, a) in enumerate(settings):
            if s in a and s != "tidb" and "tidb" in a:
                b = a["tidb"]["completion_time_s"][0]
                v = a[s]["completion_time_s"][0]
                ax.text(i + (j - 1) * w, v, f"{(v - b) / b * 100:+.0f}%", ha="center", va="bottom", fontsize=7, color=TXT)
    ax.set_xticks(range(len(settings)), [f"{'OLTP-heavy' if r == 10 else 'Balanced'}\nTP:AP {r}:1, {T} thr" for r, T, _ in settings])
    ax.set_ylabel("Completion time (s)")
    ax.set_title("E2 completion time, CH-benCHmark 50 wh (mean ± std, 3 reps; % vs TiDB). "
                 "Paper: Jasper -20.7% to -40.6%", fontsize=8.5, color=TXT)
    ax.legend(fontsize=7, ncol=3, loc="upper left")
    ax.set_ylim(0, ax.get_ylim()[1] * 1.2)
    save(fig, "b_e2_completion_time")

    fig, axes = plt.subplots(1, len(settings), figsize=(2.9 * len(settings), 3.0), squeeze=False)
    for ax, (r, T, a) in zip(axes[0], settings):
        for s, lab, col in SYS:
            if s not in a:
                continue
            x, xe = a[s]["ap_latency_avg_s"][0] * 1000, a[s]["ap_latency_avg_s"][1] * 1000
            y, ye = a[s]["tp_throughput_tps"][0] * 60, a[s]["tp_throughput_tps"][1] * 60
            ax.errorbar([x], [y], xerr=[xe], yerr=[ye], fmt="o", ms=7, color=col, ecolor=col, elinewidth=1,
                        capsize=2, label=lab, markeredgecolor="white", markeredgewidth=1.5)
        ax.set_xlabel("OLAP latency, avg incl. fetch (ms)")
        ax.set_ylabel("OLTP throughput (txn/min)")
        ax.set_title(f"TP:AP {r}:1, {T} threads", fontsize=9, color=TXT)
        ax.grid(True, axis="both")
    axes[0][0].legend(fontsize=7, loc="best")
    fig.suptitle("E3 OLAP latency vs OLTP throughput, 50 wh (paper Fig 7: Jasper -39.7% OLAP latency, comparable TPS)",
                 fontsize=8.5, color=TXT)
    save(fig, "c_e3_latency_vs_throughput")

# (d) 4 wh vs 50 wh --------------------------------------------------------
rows = []
for scale in ("4 wh", "50 wh"):
    for r in (1, 10):
        d = e1[scale].get(r)
        if d:
            off, on = d["sync_off"]["ap_latency_avg_s"][0], d["sync_on"]["ap_latency_avg_s"][0]
            rows.append(("E1 sync slowdown", f"{r}:1", scale, (on - off) / off * 100, PAPER_E1[r]))
s2 = agg(os.path.join(R, "step2", "balanced_4tp_4ap_n200"))
cmp_ = []
if s2 and "tidb" in s2:
    for s in ("jasper_nopart", "jasper"):
        if s in s2:
            b = s2["tidb"]["completion_time_s"][0]
            cmp_.append(("4 wh (step 2)", "Jasper split" + (" + part." if s == "jasper" else " (no part.)"),
                         (s2[s]["completion_time_s"][0] - b) / b * 100))
a50 = agg(os.path.join(E2, "tpap1to1_t8"))
if a50 and "tidb" in a50:
    for s in ("jasper_np", "jasper"):
        if s in a50:
            b = a50["tidb"]["completion_time_s"][0]
            cmp_.append(("50 wh", "Jasper split" + (" + part." if s == "jasper" else " (no part.)"),
                         (a50[s]["completion_time_s"][0] - b) / b * 100))
if rows or cmp_:
    fig, axes = plt.subplots(1, 2, figsize=(8.6, 3.3))
    ax = axes[0]
    labs = sorted({(x[1]) for x in rows}, key=lambda v: int(v.split(":")[0]))
    for j, (scale, col) in enumerate([("4 wh", C["blue"]), ("50 wh", C["orange"])]):
        for i, l in enumerate(labs):
            v = [x[3] for x in rows if x[1] == l and x[2] == scale]
            if v:
                ax.bar(i + (j - 0.5) * 0.36, v[0], 0.34, color=col, label=scale if i == 0 else None)
                ax.text(i + (j - 0.5) * 0.36, v[0], f"{v[0]:+.1f}%", ha="center", va="bottom" if v[0] >= 0 else "top", fontsize=7, color=TXT)
    for i, l in enumerate(labs):
        p = PAPER_E1[int(l.split(":")[0])]
        ax.plot([i - 0.4, i + 0.4], [p, p], color=TXT, lw=1.2, ls="--", label="Paper (200 wh)" if i == 0 else None)
    ax.axhline(0, color=TXT2, lw=0.8)
    ax.set_xticks(range(len(labs)), [f"TP:AP {l}" for l in labs])
    ax.set_ylabel("OLAP latency, sync on vs off (%)")
    ax.set_title("E1 slowdown by scale", fontsize=9, color=TXT)
    if not any(x[2] == "50 wh" for x in rows):
        ax.text(0.5, 0.55, "50 wh: not measured\n(TiKV OOM-killed, CHANGES X2)", transform=ax.transAxes, ha="center", fontsize=8, color=TXT2)
    ax.legend(fontsize=7)
    ax = axes[1]
    for i, (scale, sysl, v) in enumerate(cmp_):
        ax.bar(i, v, 0.6, color=C["blue"] if scale.startswith("4") else C["orange"])
        ax.text(i, v, f"{v:+.1f}%", ha="center", va="bottom" if v >= 0 else "top", fontsize=7, color=TXT)
    ax.axhspan(-40.59, -20.72, color="#999999", alpha=0.18, label="Paper Fig 6 range (-20.7..-40.6%)")
    ax.axhline(0, color=TXT2, lw=0.8)
    ax.set_xticks(range(len(cmp_)), [f"{s}\n{l}" for s, l, _ in cmp_], fontsize=7)
    ax.set_ylabel("Completion time vs TiDB (%)")
    ax.set_title("Balanced 1:1, 4TP+4AP: Jasper vs TiDB by scale", fontsize=9, color=TXT)
    if not any(c[0] == "50 wh" for c in cmp_):
        ax.text(0.5, 0.6, "50 wh: not measured\n(TiKV OOM-killed, CHANGES X2)", transform=ax.transAxes, ha="center", fontsize=8, color=TXT2)
    ax.legend(fontsize=7, loc="lower left")
    save(fig, "d_scale_4wh_vs_50wh")
print("plots in", OUT, sorted(os.listdir(OUT)))
