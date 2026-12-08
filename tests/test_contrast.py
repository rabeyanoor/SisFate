import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from persist.contrast import cosine, drug_specific_axis  # noqa: E402
from persist.simulate import simulate  # noqa: E402


def test_offset_model_recovers_drug_axis():
    X, y, g, arms, _, _ = simulate(n_families=6000, n_control_families=4000, a=0.55, b=0.25, seed=3)
    res, W = drug_specific_axis(X, y, g, arms, return_weights=True)
    w = W["Drug"]
    e1 = np.eye(X.shape[1])[1]
    assert cosine(w["specific"], e1) > 0.8                 # points along the true drug axis
    assert cosine(w["specific"], e1) > cosine(w["naive"], e1) + 0.3
    r = res.iloc[0]
    assert abs(r["auroc_specific_on_control"] - 0.5) < 0.04  # carries no fitness signal
    assert r["auroc_specific"] > 0.56


def test_offset_model_null():
    X, y, g, arms, _, _ = simulate(n_families=6000, n_control_families=4000, a=0.55, b=0.0, seed=4)
    r = drug_specific_axis(X, y, g, arms).iloc[0]
    assert r["auroc_specific"] < 0.56
    assert abs(r["auroc_specific_on_control"] - 0.5) < 0.04
