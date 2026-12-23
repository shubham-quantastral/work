"""
Download Nifty index constituents and build a unified CSV with:
  Stock | Symbol | Sector | Market Cap Bucket
"""

import requests
import pandas as pd
import time
import io

BASE_URL = "https://www.niftyindices.com/IndexConstituent/"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Referer": "https://www.niftyindices.com/",
}

# --- Market cap index CSVs ---
MARKET_CAP_FILES = {
    "ind_niftylargemidcap250list.csv": "LargeMidcap250",
    "ind_niftymidcap100list.csv": "Midcap100",
    "ind_niftysmallcap250list.csv": "Smallcap250",
}

# --- Sector index CSVs ---
# --- Sector index CSVs: filename -> (sector_label, sector_index_symbol) ---
SECTOR_FILES = {
    "ind_niftybanklist.csv": ("Banking", "BANKBEES"),
    "ind_niftyitlist.csv": ("IT", "ITBEES"),
    "ind_niftyfmcglist.csv": ("FMCG", "FMCGIETF"),
    "ind_niftypharmalist.csv": ("Pharma", "PHARMABEES"),
    "ind_niftymetallist.csv": ("Metal", "METAL"),
    "ind_niftyautolist.csv": ("Auto", "AUTOBEES"),
    "ind_niftypsubanklist.csv": ("PSU Bank", "PSUBANK"),
    "ind_niftyhealthcarelist.csv": ("Healthcare", "HEALTHIETF"),
    "ind_niftyfinancelist.csv": ("Financial Services", "FINIETF"),
    "ind_niftymedialist.csv": ("Media", "NIFTY MEDIA"),
    "ind_niftyrealtylist.csv": ("Realty", "NIFTY REALTY"),
    "ind_nifty_privatebanklist.csv": ("Private Bank", "NIFTY PVT BANK"),
    "ind_niftyconsumerdurableslist.csv": ("Consumer Durables", "NIFTY CONSR DURBL"),
    "ind_niftyoilgaslist.csv": ("Oil & Gas", "NIFTY OIL AND GAS"),
    "ind_niftyfinancialservices25-50list.csv": ("Financial Services 25/50", "NIFTY FINSRV 25 50"),
    "ind_niftyfinancialservicesexbank_list.csv": ("Financial Services Ex-Bank", "NIFTY FIN SRV EX BANK"),
    "ind_niftymidsmallfinancailservice_list.csv": ("MidSmall Financial Services", "NIFTY MIDSML FIN SER"),
    "ind_niftymidsmallhealthcare_list.csv": ("MidSmall Healthcare", "NIFTY MIDSML HLTHCR"),
    "ind_niftymidsmallitAndtelecom_list.csv": ("MidSmall IT & Telecom", "NIFTY MIDSML IT TELCM"),
    "ind_niftyenergylist.csv": ("Power", "NIFTY ENERGY"),
    "ind_niftyCapitalMarkets_list.csv": ("Capital Goods", "NIFTY CAPITAL MKT"),
    "ind_niftyinfralist.csv": ("Construction", "NIFTY INFRA"),
    "ind_niftyservicelist.csv": ("Consumer Services", "NIFTY SERV SECTOR"),
    "ind_niftyChemicals_list.csv": ("Chemicals", "NIFTY CHEMICALS"),
}

# --- Total market universe ---
TOTAL_MARKET_FILE = "ind_niftytotalmarket_list.csv"


def download_csv(filename: str) -> pd.DataFrame:
    """Download a constituent CSV and return as DataFrame."""
    url = BASE_URL + filename
    print(f"  Downloading {filename} ... ", end="", flush=True)
    resp = requests.get(url, headers=HEADERS, timeout=30)
    resp.raise_for_status()
    df = pd.read_csv(io.StringIO(resp.text))
    # Normalize column names
    df.columns = df.columns.str.strip()
    print(f"{len(df)} stocks")
    return df


def main():
    # 1. Download total market universe
    print("\n=== Total Market Universe ===")
    total_market = download_csv(TOTAL_MARKET_FILE)
    time.sleep(1)

    # 2. Download market cap indices
    print("\n=== Market Cap Indices ===")
    cap_dfs = {}
    for fname, label in MARKET_CAP_FILES.items():
        cap_dfs[label] = download_csv(fname)
        time.sleep(0.5)

    # 3. Download sector indices
    print("\n=== Sector Indices ===")
    sector_dfs = {}
    sector_symbols = {}  # sector_label -> index_symbol
    for fname, (label, index_symbol) in SECTOR_FILES.items():
        sector_dfs[label] = download_csv(fname)
        sector_symbols[label] = index_symbol
        time.sleep(0.5)

    # 4. Build symbol -> market cap bucket mapping
    largemidcap_symbols = set(cap_dfs["LargeMidcap250"]["Symbol"].str.strip())
    midcap_symbols = set(cap_dfs["Midcap100"]["Symbol"].str.strip())
    smallcap_symbols = set(cap_dfs["Smallcap250"]["Symbol"].str.strip())

    def get_cap_bucket(symbol: str) -> str:
        s = symbol.strip()
        if s in largemidcap_symbols and s not in midcap_symbols:
            return "Large"
        elif s in midcap_symbols:
            return "Mid"
        elif s in smallcap_symbols:
            return "Small"
        else:
            # Not in any of the 3 cap indices — likely micro cap
            return ""

    # 5. Build symbol -> sector mapping, index name, and index symbol mapping
    symbol_to_sector = {}
    symbol_to_index_name = {}
    symbol_to_index_symbol = {}
    for sector_name, sdf in sector_dfs.items():
        for sym in sdf["Symbol"].str.strip():
            # A stock can appear in multiple sector indices; first match wins
            if sym not in symbol_to_sector:
                symbol_to_sector[sym] = sector_name
                symbol_to_index_name[sym] = f"Nifty {sector_name}"
                symbol_to_index_symbol[sym] = sector_symbols[sector_name]

    # 6. Build final DataFrame from total market
    result = total_market[["Company Name", "Symbol", "Industry"]].copy()
    result.columns = ["Stock", "Symbol", "Industry"]
    result["Stock"] = result["Stock"].str.strip()
    result["Symbol"] = result["Symbol"].str.strip()
    result["Industry"] = result["Industry"].str.strip()

    # Assign sector: prefer sector-index membership, fallback to Industry column
    result["Sector"] = result.apply(
        lambda row: symbol_to_sector.get(row["Symbol"], row["Industry"]), axis=1
    )
    result["Index Name"] = result["Symbol"].map(symbol_to_index_name).fillna("")
    result["Sector Index Symbol"] = result["Symbol"].map(symbol_to_index_symbol).fillna("")
    result["Market Cap Bucket"] = result["Symbol"].apply(get_cap_bucket)

    # Sort by market cap bucket then sector
    cap_order = {"Large": 0, "Mid": 1, "Small": 2, "": 3}
    result["_cap_sort"] = result["Market Cap Bucket"].map(cap_order)
    result = result.sort_values(["_cap_sort", "Sector", "Stock"]).drop(columns=["_cap_sort"])

    # 7. Save
    output_file = "nifty_stock_universe.csv"
    result.to_csv(output_file, index=False)

    # Print summary
    print(f"\n=== Summary ===")
    print(f"Total stocks: {len(result)}")
    print(f"\nBy Market Cap Bucket:")
    print(result["Market Cap Bucket"].value_counts().to_string())
    print(f"\nBy Sector (top 15):")
    print(result["Sector"].value_counts().head(15).to_string())
    print(f"\nSaved to {output_file}")


if __name__ == "__main__":
    main()
