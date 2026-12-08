"""Atlas of published gene signatures scored against the untreated arm.

Every gene set of three public collections is scored on the 32,642 labelled pre-treatment ReSisTrace cells:
  - MSigDB Hallmark (50 sets),
  - the 40 malignant meta-programs of Gavish et al. 2023 (MSigDB C4 3CA), recurrent cancer-cell states,
  - MSigDB C2 chemical and genetic perturbations (CGP), which holds the published drug-resistance and
    drug-sensitivity signatures (flagged by name, see DRUG_RE and NOT_DRUG below).
A set's score is the mean of per-sample z-scored log expression over its genes, minus the expected score of expression-matched control genes, residualised on log UMIs and log detected genes within each sample (sets with 10-500 genes in the
5,000 stored genes). For each set and arm we report the AUROC of the score for the sister's fate, and for each
drug arm:
  auroc_resid   AUROC after regressing the score on the fitness model's logit within each sample, i.e. what the
                signature says about the drug beyond fitness;
  excess        sign(AUROC_drug - 0.5) * (AUROC_drug - AUROC_control): how much more the signature predicts
                under the drug than without one, with a Hanley-McNeil z test (arms are disjoint cells) and
                Benjamini-Hochberg FDR over sets within each arm.
Gene-set files: data/ref/{h.all,c4.3ca,c2.cgp}.v2024.1.Hs.symbols.gmt from data.broadinstitute.org/gsea-msigdb.

Run: .venv/bin/python scripts/37_signature_atlas.py
"""
import argparse
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import sparse, stats
from sklearn.metrics import roc_auc_score

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from persist.fitadj import default_model  # noqa: E402
from persist.runner import load_context  # noqa: E402
from persist.utils import get_logger, load_config  # noqa: E402

DRUG_RE = re.compile(r"RESIST|SENSITIV|PERSIST|CHEMOSENSITIV|_RESPONSE_TO_")
NOT_DRUG = re.compile(r"INSULIN|MACROPHAGE|SERUM|TSC|NEOPLASTIC_TRANSF|RADIATION|APO2|ESTROGEN_INDEPENDENT")
COLLECTIONS = {"hallmark": "h.all.v2024.1.Hs.symbols.gmt", "3ca": "c4.3ca.v2024.1.Hs.symbols.gmt",
               "cgp": "c2.cgp.v2024.1.Hs.symbols.gmt"}

ap = argparse.ArgumentParser()
ap.add_argument("--config")
ap.add_argument("--cc-mode", default="keep")
ap.add_argument("--min-genes", type=int, default=10)
ap.add_argument("--max-genes", type=int, default=500)
args = ap.parse_args()
cfg = load_config(args.config)
log = get_logger("atlas")
R = Path(cfg["paths"]["results_dir"])
ref = Path(cfg["paths"]["ref_dir"])

ctx = load_context(cfg, args.cc_mode)
lab = ctx.obs["labeled"].to_numpy().astype(bool)        # the 32,642 cells with a sister-derived label
a = ctx.adata[lab]
obs = a.obs
arms = obs["arm"].astype(str).to_numpy()
samples = ctx.samples[lab]
y = ctx.y[lab]
X = a.X.toarray() if sparse.issparse(a.X) else np.asarray(a.X)
X = X.astype(np.float32)
for s in np.unique(samples):                       # per-sample z-score, as in the main preprocessing
    m = samples == s
    mu, sd = X[m].mean(0), X[m].std(0)
    sd[sd == 0] = 1
    X[m] = (X[m] - mu) / sd
X = np.asfortranarray(X)                           # fast column access
# Depth correction. Pre-resistant cells have fewer UMIs, so the plain mean z-score of almost any gene set is
# lower in them. Following Tirosh et al., each gene's score is taken relative to genes of similar mean expression:
# genes are split into 25 expression bins and the set score subtracts, for each set gene, the mean z-score of its
# bin (the expected score of a random control set matched on expression). The result is then residualised on log
# UMIs and log detected genes within each sample (variant "adjusted"); the plain mean is kept as variant "raw".
raw_mean = np.asarray(a.X.mean(0)).ravel() if sparse.issparse(a.X) else a.X.mean(0)
bins = pd.qcut(pd.Series(raw_mean).rank(method="first"), 25, labels=False).to_numpy()
bin_mean = np.column_stack([X[:, bins == b].mean(1) for b in range(25)])   # cells x bins
cov = np.column_stack([np.log1p(obs["nCount_RNA"].to_numpy(float)), np.log1p(obs["nFeature_RNA"].to_numpy(float))])


def depth_resid(v):
    out = np.empty_like(v)
    for s in np.unique(samples):
        m = samples == s
        Z = np.column_stack([np.ones(m.sum()), cov[m]])
        out[m] = v[m] - Z @ np.linalg.lstsq(Z, v[m], rcond=None)[0]
    return out


sym = a.var["symbol"].astype(str).to_numpy()
col = {}
for i, g in enumerate(sym):
    col.setdefault(g, i)

sets = []
for coll, fn in COLLECTIONS.items():
    for line in open(ref / fn):
        parts = line.rstrip("\n").split("\t")
        name, genes = parts[0], parts[2:]
        if coll == "3ca" and "MALIGNANT" not in name:
            continue
        idx = sorted({col[g] for g in genes if g in col})
        if args.min_genes <= len(idx) <= args.max_genes:
            drug = coll == "cgp" and bool(DRUG_RE.search(name)) and not NOT_DRUG.search(name)
            sets.append((coll, name, len(genes), idx, drug))
