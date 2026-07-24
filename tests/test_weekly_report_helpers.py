import pandas as pd
import pytest

from notebooks.weekly_report_helpers import select_top_movements


def test_top_movements_filters_before_ranking_and_breaks_ties_by_deal_id():
    summary = pd.DataFrame(
        [
            {"week_start": "2026-04-13", "deal_id": "d2", "current_amount_usd": 200},
            {"week_start": "2026-04-13", "deal_id": "d1", "current_amount_usd": 200},
            {"week_start": "2026-04-13", "deal_id": "d3", "current_amount_usd": 500},
            {"week_start": "2026-04-20", "deal_id": "d4", "current_amount_usd": 900},
        ]
    )
    filtered_moves = pd.DataFrame(
        [
            {"week_start": "2026-04-13", "deal_id": "d1"},
            {"week_start": "2026-04-13", "deal_id": "d2"},
        ]
    )

    result = select_top_movements(summary, filtered_moves, "2026-04-13", 1)
    assert result[["filtered_value_rank", "deal_id"]].to_records(index=False).tolist() == [
        (1, "d1")
    ]

    all_rows = select_top_movements(summary, filtered_moves, "2026-04-13", None)
    assert all_rows["deal_id"].tolist() == ["d1", "d2"]


@pytest.mark.parametrize("bad_value", [0, -1, 1.5, True])
def test_top_movements_rejects_invalid_limit(bad_value):
    empty = pd.DataFrame(columns=["week_start", "deal_id", "current_amount_usd"])
    with pytest.raises(ValueError):
        select_top_movements(empty, empty, "2026-04-13", bad_value)
