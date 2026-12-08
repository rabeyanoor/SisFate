"""Calibration of the fitness-only null of the fitness-offset model on synthetic data (Table S34).

For a true drug-specific effect b = 0 (no drug-specific state) and b = 0.15, eight synthetic sister experiments
each (9,000 drug-arm and 4,000 control families, 10% label noise) are analysed with `fitness_only_null`
(20 null replicates). A calibrated null rejects rarely at b = 0 and often at b = 0.15.

Run: .venv/bin/python scripts/38b_null_calibration.py   (about 1-2 h on a laptop CPU)
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from persist.contrast import fitness_only_null  # noqa: E402
from persist.simulate import simulate  # noqa: E402

rows = []
for b in [0.0, 0.15]:
    for rep in range(8):
        X, y, g, arms, _, _ = simulate(n_families=9000, n_control_families=4000, a=0.55, b=b, label_noise=0.1,
                                       seed=500 + rep + int(b * 100))
        r = fitness_only_null(X, y, g, arms, n_null=20).iloc[0].to_dict()
        r["b"] = b
        rows.append(r)
        print(b, rep, round(r["auroc_specific"], 3), round(r["null_mean"], 3), round(r["p_null"], 3), flush=True)
out = Path(__file__).resolve().parents[1] / "results" / "fitness_offset_null_calibration.csv"
pd.DataFrame(rows).to_csv(out, index=False)
