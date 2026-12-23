# main.py — Calculate indicators and export to Excel

import os
import pandas as pd

import config
from indicators import IndicatorEngine


def main():
    print("=" * 60)
    print("  NIFTY 50 — Indicator Calculator")
    print("  Indicators: Acceleration, Efficiency Ratio,")
    print("  Polynomial Regression (21 MA), Angles (3/16/21 MA)")
    print("=" * 60)

    csv_path = "nifty_1min_data.csv"

    if os.path.exists(csv_path):
        print(f"\nLoading cached data from {csv_path}...")
        df = pd.read_csv(csv_path)
        df["timestamp"] = pd.to_datetime(df["timestamp"]).dt.tz_localize(None)
    else:
        print("\nNo cached data found. Fetching from Angel One...")
        from data_fetcher import fetch_all_data
        df = fetch_all_data()

    print(f"Data loaded: {len(df)} candles")
    print(f"Date range: {df['timestamp'].iloc[0]} to {df['timestamp'].iloc[-1]}")
    print(f"Trading days: {df['timestamp'].dt.date.nunique()}")

    # ── Calculate Indicators ──
    engine = IndicatorEngine()
    rows = []

    for i, row in df.iterrows():
        close = row["close"]
        ind = engine.update(close)

        rows.append({
            "timestamp": row["timestamp"],
            "open": row["open"],
            "high": row["high"],
            "low": row["low"],
            "close": close,
            "volume": row["volume"],
            "acceleration": ind["acceleration"],
            "smooth_acc": ind["smooth_acc"],
            "ma_3": ind["ma_3"],
            "ma_16": ind["ma_16"],
            "ma_21": ind["ma_21"],
            "angle_ma_3": ind["angle_ma_3"],
            "angle_ma_16": ind["angle_ma_16"],
            "angle_ma_21": ind["angle_ma_21"],
            "poly21_a": ind["poly21_a"],
            "poly21_r2": ind["poly21_r2"],
            "poly21_shape": ind["poly21_shape"],
            "poly21_vertex_height": ind["poly21_vertex_height"],
            "poly21_base_width": ind["poly21_base_width"],
            "poly16_a": ind["poly16_a"],
            "poly16_r2": ind["poly16_r2"],
            "poly16_shape": ind["poly16_shape"],
            "poly16_vertex_height": ind["poly16_vertex_height"],
            "poly16_base_width": ind["poly16_base_width"],
            "ma_spread": ind["ma_spread"],
            "spread_roc": ind["spread_roc"],
            "ma_cross": ind["ma_cross"],
            "cumulative_momentum": ind["cumulative_momentum"],
            "efficiency": ind["efficiency"],
        })

        if (i + 1) % 5000 == 0:
            print(f"  Processed {i + 1}/{len(df)} candles...")

    result_df = pd.DataFrame(rows)

    output_path = config.OUTPUT_EXCEL
    print(f"\nWriting to {output_path}...")

    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        result_df.to_excel(writer, sheet_name="Indicators", index=False)

        ws = writer.sheets["Indicators"]
        for col_idx, col in enumerate(result_df.columns, 1):
            max_len = max(len(str(col)), result_df[col].astype(str).str.len().max())
            ws.column_dimensions[ws.cell(row=1, column=col_idx).column_letter].width = min(max_len + 2, 25)

    print(f"Done! {len(result_df)} rows written to {output_path}")


if __name__ == "__main__":
    main()
