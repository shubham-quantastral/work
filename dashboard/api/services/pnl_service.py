"""
Account-wise, logic-wise PnL.

Ground truth confirmed against real S3 data (2026-08-16):
  - PnL numbers come from the `daily_report_sw` report (pre-computed
    upstream; strategy-wise realized_pnl/unrealized_pnl/total_pnl per
    tradingsymbol). Its `strategy` column holds the same logic_id values
    used elsewhere in this app (e.g. "logic2"), plus "manual" for untagged
    trades.
  - Order-level detail (counts, buy/sell) comes from raw orders, attributed
    via the order's `tag` column — NOT a `strategy` column; raw orders don't
    have one.
  - Raw positions/holdings snapshots carry no per-row logic tag at all (Kite
    aggregates them per tradingsymbol across all orders), so they can't be
    split per logic. They're returned as account-level context only.

Rows whose strategy/tag doesn't match any of the account's known logics
(including "manual" and blank order tags) are grouped under "unassigned".
"""

import numpy as np
import pandas as pd

PNL_REPORT_COLUMNS = ("realized_pnl", "unrealized_pnl", "total_pnl")


def _clean_records(df: pd.DataFrame | None) -> list[dict]:
    if df is None or df.empty:
        return []
    df = df.replace([np.inf, -np.inf], np.nan)
    df = df.astype(object).where(pd.notnull(df), None)
    return df.to_dict(orient="records")


def _norm(value) -> str:
    return str(value).strip().casefold()


def _slice_by_column(df: pd.DataFrame | None, column: str, value: str) -> pd.DataFrame | None:
    if df is None or df.empty or column not in df.columns:
        return None
    mask = df[column].astype(str).str.strip().str.casefold() == _norm(value)
    return df[mask]


def _unassigned_by_column(df: pd.DataFrame | None, column: str, known_values: set[str]) -> pd.DataFrame | None:
    if df is None or df.empty:
        return None
    if column not in df.columns:
        return df
    known = {_norm(v) for v in known_values}
    mask = ~df[column].astype(str).str.strip().str.casefold().isin(known)
    return df[mask]


def _sum_pnl_columns(df: pd.DataFrame | None) -> dict:
    if df is None or df.empty:
        return {col: 0.0 for col in PNL_REPORT_COLUMNS}
    out = {}
    for col in PNL_REPORT_COLUMNS:
        if col in df.columns:
            values = pd.to_numeric(df[col], errors="coerce")
            total = values.sum(skipna=True)
            out[col] = None if pd.isna(total) else float(total)
    return out


def _order_summary(orders_df: pd.DataFrame | None) -> dict:
    if orders_df is None or orders_df.empty:
        return {"order_count": 0}
    summary = {"order_count": len(orders_df)}

    if "transaction_type" in orders_df.columns:
        counts = orders_df["transaction_type"].astype(str).str.upper().value_counts().to_dict()
        summary["buy_count"] = int(counts.get("BUY", 0))
        summary["sell_count"] = int(counts.get("SELL", 0))

    if "status" in orders_df.columns:
        summary["completed_count"] = int((orders_df["status"].astype(str).str.upper() == "COMPLETE").sum())

    if {"transaction_type", "filled_quantity", "average_price"} <= set(orders_df.columns):
        filled_value = pd.to_numeric(orders_df["filled_quantity"], errors="coerce") * pd.to_numeric(
            orders_df["average_price"], errors="coerce"
        )
        txn = orders_df["transaction_type"].astype(str).str.upper()
        buy_value = filled_value[txn == "BUY"].sum(skipna=True)
        sell_value = filled_value[txn == "SELL"].sum(skipna=True)
        summary["buy_value"] = None if pd.isna(buy_value) else float(buy_value)
        summary["sell_value"] = None if pd.isna(sell_value) else float(sell_value)

    return summary


def build_logic_wise_pnl(
    account_id: str,
    broker: str,
    date_str: str,
    daily_report_sw_df: pd.DataFrame | None,
    orders_df: pd.DataFrame | None,
    positions_df: pd.DataFrame | None,
    holdings_df: pd.DataFrame | None,
    logics: list[dict],
) -> dict:
    """Build the per-logic PnL/order breakdown for one account+date."""
    account_logics = [logic for logic in logics if account_id in (logic.get("account_ids") or [])]
    known_ids = {logic["logic_id"] for logic in account_logics}

    results = []
    for logic in account_logics:
        logic_id = logic["logic_id"]
        pnl_slice = _slice_by_column(daily_report_sw_df, "strategy", logic_id)
        order_slice = _slice_by_column(orders_df, "tag", logic_id)
        results.append(
            {
                "logic_id": logic_id,
                "logic_name": logic.get("logic_name"),
                "description": logic.get("description", ""),
                "pnl": _sum_pnl_columns(pnl_slice),
                "orders": _order_summary(order_slice),
                "pnl_by_symbol": _clean_records(pnl_slice),
            }
        )

    unassigned_pnl = _unassigned_by_column(daily_report_sw_df, "strategy", known_ids)
    unassigned_orders = _unassigned_by_column(orders_df, "tag", known_ids)

    return {
        "account_id": account_id,
        "broker": broker,
        "date": date_str,
        "data_available": {
            "daily_report_sw": daily_report_sw_df is not None,
            "orders": orders_df is not None,
            "positions": positions_df is not None,
            "holdings": holdings_df is not None,
        },
        "logics": results,
        "unassigned": {
            "pnl": _sum_pnl_columns(unassigned_pnl),
            "orders": _order_summary(unassigned_orders),
            "pnl_by_symbol": _clean_records(unassigned_pnl),
        },
        "positions": _clean_records(positions_df),
        "holdings": _clean_records(holdings_df),
    }


