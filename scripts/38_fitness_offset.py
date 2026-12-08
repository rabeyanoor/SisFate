"""The fitness-offset model: validation on synthetic data, then the drug-specific axis of ReSisTrace.

Part 1 (synthetic, known answer). In `persist.simulate`, dimension 0 is fitness and dimension 1 is the drug-specific
axis. For each true drug-specific effect b we fit the naive drug-arm model and the fitness-offset model
(`persist.contrast`) on 25 independent experiments and record how well each weight vector points along the true
drug axis (cosine), and the AUROC of the drug-specific score on drug-arm and on untreated-arm labels.

Part 2 (ReSisTrace). For each drug arm, on the 50 principal components: the naive model, the fitness model, the
offset model and the drug-specific axis (`drug_specific_axis`), the transfer of each arm's drug-specific axis to
the other arms, and the genes and Hallmark programmes that correlate with the drug-specific score within each
drug arm (Spearman correlation with per-sample z-scored expression; preranked GSEA on the correlations).

Run: .venv/bin/python scripts/38_fitness_offset.py [--n-rep 25]
"""
import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import sparse, stats
from sklearn.metrics import roc_auc_score

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from persist.contrast import _std, cosine, drug_specific_axis, fitness_only_null  # noqa: E402
from persist.simulate import simulate  # noqa: E402
from persist.utils import get_logger, load_config  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--config")
ap.add_argument("--n-rep", type=int, default=25)
ap.add_argument("--skip-sim", action="store_true")
ap.add_argument("--sim-only", action="store_true")
args = ap.parse_args()
cfg = load_config(args.config)
log = get_logger("offset")
R = Path(cfg["paths"]["results_dir"])

# ---------------------------------------------------------------- part 1: synthetic
if not args.skip_sim:
    rows = []
    e0, e1 = np.eye(10)[0], np.eye(10)[1]
    for b in [0.0, 0.05, 0.10, 0.15, 0.20, 0.25]:
        for rep in range(args.n_rep):
            X, y, g, arms, _, _ = simulate(n_families=9000, n_control_families=4000, a=0.55, b=b,
                                           label_noise=0.1, seed=1000 * rep + int(b * 100))
            r, W = drug_specific_axis(X, y, g, arms, return_weights=True)
            w = W["Drug"]
            r = r.iloc[0].to_dict()
            r.update({"b_true": b, "rep": rep,
                      "cos_naive_true_drug_axis": cosine(w["naive"], e1),
                      "cos_specific_true_drug_axis": cosine(w["specific"], e1),
                      "cos_specific_true_fitness_axis": cosine(w["specific"], e0)})
            rows.append(r)
        log.info(f"b={b} done")
    sim = pd.DataFrame(rows)
    sim.to_csv(R / "fitness_offset_simulation.csv", index=False)
    cols = ["auroc_naive", "auroc_fitness", "auroc_specific", "auroc_specific_on_control",
            "cos_naive_true_drug_axis", "cos_specific_true_drug_axis", "cos_specific_true_fitness_axis"]
    s = sim.groupby("b_true")[cols].agg(["mean", "std"]).round(3)
    s.to_csv(R / "fitness_offset_simulation_summary.csv")
    print(s.to_string())

# ---------------------------------------------------------------- part 2: ReSisTrace
if args.sim_only:
    sys.exit(0)
from persist.interpret import hallmark_gsea  # noqa: E402
from persist.runner import load_context  # noqa: E402

for cc in ["keep", "regress_all"]:
    ctx = load_context(cfg, cc)
    lab = ctx.obs["labeled"].to_numpy().astype(bool)
    arms = ctx.obs["arm"].astype(str).to_numpy()[lab]
    P = ctx.features("pca")[lab]
    yl, gl, sl = ctx.y[lab], ctx.groups[lab], ctx.samples[lab]
    res, W = drug_specific_axis(P, yl, gl, arms, return_weights=True)
    res.insert(0, "cc_mode", cc)
    nul = fitness_only_null(P, yl, gl, arms, n_null=50, seed=cfg["seed"])
    res = res.merge(nul.drop(columns=["auroc_specific"]), on="arm")
    # transfer: each arm's drug-specific axis scored on every arm's labels
    c = arms == "Control"
    Ps = _std(P, P[c])
    tr = []
    for src in W:
        for tgt in ["Carboplatin", "Olaparib", "NK", "Control"]:
            m = arms == tgt
            tr.append({"cc_mode": cc, "axis_from": src, "labels_of": tgt,
                       "auroc": roc_auc_score(yl[m], Ps[m] @ W[src]["specific"])})
    tr = pd.DataFrame(tr)
    cos = pd.DataFrame([{"cc_mode": cc, "a": a1, "b": a2, "cos_specific": cosine(W[a1]["specific"], W[a2]["specific"]),
                         "cos_naive": cosine(W[a1]["naive"], W[a2]["naive"])}
                        for i, a1 in enumerate(W) for a2 in list(W)[i + 1:]])
    if cc == "keep":
        out_res, out_tr, out_cos = [res], [tr], [cos]
    else:
        out_res.append(res); out_tr.append(tr); out_cos.append(cos)
    print(res.round(3).to_string()); print(tr.pivot(index="axis_from", columns="labels_of", values="auroc").round(3))
    print(cos.round(3).to_string())

    if cc == "keep":   # genes and programmes of the drug-specific axis
        a = ctx.adata[lab]
        Xg = a.X.toarray() if sparse.issparse(a.X) else np.asarray(a.X)
        sym = a.var["symbol"].astype(str).to_numpy()
        out_dir = R / "interpret"
        for arm in W:
            m = np.flatnonzero(arms == arm)
            score = Ps[m] @ W[arm]["specific"]
            Z = Xg[m].astype(np.float32)
            for s_ in np.unique(sl[m]):
                k = sl[m] == s_
                Z[k] = (Z[k] - Z[k].mean(0)) / np.where(Z[k].std(0) == 0, 1, Z[k].std(0))
            rs = stats.rankdata(score)
            RZ = np.apply_along_axis(stats.rankdata, 0, Z)
            rho = ((RZ - RZ.mean(0)) * (rs - rs.mean())[:, None]).sum(0) / (
                np.sqrt(((RZ - RZ.mean(0)) ** 2).sum(0)) * np.sqrt(((rs - rs.mean()) ** 2).sum()) + 1e-12)
            t = pd.DataFrame({"symbol": sym, "rho": rho}).dropna().drop_duplicates("symbol")
            t = t.set_index("symbol").sort_values("rho", ascending=False)
            t.to_csv(out_dir / f"specific_axis_genes_{arm}.csv")
            gs = hallmark_gsea(t.rename_axis(None).assign(z=t["rho"]).reset_index().rename(columns={"index": "symbol"}),
                               "z", cfg["paths"]["ref_dir"], cfg["seed"])
            gs.to_csv(out_dir / f"gsea_hallmark_specific_axis_{arm}.csv", index=False)
            sig = gs[gs["FDR q-val"].astype(float) < 0.05]
            log.info(f"{arm} specific axis: top+ {t.index[:12].tolist()} top- {t.index[-12:].tolist()}")
            log.info(f"{arm} Hallmark FDR<0.05: " + ", ".join(f"{r.Term} ({float(r.NES):+.2f})" for r in sig.itertuples()))

pd.concat(out_res).to_csv(R / "fitness_offset_resistrace.csv", index=False)
pd.concat(out_tr).to_csv(R / "fitness_offset_transfer.csv", index=False)
pd.concat(out_cos).to_csv(R / "fitness_offset_axis_cosines.csv", index=False)
