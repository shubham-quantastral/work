"""Download daily ETF OHLCV (SOURCE_PATH) and 5-min bars (ETFs + breadth stocks) into ./data/."""
import io, os, sys
from concurrent.futures import ThreadPoolExecutor
import boto3, pandas as pd
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))
from config import SOURCE_PATH, DATA_FOLDER
from universe import ALL_ETFS

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, DATA_FOLDER)
BUCKET, P5 = "your-s3-bucket", "prod/nse/ohlcv/ohlcv_5min_parquet/"
s3 = boto3.client("s3")

def stocks():
    s = []
    for f in ["ind_nifty50list.csv", "ind_niftysmallcap250list.csv"]:
        s += pd.read_csv(os.path.join(DATA, f))["Symbol"].str.strip().tolist()
    return sorted(set(s))

def fetch(sym):
    out = os.path.join(DATA, "5min", f"{sym}.parquet")
    if os.path.exists(out):
        return sym, "cached"
    try:
        b = s3.get_object(Bucket=BUCKET, Key=f"{P5}{sym}.NSE.5min.parquet")["Body"].read()
    except s3.exceptions.NoSuchKey:
        return sym, "missing"
    df = pd.read_parquet(io.BytesIO(b), columns=["date", "open", "high", "low", "close", "volume"])
    df.to_parquet(out)
    return sym, "ok"

if __name__ == "__main__":
    os.makedirs(os.path.join(DATA, "5min"), exist_ok=True)
    daily = os.path.join(DATA, "ohlcv_etf_daily.parquet")
    if not os.path.exists(daily) or "--refresh" in sys.argv:
        pd.read_parquet(SOURCE_PATH).to_parquet(daily)
    syms = ALL_ETFS + stocks()
    with ThreadPoolExecutor(16) as ex:
        res = list(ex.map(fetch, syms))
    miss = [s for s, r in res if r == "missing"]
    print(f"{len(syms)} symbols, missing {len(miss)}: {miss}")
