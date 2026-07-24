"""Sidebar filters shared across pages.

The date control keys off the HubSpot deal **create date** (deals.createdate),
not the internal ETL snapshot_date. Date-sensitive views are computed live from
deals_base() and filtered via filter_deals(); pre-aggregated rpt_* tables can only
be sliced by pipeline/owner, handled by apply().
"""

from dataclasses import dataclass, field

import pandas as pd
import streamlit as st

from dashboard_app import data
from dashboard_app.labels import pretty, to_raw

OWNER_COLS = ("deal_owner", "owner_id")  # selections are owner ids (see sidebar_filters)


@dataclass
class Filters:
    pipelines: list = field(default_factory=list)   # raw pipeline values
    owners: list = field(default_factory=list)
    date_from: pd.Timestamp | None = None           # createdate range
    date_to: pd.Timestamp | None = None

    def filter_deals(self, df: pd.DataFrame) -> pd.DataFrame:
        """Apply createdate range + pipeline + owner to the deal-level base."""
        if df.empty:
            return df
        out = df
        if self.pipelines:
            out = out[out["pipeline"].isin(self.pipelines)]
        if self.owners and "deal_owner" in out.columns:
            out = out[out["deal_owner"].isin(self.owners)]
        if self.date_from is not None:
            cd = pd.to_datetime(out["create_date"], errors="coerce")
            out = out[(cd >= self.date_from) & (cd < self.date_to)]
        return out

    def apply(self, df: pd.DataFrame) -> pd.DataFrame:
        """Filter a pre-aggregated rpt_* table — pipeline/owner only (no date)."""
        if df.empty:
            return df
        out = df
        if self.pipelines and "pipeline" in out.columns:
            out = out[out["pipeline"].isin(self.pipelines)]
        if self.owners:
            for col in OWNER_COLS:
                if col in out.columns:
                    out = out[out[col].isin(self.owners)]
                    break
        return out

    def apply_monthly(self, df: pd.DataFrame, month_col: str = "month") -> pd.DataFrame:
        """Filter a date-grained rpt_* table (rpt_deals_monthly/rpt_funnel_monthly).

        pipeline/owner via apply(), plus the create-date range compared against the
        'YYYY-MM' month column. The range is **month-granular**: a sub-month
        selection snaps to whole created-months (the date-grained tables roll up to
        the deal's created month)."""
        if df.empty:
            return df
        out = self.apply(df)
        if self.date_from is not None and month_col in out.columns:
            lo = self.date_from.strftime("%Y-%m")
            # date_to is exclusive (picked end + 1 day); step back to the last
            # selected day so its month bounds the inclusive upper edge.
            hi = (self.date_to - pd.Timedelta(days=1)).strftime("%Y-%m")
            out = out[(out[month_col] >= lo) & (out[month_col] <= hi)]
        return out


def sidebar_filters() -> Filters:
    """Render the shared sidebar filters.

    Each widget carries a stable key so its selection lives in st.session_state
    and survives page navigation. We pass ONLY key= (no default=/value=) — passing
    both makes Streamlit warn and the precedence is undefined; the guarded seeds
    below establish the initial value instead.
    """
    st.sidebar.header("Filters")

    raw_pipes = data.distinct("dim_pipeline", "display_name")
    # show pretty labels, map selection back to raw values
    pretty_pipes = [pretty(p) for p in raw_pipes]
    if "flt_pipelines" not in st.session_state:
        st.session_state["flt_pipelines"] = []
    sel_pretty = st.sidebar.multiselect("Pipeline", pretty_pipes, key="flt_pipelines")
    sel_pipes = [to_raw(p) for p in sel_pretty]

    # owners: show human names, map back to id for filtering
    own_df = data.q('SELECT owner_id, name FROM dim_owners ORDER BY name')
    name_to_id = dict(zip(own_df["name"], own_df["owner_id"])) if not own_df.empty else {}
    owner_names = list(name_to_id.keys())
    if "flt_owners" not in st.session_state:
        st.session_state["flt_owners"] = []
    sel_owner_names = st.sidebar.multiselect("Owner", owner_names, key="flt_owners")
    sel_owners = [name_to_id[n] for n in sel_owner_names]

    d_from, d_to = None, None
    rng = data.q(
        "SELECT MIN(TRY_CAST(createdate AS DATE)) lo, MAX(TRY_CAST(createdate AS DATE)) hi FROM deals"
    )
    if not rng.empty and pd.notna(rng.loc[0, "hi"]):
        lo = pd.to_datetime(rng.loc[0, "lo"]).date()
        hi = pd.to_datetime(rng.loc[0, "hi"]).date()
        # Seed once, clamped into the current [lo, hi] — a persisted range from a
        # prior session that falls outside today's data bounds would otherwise make
        # date_input raise and the control "not work".
        prev = st.session_state.get("flt_dates")
        if not (isinstance(prev, (tuple, list)) and len(prev) == 2):
            st.session_state["flt_dates"] = (lo, hi)
        else:
            st.session_state["flt_dates"] = (
                min(max(prev[0], lo), hi),
                min(max(prev[1], lo), hi),
            )
        picked = st.sidebar.date_input(
            "Create date range", min_value=lo, max_value=hi, key="flt_dates"
        )
        # date_input range can return a tuple OR list (and a 1-element value
        # mid-edit) — accept both, only apply when both ends are chosen.
        if isinstance(picked, (tuple, list)) and len(picked) == 2:
            d_from = pd.Timestamp(picked[0])
            d_to = pd.Timestamp(picked[1]) + pd.Timedelta(days=1)

    st.sidebar.caption(
        "Date range = HubSpot deal create month (metrics roll up to created-month, "
        "so a sub-month range snaps to whole months). Conversion/dwell tables stay all-time."
    )
    return Filters(pipelines=sel_pipes, owners=sel_owners, date_from=d_from, date_to=d_to)
