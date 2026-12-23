import os

from dotenv import load_dotenv

load_dotenv()

import boto3

import backtest
import config
import report


def upload_output_to_s3():
    assert config.S3_PATH_TO_SAVE.startswith("s3://")
    bucket, prefix = config.S3_PATH_TO_SAVE[len("s3://"):].split("/", 1)
    session = boto3.session.Session(
        aws_access_key_id=config.AWS_ACCESS_KEY_ID,
        aws_secret_access_key=config.AWS_SECRET_ACCESS_KEY,
        region_name=config.AWS_REGION,
    )
    s3 = session.client("s3")
    for filename in (config.HOLDINGS_FILENAME, config.TRADE_LOG_FILENAME, config.REPORT_FILENAME):
        local_path = os.path.join(config.OUTPUT_DIR, filename)
        key = f"{prefix.rstrip('/')}/{filename}"
        s3.upload_file(local_path, bucket, key)
        print(f"[main] uploaded s3://{bucket}/{key}")


def main():
    os.makedirs(config.OUTPUT_DIR, exist_ok=True)

    print("[main] running backtest...")
    result = backtest.run()

    holdings_path = os.path.join(config.OUTPUT_DIR, config.HOLDINGS_FILENAME)
    trade_log_path = os.path.join(config.OUTPUT_DIR, config.TRADE_LOG_FILENAME)
    report_path = os.path.join(config.OUTPUT_DIR, config.REPORT_FILENAME)

    result["holdings_df"].to_csv(holdings_path, index=False)
    result["trade_log_df"].to_csv(trade_log_path, index=False)
    print(f"[main] wrote {holdings_path} ({len(result['holdings_df'])} positions)")
    print(f"[main] wrote {trade_log_path} ({len(result['trade_log_df'])} trades)")

    report.build_report(
        result["nav_df"], result["trade_log_df"], result["holdings_df"],
        result["as_of_date"], report_path,
    )
    print(f"[main] wrote {report_path}")

    final_nav = result["nav_df"]["nav"].iloc[-1]
    print(f"[main] final NAV as of {result['as_of_date'].date()}: {final_nav:,.2f} "
          f"(cash: {result['final_cash']:,.2f})")

    if config.UPLOAD_RESULTS_TO_S3:
        upload_output_to_s3()


if __name__ == "__main__":
    main()
