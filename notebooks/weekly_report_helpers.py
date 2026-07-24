"""Small, testable presentation helpers for the weekly management report."""

import pandas as pd


def select_top_movements(
    movement_summary: pd.DataFrame,
    filtered_moves: pd.DataFrame,
    selected_week,
    top_n: int | None,
) -> pd.DataFrame:
    """Filter moved deals first, then rank by current USD value deterministically."""
    if top_n is not None and (
        not isinstance(top_n, int) or isinstance(top_n, bool) or top_n <= 0
    ):
        raise ValueError("TOP_N must be a positive integer or None")

    selected_week = pd.Timestamp(selected_week)
    week_moves = filtered_moves[
        pd.to_datetime(filtered_moves["week_start"]) == selected_week
    ]
    eligible_deal_ids = set(week_moves["deal_id"])
    result = movement_summary[
        (pd.to_datetime(movement_summary["week_start"]) == selected_week)
        & movement_summary["deal_id"].isin(eligible_deal_ids)
    ].copy()
    result = result.sort_values(
        ["current_amount_usd", "deal_id"],
        ascending=[False, True],
        na_position="last",
        kind="stable",
    )
    if top_n is not None:
        result = result.head(top_n)
    result = result.reset_index(drop=True)
    result.insert(0, "filtered_value_rank", range(1, len(result) + 1))
    return result
