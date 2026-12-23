import pandas as pd
import numpy as np
from config import BANKBEES_CSV, MIDCAP_CSV, NIFTYBEES_CSV, EXPIRY_CSV


def load_mrs_data() -> pd.DataFrame:
    bankbees  = pd.read_csv(BANKBEES_CSV,  parse_dates=["date"])[["date", "mrs"]].rename(columns={"mrs": "bankbees_mrs"})
    midcap    = pd.read_csv(MIDCAP_CSV,    parse_dates=["date"])[["date", "mrs"]].rename(columns={"mrs": "midcap_mrs"})
    niftybees = pd.read_csv(NIFTYBEES_CSV, parse_dates=["date"])[["date", "mrs"]].rename(columns={"mrs": "niftybees_mrs"})

    df = bankbees.merge(midcap, on="date", how="inner").merge(niftybees, on="date", how="inner")
    df["avg_mrs"] = df[["bankbees_mrs", "midcap_mrs", "niftybees_mrs"]].mean(axis=1)
    return df


def load_expiry_dates() -> np.ndarray:
    expiry_df = pd.read_csv(EXPIRY_CSV)
    expiry_col = expiry_df.columns[0]
    expiry_dates = pd.to_datetime(expiry_df[expiry_col], format="%Y%m%d").dt.date.values
    return np.sort(expiry_dates)


def compute_dte(df: pd.DataFrame, expiry_dates: np.ndarray) -> pd.DataFrame:
    df = df.copy()
    row_dates = df["date"].dt.date.values

    def next_expiry(d):
        idx = np.searchsorted(expiry_dates, d, side="left")
        # if exactly on expiry, take that day; else next
        if idx < len(expiry_dates) and expiry_dates[idx] == d:
            return expiry_dates[idx]
        if idx < len(expiry_dates):
            return expiry_dates[idx]
        return None

    next_expiries = [next_expiry(d) for d in row_dates]
    df["next_expiry"] = next_expiries
    df["dte"] = [
        (exp - d).days if exp is not None else np.nan
        for exp, d in zip(next_expiries, row_dates)
    ]
    return df


def prepare_data() -> pd.DataFrame:
    df = load_mrs_data()
    expiry_dates = load_expiry_dates()
    df = compute_dte(df, expiry_dates)
    return df
