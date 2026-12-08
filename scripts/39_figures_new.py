"""Figures for the signature atlas and the fitness-offset model, read only from results/.

Run after scripts/37_signature_atlas.py and scripts/38_fitness_offset.py:
    .venv/bin/python scripts/39_figures_new.py
"""
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from persist.utils import load_config  # noqa: E402

BLUE, ORANGE, AQUA, YELLOW, MAGENTA, GREEN, VIOLET, RED = \
    "#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#4a3aa7", "#e34948"
INK, INK2, MUTED, GRID, SURFACE = "#0b0b0b", "#52514e", "#a8a79f", "#ecebe7", "#ffffff"
ARM_COLOR = {"Carboplatin": BLUE, "Olaparib": ORANGE, "NK": AQUA, "Control": INK2}
DRUGS = ["Carboplatin", "Olaparib", "NK"]
plt.rcParams.update({
    "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
    "axes.edgecolor": MUTED, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
    "text.color": INK, "axes.spines.top": False, "axes.spines.right": False, "font.size": 7.5,
    "axes.titlesize": 8.5, "axes.labelsize": 7.5, "legend.fontsize": 6.5, "axes.grid": True,
    "grid.color": GRID, "grid.linewidth": 0.5, "axes.axisbelow": True, "font.family": "sans-serif",
    "font.sans-serif": ["Arial", "Liberation Sans", "DejaVu Sans"], "pdf.fonttype": 42,
})
cfg = load_config(None)
R = Path(cfg["paths"]["results_dir"])
OUT = R / "figures" / "paper"
OUT.mkdir(parents=True, exist_ok=True)


def save(fig, name):
    for ext in ("png", "pdf"):
        fig.savefig(OUT / f"{name}.{ext}", dpi=300, bbox_inches="tight")
    plt.close(fig)
    print(f"wrote {name}")


def tag(ax, letter):
    ax.text(-0.02, 1.04, letter, transform=ax.transAxes, fontsize=10, fontweight="bold", va="bottom", ha="right")


# ------------------------------------------------------------------ Fig. 8: signature atlas
at = pd.read_csv(R / "signature_atlas.csv")
fig, axes = plt.subplots(1, 3, figsize=(7.2, 2.5), gridspec_kw={"width_ratios": [1, 1, 1.15], "wspace": 0.45})
ax = axes[0]
other = at[~at.drug_signature & (at.collection == "cgp")]
ax.scatter(other["auroc_Control"], other[[f"auroc_{a}" for a in DRUGS]].mean(1), s=2, c=MUTED, lw=0, alpha=0.5,
           label="Other CGP sets", rasterized=True)
for coll, col, lab in [("hallmark", VIOLET, "Hallmark"), ("3ca", GREEN, "Cancer meta-programmes")]:
    s = at[at.collection == coll]
    ax.scatter(s["auroc_Control"], s[[f"auroc_{a}" for a in DRUGS]].mean(1), s=6, c=col, lw=0, label=lab)
s = at[at.drug_signature]
ax.scatter(s["auroc_Control"], s[[f"auroc_{a}" for a in DRUGS]].mean(1), s=7, c=RED, lw=0,
           label="Drug-response signatures")
lim = [0.3, 0.7]
ax.plot(lim, lim, c=INK2, lw=0.6, ls="--")
ax.set_xlim(lim); ax.set_ylim(lim)
ax.set_xlabel("AUROC, untreated arm"); ax.set_ylabel("AUROC, drug arms (mean)")
ax.legend(frameon=False, loc="lower right", markerscale=2, handletextpad=0.2, fontsize=6)
tag(ax, "a")

ax = axes[1]
for i, arm in enumerate(DRUGS):
    s = at[at.drug_signature]
    raw = (s[f"auroc_{arm}"] - 0.5).abs()
    res = (s[f"auroc_resid_{arm}"] - 0.5).abs()
    keep = raw >= 0.05
    ax.scatter(raw[keep], res[keep], s=6, c=ARM_COLOR[arm], lw=0, label=arm, alpha=0.8)
ax.plot([0, 0.2], [0, 0.2], c=INK2, lw=0.6, ls="--")
ax.set_xlim(0.04, 0.2); ax.set_ylim(0, 0.2)
ax.set_xlabel("|AUROC − 0.5|, signature"); ax.set_ylabel("|AUROC − 0.5| beyond fitness")
ax.legend(frameon=False, loc="upper left", handletextpad=0.2)
tag(ax, "b")

ax = axes[2]
summ = pd.read_csv(R / "signature_atlas_summary.csv")
groups = ["all", "drug_signatures", "hallmark", "3ca"]
glab = {"all": "All sets", "drug_signatures": "Drug-response", "hallmark": "Hallmark", "3ca": "Meta-programmes"}
x = np.arange(len(groups))
for i, arm in enumerate(DRUGS):
    v = [summ[(summ.arm == arm) & (summ.group == g)]["pearson_drug_vs_control"].iloc[0] for g in groups]
    ax.bar(x + (i - 1) * 0.25, v, 0.24, color=ARM_COLOR[arm], label=arm)
ax.set_xticks(x); ax.set_xticklabels([glab[g] for g in groups], rotation=20, ha="right")
ax.set_ylim(0, 1.15); ax.set_yticks([0, 0.2, 0.4, 0.6, 0.8, 1.0])
ax.set_ylabel("Correlation of signature AUROC,\ndrug arm vs untreated arm")
ax.legend(frameon=False, loc="upper left", ncol=3, fontsize=6, handlelength=1, columnspacing=0.8)
tag(ax, "c")
save(fig, "Fig_signature_atlas")