log.info(f"{len(sets)} gene sets kept ({sum(s[4] for s in sets)} drug-response signatures)")

# fitness logit for drug-arm cells: PCA model trained on all control cells
P = ctx.features("pca")[lab]
c = np.flatnonzero(arms == "Control")
fit = default_model(seed=cfg["seed"]).fit(P[c], y[c])
f_logit = fit.decision_function(P)


def hm_se(auc, n1, n0):
    q1, q2 = auc / (2 - auc), 2 * auc ** 2 / (1 + auc)
    return np.sqrt((auc * (1 - auc) + (n1 - 1) * (q1 - auc ** 2) + (n0 - 1) * (q2 - auc ** 2)) / (n1 * n0))


def resid_within(score, f, smp):
    out = np.empty_like(score)
    for s in np.unique(smp):
        m = smp == s
        out[m] = score[m] - np.polyval(np.polyfit(f[m], score[m], 1), f[m])
    return out


arm_names = ["Carboplatin", "Olaparib", "NK", "Control"]
masks = {arm: arms == arm for arm in arm_names}
rows = []
for k, (coll, name, n_all, idx, drug) in enumerate(sets):
    raw = X[:, idx].mean(1)
    sc = depth_resid(raw - bin_mean[:, bins[idx]].mean(1))
    r = {"collection": coll, "set": name, "n_genes_set": n_all, "n_genes_used": len(idx), "drug_signature": drug}
    for arm in arm_names:
        m = masks[arm]
        r[f"auroc_raw_{arm}"] = roc_auc_score(y[m], raw[m])
        r[f"auroc_{arm}"] = roc_auc_score(y[m], sc[m])
        r[f"se_{arm}"] = hm_se(r[f"auroc_{arm}"], y[m].sum(), (1 - y[m]).sum())
        if arm != "Control":
            r[f"auroc_resid_{arm}"] = roc_auc_score(y[m], resid_within(sc[m], f_logit[m], samples[m]))
    rows.append(r)
    if k % 500 == 0:
        log.info(f"{k}/{len(sets)}")
df = pd.DataFrame(rows)

for arm in arm_names[:3]:
    sgn = np.sign(df[f"auroc_{arm}"] - 0.5)
    df[f"excess_{arm}"] = sgn * (df[f"auroc_{arm}"] - df["auroc_Control"])
    z = df[f"excess_{arm}"] / np.sqrt(df[f"se_{arm}"] ** 2 + df["se_Control"] ** 2)
    df[f"p_excess_{arm}"] = stats.norm.sf(z)        # one-sided: stronger under the drug than without it
    df[f"fdr_excess_{arm}"] = stats.false_discovery_control(df[f"p_excess_{arm}"].to_numpy())
df.to_csv(R / "signature_atlas.csv", index=False)

# ---- summary
summ = []
for arm in arm_names[:3]:
    for label, sub in [("all", df), ("drug_signatures", df[df.drug_signature]), ("hallmark", df[df.collection == "hallmark"]),
                       ("3ca", df[df.collection == "3ca"])]:
        dd = sub[f"auroc_{arm}"] - 0.5
        dc = sub["auroc_Control"] - 0.5
        inf = dd.abs() >= 0.05
        summ.append({
            "arm": arm, "group": label, "n_sets": len(sub),
            "pearson_drug_vs_control": stats.pearsonr(dd, dc).statistic,
            "slope_control_on_drug": np.polyfit(dd, dc, 1)[0],
            "n_informative": int(inf.sum()),
            "frac_informative_same_sign_in_control": float((np.sign(dd[inf]) == np.sign(dc[inf])).mean()) if inf.any() else np.nan,
            "median_resid_over_raw": float(((sub.loc[inf, f"auroc_resid_{arm}"] - 0.5).abs() / dd[inf].abs()).median()) if inf.any() else np.nan,
            "n_drug_specific_fdr05": int((sub[f"fdr_excess_{arm}"] < 0.05).sum()),
            "max_abs_auroc_minus_half": float(dd.abs().max()),
        })
summ = pd.DataFrame(summ)
summ.to_csv(R / "signature_atlas_summary.csv", index=False)
print(summ.round(3).to_string())
rs = df[df.drug_signature & df.set.str.contains("RESIST")]
up, dn = rs[rs.set.str.endswith("_UP")], rs[rs.set.str.endswith("_DN")]
dirn = pd.DataFrame([{"arm": arm, "variant": v, "n_up": len(up), "n_dn": len(dn),
                      "frac_up_above_half": float((up[f"auroc{p}_{arm}"] > 0.5).mean()),
                      "frac_dn_below_half": float((dn[f"auroc{p}_{arm}"] < 0.5).mean())}
                     for arm in arm_names for v, p in [("adjusted", ""), ("raw", "_raw")]])
dirn.to_csv(R / "signature_atlas_resistance_direction.csv", index=False)
print(dirn.round(2).to_string())
for arm in arm_names[:3]:
    top = df[df[f"fdr_excess_{arm}"] < 0.05].sort_values(f"excess_{arm}", ascending=False)
    print(f"\n{arm}: {len(top)} sets stronger under the drug than without (FDR<0.05); top 10:")
    print(top[["collection", "set", f"auroc_{arm}", "auroc_Control", f"auroc_resid_{arm}", f"excess_{arm}"]].head(10).round(3).to_string())
