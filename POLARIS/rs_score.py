import pandas as pd


def _build_value_pivot(constituent_ohlc: pd.DataFrame, index_dates: pd.DatetimeIndex, value_col: str) -> pd.DataFrame:
    pivot = constituent_ohlc.pivot(index="date", columns="symbol", values=value_col)
    return pivot.reindex(index_dates)


def build_close_pivot(constituent_ohlc: pd.DataFrame, index_dates: pd.DatetimeIndex) -> pd.DataFrame:
    """date x symbol close pivot, aligned to the index's trading calendar."""
    return _build_value_pivot(constituent_ohlc, index_dates, "close")


def build_volume_pivot(constituent_ohlc: pd.DataFrame, index_dates: pd.DatetimeIndex) -> pd.DataFrame:
    """date x symbol volume pivot, aligned to the index's trading calendar."""
    return _build_value_pivot(constituent_ohlc, index_dates, "volume")
