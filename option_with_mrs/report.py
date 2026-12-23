import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from config import OUTPUT_CSV

REPORT_FILE = "mrs_ma_report.png"


def generate_report():
    df = pd.read_csv(OUTPUT_CSV, parse_dates=["date"])
    df = df.dropna(subset=["mrs_5ma_20ma", "mrs_5ma_50ma"])

    fig, ax = plt.subplots(figsize=(18, 6))

    ax.plot(df["date"], df["mrs_5ma_20ma"], label="MRS 5MA → 20MA", color="#2196F3", linewidth=1.2)
    ax.plot(df["date"], df["mrs_5ma_50ma"], label="MRS 5MA → 50MA", color="#FF5722", linewidth=1.2)

    ax.axhline(60, color="gray", linestyle="--", linewidth=0.8, alpha=0.6, label="Delta Neutral Upper (60)")
    ax.axhline(40, color="gray", linestyle="--", linewidth=0.8, alpha=0.6, label="Delta Neutral Lower (40)")
    ax.axhspan(40, 60, alpha=0.05, color="green", label="Delta Neutral Zone")

    ax.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    plt.xticks(rotation=45)

    ax.set_title("MRS 5MA → 20MA  vs  MRS 5MA → 50MA", fontsize=14, fontweight="bold")
    ax.set_ylabel("MRS Value")
    ax.set_xlabel("Date")
    ax.legend(loc="upper right")
    ax.grid(True, alpha=0.3)

    plt.tight_layout()
    plt.savefig(REPORT_FILE, dpi=150)
    plt.close()
    print(f"Report saved → {REPORT_FILE}")
