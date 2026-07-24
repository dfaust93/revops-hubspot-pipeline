"""Headline KPIs read from the rpt_deals_monthly reporting table.

No metric is *defined* here — the definitions live in the reporting layer
(analytics/pipeline.py :: build_deals_monthly, which mirrors rpt_pipeline_health,
rpt_forecast_summary and rpt_pipeline_velocity). This module only sums the
additive columns of an already-filtered slice and derives the two display ratios
(pooled win rate, avg days to close). Summing every month for a pipeline/owner
reproduces the all-time rpt_* numbers.
"""

import pandas as pd


def kpis(m: pd.DataFrame) -> dict:
    """Headline KPIs from a filtered rpt_deals_monthly slice."""
    if m.empty:
        return dict(open_deals=0, pipeline_value=0.0, won_value=0.0, win_rate=0.0,
                    weighted_forecast=0.0, avg_days_to_close=0.0)
    won = int(m["won_deals"].sum())
    closed = won + int(m["lost_deals"].sum())
    close_n = int(m["close_deals_n"].sum())
    return dict(
        open_deals=int(m["open_deals"].sum()),
        pipeline_value=float(m["open_amount"].sum()),
        won_value=float(m["won_value"].sum()),
        win_rate=(100.0 * won / closed) if closed else 0.0,
        weighted_forecast=float(m["weighted_forecast"].sum()),
        avg_days_to_close=(float(m["close_days_sum"].sum()) / close_n) if close_n else 0.0,
    )
