"""
Data processors — transform raw DataFrames after fetching from S3.

Each function accepts a list of (account_id, DataFrame) tuples and returns
a single processed DataFrame ready for the API response.
"""

import pandas as pd


def passthrough(
    data: list[tuple[str, pd.DataFrame]],
    aggregate: bool = False,
    aggregation_columns: list[str] | None = None,
) -> pd.DataFrame:
    """
    Default processor. If aggregate=True and columns are specified,
    sum the numeric columns; otherwise concatenate with an account_id column.
    """
    if not data:
        return pd.DataFrame()

    if len(data) == 1:
        account_id, df = data[0]
        df = df.copy()
        if "account_id" not in df.columns:
            df.insert(0, "account_id", account_id)
        return df

    # Multiple accounts
    frames = []
    for account_id, df in data:
        df = df.copy()
        if "account_id" not in df.columns:
            df.insert(0, "account_id", account_id)
        frames.append(df)

    combined = pd.concat(frames, ignore_index=True)

    if aggregate and aggregation_columns:
        # Sum only the aggregation columns, keep other columns from first row
        agg_cols = [c for c in aggregation_columns if c in combined.columns]
        if agg_cols:
            numeric_result = combined[agg_cols].sum()
            result = pd.DataFrame([numeric_result])
            result.insert(0, "account_id", "COMBINED")
            return result

    return combined


def filter_by_strategy(df: pd.DataFrame, strategy: str) -> pd.DataFrame:
    """Filter a DataFrame to only rows matching the given strategy."""
    if "strategy" not in df.columns:
        return df
    return df[df["strategy"] == strategy].reset_index(drop=True)


# ---------------------------------------------------------------------------
# Processor lookup — maps processor name (from registry) to function
# ---------------------------------------------------------------------------
PROCESSORS = {
    "passthrough": passthrough,
}


def get_processor(name: str):
    """Return processor function by name. Defaults to passthrough."""
    return PROCESSORS.get(name, passthrough)
