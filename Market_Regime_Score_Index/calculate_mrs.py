import pandas as pd
from config import (
    DAILY_BREADTH, HOURLY_BREADTH, MRS_OUTPUT, START_DATE,
    W_HBP, W_HBMP, W_HBAP, W_HTSP,
    W_DBP, W_DBMP, W_DBAP, W_DTSP,
    W_DRS, W_HRS,
)


def _portfolio_action(mrs: float) -> str:
    if mrs > 75:
        return "Bull | Equity 100% | Pullback Longs: Allowed | Breakout: Aggressive | Spreads: No | Shorts: No"
    elif mrs > 55:
        return "Moderate Bull | Equity 70% | Breakout: Reduced | Pullback: Preferred | Call Spread: YES | Shorts: No"
    elif mrs > 35:
        return "Neutral | Equity 30-50% | Cash: Increased | Call Spread: YES | Put Spread: YES | Relative Shorts: YES"
    else:
        return "Bear | Equity 0-20% | Call Spread: YES | Put Spread: YES | Directional Shorts: YES"


def calculate_mrs(
    daily_breadth_path: str = DAILY_BREADTH,
    hourly_breadth_path: str = HOURLY_BREADTH,
    output_path: str = MRS_OUTPUT,
) -> pd.DataFrame:
    """
    Two-layer MRS calculation on hourly timeframe:

      HRS = 0.35·HBP  + 0.30·HBMP + 0.15·HBAP + 0.20·HTSP   (hourly composite)
      DRS = 0.35·DBP  + 0.25·BMP  + 0.15·BAP  + 0.25·TSP    (daily composite)
      MRS = 0.60·DRS  + 0.40·HRS

    Daily values are forward-filled onto every hourly bar.
    """
    # --- Load inputs ---
    daily = pd.read_csv(daily_breadth_path, parse_dates=["date"])
    daily["date"] = daily["date"].dt.normalize()
    daily = daily.set_index("date").sort_index()

    hourly = pd.read_csv(hourly_breadth_path, parse_dates=["date"])
    hourly["date"] = pd.to_datetime(hourly["date"], utc=False)
    hourly = hourly.sort_values("date").reset_index(drop=True)

    # Strip tz for filtering and join key
    hourly["_date"] = hourly["date"].dt.tz_localize(None).dt.normalize()

    # Filter to START_DATE
    start = pd.Timestamp(START_DATE)
    daily = daily[daily.index >= start]
    hourly = hourly[hourly["_date"] >= start]

    # --- Forward-fill daily percentiles onto hourly bars ---
    daily_cols = daily[["DBP", "BMP", "BAP", "TSP"]].copy()
    all_hourly_dates = hourly["_date"].drop_duplicates().sort_values()
    daily_ffilled = (
        daily_cols
        .reindex(daily_cols.index.union(all_hourly_dates))
        .ffill()
        .reindex(all_hourly_dates)
    )
    hourly = hourly.merge(
        daily_ffilled.reset_index().rename(columns={"date": "_date"}),
        on="_date", how="left",
    )

    # Drop rows where any required column is still NaN
    required = ["HBP", "HBMP", "HBAP", "HTSP", "DBP", "BMP", "BAP", "TSP"]
    hourly = hourly.dropna(subset=required).copy()

    # --- HRS: hourly composite ---
    hourly["HRS"] = (
        W_HBP  * hourly["HBP"]  +
        W_HBMP * hourly["HBMP"] +
        W_HBAP * hourly["HBAP"] +
        W_HTSP * hourly["HTSP"]
    ).round(2)

    # --- DRS: daily composite (same value for all bars within a day) ---
    hourly["DRS"] = (
        W_DBP  * hourly["DBP"] +
        W_DBMP * hourly["BMP"] +
        W_DBAP * hourly["BAP"] +
        W_DTSP * hourly["TSP"]
    ).round(2)

    # --- MRS: final composite ---
    hourly["mrs"] = (W_DRS * hourly["DRS"] + W_HRS * hourly["HRS"]).round(2)

    hourly["portfolio_action"] = hourly["mrs"].apply(_portfolio_action)

    result = hourly[["date", "HRS", "DRS", "mrs", "portfolio_action"]].reset_index(drop=True)

    result.to_csv(output_path, index=False)
    print(f"[calculate_mrs] Saved {output_path} ({len(result)} rows)")
    print(result.tail(7).to_string(index=False))

    return result


if __name__ == "__main__":
    calculate_mrs()
