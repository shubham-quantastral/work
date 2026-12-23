import pandas as pd
from config import CORE_SCORE_CSV, ENTRY_RANK_CSV, FINAL_SCORE_CSV, HOURLY_TIMESTAMPS


def run_final_score_calculations():
    # rows=stock, cols=dates (date-only)
    core_score = pd.read_csv(CORE_SCORE_CSV, index_col="stock")
    # rows=stock, cols="YYYY-MM-DD HH:MM" (all 7 hourly timestamps)
    entry_rank = pd.read_csv(ENTRY_RANK_CSV, index_col="stock")

    # Build Final_Score at every hourly timestamp:
    # For each "YYYY-MM-DD HH:MM" column in entry_rank,
    # multiply by the Core_Score of the same date
    common_stocks = core_score.index.intersection(entry_rank.index)

    final_frames = {}
    for col in entry_rank.columns:
        date_part = col.rsplit(" ", 1)[0]
        if date_part in core_score.columns:
            final_frames[col] = (
                core_score.loc[common_stocks, date_part]
                * entry_rank.loc[common_stocks, col]
            )

    final_score = pd.DataFrame(final_frames)
    final_score.index.name = "stock"

    final_score.to_csv(FINAL_SCORE_CSV)
    print(f"Saved {FINAL_SCORE_CSV} — {len(final_score)} stocks, {len(final_score.columns)} timestamps")
