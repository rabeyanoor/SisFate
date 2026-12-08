"""Fitness-offset model: an estimate of the drug-specific state itself, not just of its size.

`fitadj.fitness_adjusted_report` measures *how much* a drug-arm predictor adds to a fitness model trained on the
untreated arm. This module estimates *what* it adds. A logistic model is fitted on the drug arm with the fitness
model's logit as a fixed offset, so its coefficients describe the direction in expression space that predicts
survival of the drug *among cells of equal fitness*:

    logit P(y = 1 | x) = alpha + gamma * f(x) + x @ w_drug

f(x) is the logit of the fitness model (trained only on untreated cells); gamma is left almost unpenalised and
w_drug is ridge-penalised. Because the fitness direction is absorbed by the offset, w_drug is not pulled towards
it, unlike the weights of a naive drug-arm model, which point mostly along fitness.

Checks reported by `drug_specific_axis`:
  auroc_naive / auroc_offset   out-of-fold AUROC of the naive drug model and of the offset model (fitness + w_drug)
  auroc_specific               AUROC of x @ w_drug alone on the drug-arm labels
  auroc_specific_on_control    AUROC of x @ w_drug on the *untreated* arm's labels: near 0.5 if it is not fitness
  rho_specific_fitness         Spearman correlation of x @ w_drug with the fitness score on drug-arm cells
  cos_naive_fitness            cosine between naive drug weights and fitness weights (in standardised space)
  cos_specific_fitness         the same for w_drug
The out-of-fold scores keep whole families on one side of every split.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import StratifiedGroupKFold

__all__ = ["fit_fitness", "fit_offset", "drug_specific_axis", "fitness_only_null", "cosine"]

_BIG = 100.0  # scale of the offset column: its coefficient is 1/_BIG as large, so the ridge barely touches it


def _std(X, ref):
    mu, sd = ref.mean(0), ref.std(0)
    sd[sd == 0] = 1.0
    return (X - mu) / sd


def _logit(p):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


def cosine(a, b) -> float:
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-12))


def fit_fitness(Xc, yc, C: float = 0.05, seed: int = 0) -> LogisticRegression:
    """Balanced L2 logistic regression on (already standardised) untreated-arm cells."""
    return LogisticRegression(C=C, class_weight="balanced", max_iter=3000, random_state=seed).fit(Xc, yc)


def fit_offset(X, y, f_logit, C: float = 0.05, seed: int = 0) -> tuple[np.ndarray, float, float]:
    """Drug-arm logistic regression with the fitness logit as a (nearly unpenalised) covariate.

    Returns (w_drug, gamma, intercept); X must be standardised.
    """
    Z = np.column_stack([X, f_logit * _BIG])
    m = LogisticRegression(C=C, class_weight="balanced", max_iter=3000, random_state=seed).fit(Z, y)
    w = m.coef_[0]
    return w[:-1], float(w[-1] * _BIG), float(m.intercept_[0])


def drug_specific_axis(X, y, groups, arms, control: str = "Control", C: float = 0.05, n_folds: int = 5,
                       seed: int = 0, return_weights: bool = False):
    """For every drug arm: naive model, fitness model, offset model and the drug-specific axis.

    X is standardised on the untreated arm. Returns a DataFrame (one row per drug arm) and, with
    `return_weights`, a dict arm -> {"naive", "specific", "fitness"} weight vectors fitted on all cells.
    """
    X, y, groups, arms = map(np.asarray, (X, y, groups, arms))
    c = np.flatnonzero(arms == control)
    Xs = _std(X, X[c])
    fit = fit_fitness(Xs[c], y[c], C, seed)
    w_fit = fit.coef_[0]
    # control cells: out-of-fold fitness scores, so the control AUROC of any axis is honest
    rows, weights = [], {}
    for arm in [a for a in pd.unique(arms) if a != control]:
        d = np.flatnonzero(arms == arm)
        Xd, yd, gd = Xs[d], y[d], groups[d]
        fd = _logit(fit.predict_proba(Xd)[:, 1])
        naive = np.empty(len(d))
        offset = np.empty(len(d))
        spec = np.empty(len(d))
        for tr, te in StratifiedGroupKFold(n_folds, shuffle=True, random_state=seed).split(Xd, yd, gd):
            m = LogisticRegression(C=C, class_weight="balanced", max_iter=3000, random_state=seed)
            naive[te] = m.fit(Xd[tr], yd[tr]).decision_function(Xd[te])
            w, g, b0 = fit_offset(Xd[tr], yd[tr], fd[tr], C, seed)
            spec[te] = Xd[te] @ w
            offset[te] = b0 + g * fd[te] + spec[te]
        w_naive = LogisticRegression(C=C, class_weight="balanced", max_iter=3000,
                                     random_state=seed).fit(Xd, yd).coef_[0]
        w_spec, gamma, _ = fit_offset(Xd, yd, fd, C, seed)
        # the specific axis is fitted on drug cells only, so scoring control cells is out-of-sample
        s_ctrl = Xs[c] @ w_spec
        rows.append({
            "arm": arm, "n_cells": len(d),
            "auroc_fitness": roc_auc_score(yd, fd),
            "auroc_naive": roc_auc_score(yd, naive),
            "auroc_offset": roc_auc_score(yd, offset),
            "auroc_specific": roc_auc_score(yd, spec),
            "auroc_specific_on_control": roc_auc_score(y[c], s_ctrl),
            "auroc_naive_on_control": roc_auc_score(y[c], Xs[c] @ w_naive),
            "rho_specific_fitness": stats.spearmanr(spec, fd).statistic,
            "rho_naive_fitness": stats.spearmanr(naive, fd).statistic,
            "cos_naive_fitness": cosine(w_naive, w_fit),
            "cos_specific_fitness": cosine(w_spec, w_fit),
            "gamma": gamma,
        })
        weights[arm] = {"naive": w_naive, "specific": w_spec, "fitness": w_fit}
    out = pd.DataFrame(rows)
    return (out, weights) if return_weights else out


def _oof_specific(Xd, yd, gd, fd, C, n_folds, seed):
    spec = np.empty(len(yd))
    for tr, te in StratifiedGroupKFold(n_folds, shuffle=True, random_state=seed).split(Xd, yd, gd):
        w, _, _ = fit_offset(Xd[tr], yd[tr], fd[tr], C, seed)
        spec[te] = Xd[te] @ w
    return roc_auc_score(yd, spec)


def fitness_only_null(X, y, groups, arms, control: str = "Control", n_null: int = 50, C: float = 0.05,
                      n_folds: int = 5, seed: int = 0) -> pd.DataFrame:
    """Null distribution of the drug-specific AUROC when drug-arm fate depends on fitness only.

    The fitness model is estimated from a finite untreated arm, so part of the true fitness direction is missed
    and the offset model can pick it up from the drug arm: even with no drug-specific state, the drug-specific
    AUROC sits slightly above 0.5. To reproduce this, each null replicate refits the fitness model on a family
    bootstrap of the untreated arm, calibrates that score to the drug arm's labels (logistic regression on its
    logit), draws new labels from it (one draw per family, so families stay concordant), and reruns the offset
    model with the *original* fitness score. The bootstrap fit stands in for the true fitness direction, so the
    gap between it and the original fit mimics the estimation error. Returns observed AUROC, null mean, null
    97.5% quantile and the one-sided p-value per drug arm.
    """
    X, y, groups, arms = map(np.asarray, (X, y, groups, arms))
    c = np.flatnonzero(arms == control)
    Xs = _std(X, X[c])
    fit = fit_fitness(Xs[c], y[c], C, seed)
    rng = np.random.default_rng(seed + 7)
    cf = groups[c]
    fam_c, inv_c = np.unique(cf, return_inverse=True)
    rows = []
    for arm in [a for a in pd.unique(arms) if a != control]:
        d = np.flatnonzero(arms == arm)
        Xd, yd, gd = Xs[d], y[d], groups[d]
        fd = _logit(fit.predict_proba(Xd)[:, 1])
        obs = _oof_specific(Xd, yd, gd, fd, C, n_folds, seed)
        fam_d, inv_d = np.unique(gd, return_inverse=True)
        null = []
        for r in range(n_null):
            pick = rng.integers(0, len(fam_c), len(fam_c))
            w = np.bincount(pick, minlength=len(fam_c))[inv_c]
            fb = LogisticRegression(C=C, class_weight="balanced", max_iter=3000, random_state=seed).fit(
                Xs[c], y[c], sample_weight=w.astype(float))
            fbd = _logit(fb.predict_proba(Xd)[:, 1])
            cal = LogisticRegression(C=1e6, max_iter=3000).fit(fbd[:, None], yd)
            p = cal.predict_proba(fbd[:, None])[:, 1]
            p_fam = np.bincount(inv_d, weights=p) / np.bincount(inv_d)
            y_star = (rng.random(len(fam_d)) < p_fam).astype(int)[inv_d]
            null.append(_oof_specific(Xd, y_star, gd, fd, C, n_folds, seed + r + 1))
        null = np.array(null)
        rows.append({"arm": arm, "auroc_specific": obs, "null_mean": null.mean(), "null_sd": null.std(ddof=1),
                     "null_q975": np.quantile(null, 0.975), "p_null": (np.sum(null >= obs) + 1) / (len(null) + 1),
                     "excess_over_null": obs - null.mean(), "n_null": len(null)})
    return pd.DataFrame(rows)