# ------------------------------------------------------------------ Fig. 9: fitness-offset model
sim = pd.read_csv(R / "fitness_offset_simulation.csv")
rr = pd.read_csv(R / "fitness_offset_resistrace.csv")
tr = pd.read_csv(R / "fitness_offset_transfer.csv")
fig = plt.figure(figsize=(7.2, 4.6))
gs = fig.add_gridspec(2, 3, hspace=0.6, wspace=0.5)

ax = fig.add_subplot(gs[0, 0])
g = sim.groupby("b_true")
for col, c_, lab in [("cos_specific_true_drug_axis", RED, "Fitness-offset model"),
                     ("cos_naive_true_drug_axis", INK2, "Naive drug-arm model")]:
    m, sd = g[col].mean(), g[col].std()
    ax.errorbar(m.index, m, yerr=sd, color=c_, marker="o", ms=3, lw=1, capsize=2, label=lab)
ax.set_xlabel("True drug-specific effect, b"); ax.set_ylabel("Cosine with true drug axis")
ax.set_ylim(-0.2, 1.05); ax.legend(frameon=False, loc="upper left")
tag(ax, "a")

ax = fig.add_subplot(gs[0, 1])
for col, c_, lab in [("auroc_specific", RED, "Drug arm labels"), ("auroc_specific_on_control", INK2, "Untreated arm labels")]:
    m, sd = g[col].mean(), g[col].std()
    ax.errorbar(m.index, m, yerr=sd, color=c_, marker="o", ms=3, lw=1, capsize=2, label=lab)
ax.axhline(0.5, c=MUTED, lw=0.6, ls="--")
ax.set_xlabel("True drug-specific effect, b"); ax.set_ylabel("AUROC of drug-specific score")
ax.legend(frameon=False, loc="upper left")
tag(ax, "b")

ax = fig.add_subplot(gs[0, 2])
k = rr[rr.cc_mode == "keep"].set_index("arm").loc[DRUGS]
cols = [("auroc_naive", "Naive"), ("auroc_fitness", "Fitness"), ("auroc_specific", "Specific"),
        ("auroc_specific_on_control", "Specific,\nuntreated")]
x = np.arange(len(cols))
for i, arm in enumerate(DRUGS):
    ax.bar(x + (i - 1) * 0.25, [k.loc[arm, c] for c, _ in cols], 0.24, color=ARM_COLOR[arm], label=arm)
    if "null_mean" in k:
        ax.plot([x[2] + (i - 1) * 0.25 - 0.12, x[2] + (i - 1) * 0.25 + 0.12], [k.loc[arm, "null_q975"]] * 2, c=INK, lw=1)
ax.axhline(0.5, c=MUTED, lw=0.6, ls="--")
ax.set_xticks(x); ax.set_xticklabels([lab for _, lab in cols], fontsize=6.5, rotation=30, ha="right")
ax.set_ylim(0.4, 0.8); ax.set_ylabel("AUROC")
ax.legend(frameon=False, loc="upper right", fontsize=6)
tag(ax, "c")

ax = fig.add_subplot(gs[1, 0])
t = tr[tr.cc_mode == "keep"].pivot(index="axis_from", columns="labels_of", values="auroc").loc[DRUGS,
                                                                                               DRUGS + ["Control"]]
for arm in DRUGS:   # the diagonal is in-sample in the transfer table; show the out-of-fold AUROC instead
    t.loc[arm, arm] = k.loc[arm, "auroc_specific"]
im = ax.imshow(t.values, cmap="RdBu_r", vmin=0.35, vmax=0.65)
for i in range(t.shape[0]):
    for j in range(t.shape[1]):
        ax.text(j, i, f"{t.values[i, j]:.2f}", ha="center", va="center", fontsize=6.5)
ax.set_xticks(range(t.shape[1])); ax.set_xticklabels(t.columns, rotation=30, ha="right")
ax.set_yticks(range(t.shape[0])); ax.set_yticklabels(t.index)
ax.set_xlabel("Labels of"); ax.set_ylabel("Drug-specific axis of")
ax.grid(False)
tag(ax, "d")

ax = fig.add_subplot(gs[1, 1:])
frames = []
for arm in DRUGS:
    gsx = pd.read_csv(R / "interpret" / f"gsea_hallmark_specific_axis_{arm}.csv")
    gsx["arm"] = arm
    frames.append(gsx)
gg = pd.concat(frames)
gg["NES"] = gg["NES"].astype(float); gg["FDR q-val"] = gg["FDR q-val"].astype(float)
sig_terms = gg[gg["FDR q-val"] < 0.05].groupby("Term")["NES"].apply(lambda v: v.abs().max()).sort_values(ascending=False)
terms = list(sig_terms.index[:14])
mat = gg[gg.Term.isin(terms)].pivot(index="Term", columns="arm", values="NES").reindex(index=terms, columns=DRUGS)
fdr = gg[gg.Term.isin(terms)].pivot(index="Term", columns="arm", values="FDR q-val").reindex(index=terms, columns=DRUGS)
im = ax.imshow(mat.values.T, cmap="RdBu_r", vmin=-3, vmax=3, aspect="auto")
for i in range(mat.shape[0]):
    for j in range(mat.shape[1]):
        if fdr.values[i, j] < 0.05:
            ax.text(i, j, "*", ha="center", va="center", fontsize=8)
ax.set_yticks(range(len(DRUGS))); ax.set_yticklabels(DRUGS)
ax.set_xticks(range(len(terms))); ax.set_xticklabels([s.replace("_", " ") for s in terms], rotation=40, ha="right",
                                                      fontsize=6)
ax.grid(False)
cb = fig.colorbar(im, ax=ax, fraction=0.025, pad=0.01); cb.set_label("NES")
tag(ax, "e")
save(fig, "Fig_fitness_offset")
