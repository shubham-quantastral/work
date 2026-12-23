"""
Closed Trades / Holding Period reconstruction.

Builds a lot-level closed-trade ledger for one account + logic (strategy)
over a date range, by FIFO-matching BUY/SELL orders per tradingsymbol.
Both reports on the frontend (Closed Trades, Average Holding Period) are
views over the same `closed_trades` list this module produces.

A position that was already open before `from_date` has no order history
in the fetched window, so its entry is seeded from the daily_report_sw
snapshot AT from_date (opening_quantity / avg_buy_price / avg_sell_price —
see services/pnl_service.py for why those columns are trustworthy). Such
seeded lots carry entry_date_estimated=True and use from_date as a stand-in
entry date, since the real entry date is unknown from a snapshot alone —
holding_days for these trades is a lower bound, not exact.

Only orders with status == COMPLETE count, and only orders whose `tag`
matches logic_id (case/space-insensitive) are attributed to this logic —
same convention as pnl_service's tag-based order slicing.
"""

from collections import defaultdict

import pandas as pd


def _norm(value) -> str:
    return str(value).strip().casefold()


def _to_num(value, default: float = 0.0) -> float:
    v = pd.to_numeric(value, errors="coerce")
    return default if pd.isna(v) else float(v)


def _seed_positions(opening_df: pd.DataFrame | None, logic_id: str, from_date: str) -> dict:
    """{tradingsymbol: {'long': [lot,...], 'short': [lot,...]}} seeded from
    the daily_report_sw opening_quantity snapshot at from_date."""
    positions = defaultdict(lambda: {"long": [], "short": []})
    if opening_df is None or opening_df.empty or "strategy" not in opening_df.columns:
        return positions

    seed_date = pd.to_datetime(from_date, format="%Y%m%d").strftime("%Y-%m-%d")
    mask = opening_df["strategy"].astype(str).str.strip().str.casefold() == _norm(logic_id)
    for _, row in opening_df[mask].iterrows():
        symbol = row.get("tradingsymbol")
        qty = _to_num(row.get("opening_quantity"))
        if not symbol or qty == 0:
            continue
        if qty > 0:
            price = _to_num(row.get("avg_buy_price"))
            positions[symbol]["long"].append({"qty": qty, "price": price, "date": seed_date, "estimated": True})
        else:
            price = _to_num(row.get("avg_sell_price"))
            positions[symbol]["short"].append({"qty": abs(qty), "price": price, "date": seed_date, "estimated": True})
    return positions


def _match(queue: list, incoming_qty: float, incoming_price: float, incoming_date: str, symbol: str, exit_direction: str):
    """FIFO-consume `queue` (opposite-direction open lots) against one order. Mutates queue in place."""
    closed = []
    remaining = incoming_qty
    while remaining > 1e-9 and queue:
        lot = queue[0]
        matched = min(remaining, lot["qty"])
        closed.append(
            {
                "tradingsymbol": symbol,
                "direction": exit_direction,
                "quantity": matched,
                "entry_date": lot["date"],
                "entry_price": round(lot["price"], 4),
                "exit_date": incoming_date,
                "exit_price": round(incoming_price, 4),
                "entry_date_estimated": lot["estimated"],
            }
        )
        lot["qty"] -= matched
        remaining -= matched
        if lot["qty"] <= 1e-9:
            queue.pop(0)
    return closed, remaining


