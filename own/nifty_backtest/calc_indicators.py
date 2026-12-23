# calc_indicators.py — Calculate all indicators and export to Excel (no backtest)

import os
import numpy as np
import pandas as pd
import config
from indicators import IndicatorEngine


def main():
    csv_path = "nifty_1min_data.csv"

    if not os.path.exists(csv_path):
        print(f"Data file not found: {csv_path}")
        print("Run main.py first to fetch data.")
        return

    print("Loading data...")
    df = pd.read_csv(csv_path)
    df["timestamp"] = pd.to_datetime(df["timestamp"]).dt.tz_localize(None)
    print(f"Loaded {len(df)} candles ({df['timestamp'].iloc[0]} to {df['timestamp'].iloc[-1]})")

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
            "poly_a": ind["poly_a"],
            "poly_r2": ind["poly_r2"],
            "poly_shape": ind["poly_shape"],
            "efficiency": ind["efficiency"],
        })

        if (i + 1) % 5000 == 0:
            print(f"  Processed {i + 1}/{len(df)} candles...")

    result_df = pd.DataFrame(rows)

    output_path = "indicators_output.xlsx"
    print(f"\nWriting to {output_path}...")

    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        result_df.to_excel(writer, sheet_name="Indicators", index=False)

        ws = writer.sheets["Indicators"]
        for col_idx, col in enumerate(result_df.columns, 1):
            max_len = max(len(str(col)), result_df[col].astype(str).str.len().max())
            ws.column_dimensions[ws.cell(row=1, column=col_idx).column_letter].width = min(max_len + 2, 25)

    print(f"Done! {len(result_df)} rows written to {output_path}")
    print(f"\nColumns: {list(result_df.columns)}")


if __name__ == "__main__":
    main()
