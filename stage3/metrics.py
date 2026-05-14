from __future__ import annotations

import numpy as np
import pandas as pd


def calculate_metrics(nav: pd.Series, risk_free_rate: float = 0.02) -> dict[str, float]:
    daily_ret = nav.pct_change().dropna()
    total_ret = nav.iloc[-1] / nav.iloc[0] - 1 if len(nav) >= 2 else 0.0
    n_years = len(daily_ret) / 252 if len(daily_ret) > 0 else 0.0
    ann_ret = (1 + total_ret) ** (1 / n_years) - 1 if n_years > 0 else 0.0
    ann_vol = daily_ret.std() * np.sqrt(252) if len(daily_ret) > 0 else 0.0
    max_dd = ((nav - nav.cummax()) / nav.cummax()).min() if len(nav) > 0 else 0.0
    sharpe = (ann_ret - risk_free_rate) / ann_vol if ann_vol > 0 else 0.0
    calmar = ann_ret / abs(max_dd) if max_dd != 0 else 0.0
    return {
        "total_return": float(total_ret),
        "annualized_return": float(ann_ret),
        "annualized_volatility": float(ann_vol),
        "max_drawdown": float(max_dd),
        "sharpe_ratio": float(sharpe),
        "calmar_ratio": float(calmar),
        "n_days": int(len(nav)),
        "n_years": float(n_years),
    }