def build_closed_trades(
    account_id: str,
    logic_id: str,
    logic_name: str,
    broker: str,
    from_date: str,
    to_date: str,
    orders_df: pd.DataFrame | None,
    opening_report_df: pd.DataFrame | None,
) -> dict:
    """Reconstruct closed trades for one account+logic over [from_date, to_date]."""
    positions = _seed_positions(opening_report_df, logic_id, from_date)
    closed_trades: list[dict] = []
    from_date_fmt = pd.to_datetime(from_date, format="%Y%m%d").strftime("%Y-%m-%d")

    required_cols = {"status", "tag", "tradingsymbol", "transaction_type"}
    if orders_df is not None and not orders_df.empty and required_cols <= set(orders_df.columns):
        df = orders_df.copy()
        df = df[df["status"].astype(str).str.upper() == "COMPLETE"]
        df = df[df["tag"].astype(str).str.strip().str.casefold() == _norm(logic_id)]

        qty_col = df["filled_quantity"] if "filled_quantity" in df.columns else df.get("quantity", 0)
        df = df.assign(_qty=qty_col.apply(_to_num))
        df = df[df["_qty"] > 0]
        df = df.assign(_ts=pd.to_datetime(df.get("order_timestamp"), errors="coerce"))
        df = df.sort_values("_ts", kind="stable")

        for _, row in df.iterrows():
            symbol = row.get("tradingsymbol")
            if not symbol:
                continue
            qty = row["_qty"]
            price = _to_num(row.get("average_price"))
            ts = row["_ts"]
            date_str = ts.strftime("%Y-%m-%d") if pd.notna(ts) else from_date_fmt
            txn = str(row.get("transaction_type", "")).strip().upper()

            pos = positions[symbol]
            if txn == "BUY":
                closed, remaining = _match(pos["short"], qty, price, date_str, symbol, "SHORT")
                closed_trades.extend(closed)
                if remaining > 1e-9:
                    pos["long"].append({"qty": remaining, "price": price, "date": date_str, "estimated": False})
            elif txn == "SELL":
                closed, remaining = _match(pos["long"], qty, price, date_str, symbol, "LONG")
                closed_trades.extend(closed)
                if remaining > 1e-9:
                    pos["short"].append({"qty": remaining, "price": price, "date": date_str, "estimated": False})

    for trade in closed_trades:
        entry_dt = pd.to_datetime(trade["entry_date"], errors="coerce")
        exit_dt = pd.to_datetime(trade["exit_date"], errors="coerce")
        if pd.notna(entry_dt) and pd.notna(exit_dt):
            trade["holding_days"] = max((exit_dt - entry_dt).days, 0)
        else:
            trade["holding_days"] = None
        if trade["direction"] == "LONG":
            trade["gross_pnl"] = round((trade["exit_price"] - trade["entry_price"]) * trade["quantity"], 2)
        else:
            trade["gross_pnl"] = round((trade["entry_price"] - trade["exit_price"]) * trade["quantity"], 2)

    closed_trades.sort(key=lambda t: (t["exit_date"], t["tradingsymbol"]))

    days = [t["holding_days"] for t in closed_trades if t["holding_days"] is not None]
    summary = {"count": len(closed_trades)}
    if days:
        s = pd.Series(days, dtype="float64")
        weights = pd.Series(
            [t["quantity"] for t in closed_trades if t["holding_days"] is not None], dtype="float64"
        )
        summary["average_holding_days"] = round(float(s.mean()), 2)
        summary["median_holding_days"] = round(float(s.median()), 2)
        summary["min_holding_days"] = int(s.min())
        summary["max_holding_days"] = int(s.max())
        summary["quantity_weighted_avg_holding_days"] = (
            round(float((s * weights).sum() / weights.sum()), 2) if weights.sum() else None
        )
    else:
        summary.update(
            {
                "average_holding_days": None,
                "median_holding_days": None,
                "min_holding_days": None,
                "max_holding_days": None,
                "quantity_weighted_avg_holding_days": None,
            }
        )

    open_positions = [
        {
            "tradingsymbol": symbol,
            "direction": "LONG",
            "quantity": lot["qty"],
            "entry_date": lot["date"],
            "entry_price": round(lot["price"], 4),
            "entry_date_estimated": lot["estimated"],
        }
        for symbol, pos in positions.items()
        for lot in pos["long"]
        if lot["qty"] > 1e-9
    ] + [
        {
            "tradingsymbol": symbol,
            "direction": "SHORT",
            "quantity": lot["qty"],
            "entry_date": lot["date"],
            "entry_price": round(lot["price"], 4),
            "entry_date_estimated": lot["estimated"],
        }
        for symbol, pos in positions.items()
        for lot in pos["short"]
        if lot["qty"] > 1e-9
    ]

    return {
        "account_id": account_id,
        "logic_id": logic_id,
        "logic_name": logic_name,
        "broker": broker,
        "from_date": from_date,
        "to_date": to_date,
        "data_available": {
            "orders": orders_df is not None,
            "opening_report": opening_report_df is not None,
        },
        "closed_trades": closed_trades,
        "holding_period_summary": summary,
        "open_positions": open_positions,
    }
