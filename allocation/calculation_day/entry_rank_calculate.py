import os
import pandas as pd
from config import OUTPUT_DIR_1H, ENTRY_RANK_CSV, HOURLY_TIMESTAMPS


def run_entry_rank_calculations():
    stock_files = [f for f in os.listdir(OUTPUT_DIR_1H) if f.endswith(".csv")]
    if not stock_files:
        print("No stock CSVs found in", OUTPUT_DIR_1H)
        return

    print(f"Loading {len(stock_files)} stock files for entry ranking...")

    valid_times = [pd.Timestamp(t).time() for t in HOURLY_TIMESTAMPS]
    st_distance_dict = {}

    for fname in stock_files:
        symbol = fname.replace(".csv", "")
        df = pd.read_csv(os.path.join(OUTPUT_DIR_1H, fname), usecols=["date", "ST_Distance"])
        df["date"] = pd.to_datetime(df["date"])
        df = df[df["date"].dt.time.isin(valid_times)]
        df = df.drop_duplicates(subset="date", keep="last")
        df = df.set_index("date")
        st_distance_dict[symbol] = df["ST_Distance"]

    # rows=datetime, cols=stocks
    st_distance_df = pd.DataFrame(st_distance_dict).sort_index()
    print(f"Timestamps: {len(st_distance_df)}, Stocks: {len(st_distance_df.columns)}")

    # Entry_Rank = rank(-ST_Distance) → higher ST_Distance gets rank 1
    entry_rank = (-st_distance_df).rank(axis=1, ascending=True, method="min")

    # Transpose: rows=stocks, cols=datetime
    entry_rank_t = entry_rank.T
    entry_rank_t.index.name = "stock"
    # Format column names as "YYYY-MM-DD HH:MM"
    entry_rank_t.columns = [c.strftime("%Y-%m-%d %H:%M") for c in entry_rank_t.columns]

    entry_rank_t.to_csv(ENTRY_RANK_CSV)
    print(f"Saved {ENTRY_RANK_CSV}")