# ---------------------------------------------------------------------------
# Date-range PnL for one logic — diffs two daily_report_sw snapshots.
#
# Confirmed against real data: realized_pnl/unrealized_pnl/total_pnl in
# daily_report_sw are CUMULATIVE per symbol (they hold flat across days with
# no activity, and jump only when a trade or price move happens), not a
# daily figure. Period PnL for [from_date, to_date], both inclusive:
#     realized   = to_date realized - baseline realized
#     unrealized = to_date unrealized (open exposure as of to_date, not a delta)
#     total      = realized + unrealized
# where the baseline is the latest snapshot strictly BEFORE from_date, so
# anything realized on from_date itself is counted. opening_quantity == 0 in the to_date snapshot means the
# symbol carries no open position as of that date — i.e. fully squared off
# (verified: when a position closes, unrealized_pnl drops to 0 and the drop
# gets absorbed into realized_pnl in the same snapshot).
# ---------------------------------------------------------------------------

_RANGE_NUMERIC_COLUMNS = (
    "opening_quantity",
    "avg_buy_price",
    "avg_sell_price",
    "realized_pnl",
    "unrealized_pnl",
    "total_pnl",
    "current_deployed_position",
    "portfolio_percentage",
    "last_price",
)


def _prep_snapshot(df: pd.DataFrame | None, logic_id: str) -> pd.DataFrame:
    """Slice one daily_report_sw snapshot down to one logic's symbol rows."""
    sliced = _slice_by_column(df, "strategy", logic_id)
    columns = ["tradingsymbol"] + [c for c in _RANGE_NUMERIC_COLUMNS]
    if sliced is None or sliced.empty:
        return pd.DataFrame(columns=columns)
    keep = ["tradingsymbol"] + [c for c in _RANGE_NUMERIC_COLUMNS if c in sliced.columns]
    return sliced[keep].copy()


def build_logic_pnl_range(
    account_id: str,
    logic_id: str,
    logic_name: str,
    broker: str,
    from_date: str,
    to_date: str,
    baseline_date: str | None,
    from_report_df: pd.DataFrame | None,
    to_report_df: pd.DataFrame | None,
) -> dict:
    """
    Period PnL for one logic. from_report_df is the baseline snapshot (the
    latest one before from_date, dated baseline_date) — None when no earlier
    report exists, in which case realized counts from inception.
    """
    from_prepped = _prep_snapshot(from_report_df, logic_id)
    to_prepped = _prep_snapshot(to_report_df, logic_id)

    merged = pd.merge(
        from_prepped, to_prepped, on="tradingsymbol", how="outer", suffixes=("_from", "_to"), indicator=True
    )

    present_in_from = merged["_merge"].isin(["left_only", "both"])
    present_in_to = merged["_merge"].isin(["right_only", "both"])
    merged = merged.drop(columns=["_merge"])

    for col in _RANGE_NUMERIC_COLUMNS:
        for suffix in ("_from", "_to"):
            key = f"{col}{suffix}"
            if key in merged.columns:
                merged[key] = pd.to_numeric(merged[key], errors="coerce").fillna(0.0)

    for col in ("realized_pnl", "unrealized_pnl", "total_pnl"):
        merged[f"{col}_change"] = merged.get(f"{col}_to", 0.0) - merged.get(f"{col}_from", 0.0)

    # No position left as of the to_date snapshot = squared off. A symbol
    # missing from the to_date report entirely also carries opening_quantity 0
    # (filled above), so it's treated the same way.
    squared_off = merged.get("opening_quantity_to", 0.0) == 0.0

    by_symbol = []
    for i in range(len(merged)):
        row = merged.iloc[i]
        by_symbol.append(
            {
                "tradingsymbol": row["tradingsymbol"],
                "present_in_from_report": bool(present_in_from.iloc[i]),
                "present_in_to_report": bool(present_in_to.iloc[i]),
                "realized_pnl_from": float(row.get("realized_pnl_from", 0.0)),
                "realized_pnl_to": float(row.get("realized_pnl_to", 0.0)),
                "realized_pnl_change": float(row["realized_pnl_change"]),
                "unrealized_pnl_from": float(row.get("unrealized_pnl_from", 0.0)),
                "unrealized_pnl_to": float(row.get("unrealized_pnl_to", 0.0)),
                "unrealized_pnl_change": float(row["unrealized_pnl_change"]),
                "total_pnl_from": float(row.get("total_pnl_from", 0.0)),
                "total_pnl_to": float(row.get("total_pnl_to", 0.0)),
                "total_pnl_change": float(row["total_pnl_change"]),
                "opening_quantity_to": float(row.get("opening_quantity_to", 0.0)),
                "current_deployed_position_to": float(row.get("current_deployed_position_to", 0.0)),
                "portfolio_percentage_to": float(row.get("portfolio_percentage_to", 0.0)),
                "squared_off": bool(squared_off.iloc[i]),
            }
        )

    realized = float(merged["realized_pnl_change"].sum()) if len(merged) else 0.0
    unrealized = float(merged["unrealized_pnl_to"].sum()) if len(merged) else 0.0
    period_pnl = {
        "realized_pnl": realized,
        "unrealized_pnl": unrealized,
        "total_pnl": realized + unrealized,
    }

    return {
        "account_id": account_id,
        "logic_id": logic_id,
        "logic_name": logic_name,
        "broker": broker,
        "from_date": from_date,
        "to_date": to_date,
        "baseline_date": baseline_date,
        "data_available": {
            "baseline_report": from_report_df is not None,
            "to_date_report": to_report_df is not None,
        },
        "period_pnl": period_pnl,
        "symbol_count": len(by_symbol),
        "squared_off_symbols": [s["tradingsymbol"] for s in by_symbol if s["squared_off"]],
        "by_symbol": by_symbol,
    }
