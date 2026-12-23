from calculation import prepare_data
from calculate_strategy import calculate_strategy
from report import generate_report


def main():
    print("Step 1: Loading MRS data and computing DTE...")
    df = prepare_data()
    print(f"  Rows loaded : {len(df)}")
    print(f"  Date range  : {df['date'].min()} → {df['date'].max()}")
    print(f"  Avg MRS range: {df['avg_mrs'].min():.2f} – {df['avg_mrs'].max():.2f}\n")

    print("Step 2: Calculating delta neutral strategy...")
    result = calculate_strategy(df)

    active = result["delta_neutral_active"].sum()
    total  = len(result)
    print(f"\n  Delta neutral active : {active} / {total} rows ({active/total*100:.1f}%)")

    print("\nSample output:")
    print(result[["date", "avg_mrs", "mrs_5ma", "mrs_5ma_20ma", "mrs_5ma_50ma", "strategy"]].head(10).to_string(index=False))

    print("\nStep 3: Generating report chart...")
    generate_report()


if __name__ == "__main__":
    main()
