"""
S3 Data Service — fetches financial data from the S3 data lake.

Handles:
  - S3 path construction from feature config
  - CSV fetching via boto3
  - Missing data detection (returns None instead of raising)
  - Multi-account fetching with processor pipeline
"""

import io
import logging

import boto3
import pandas as pd
from botocore.exceptions import ClientError
from django.conf import settings

from features.processors import filter_by_strategy, get_processor
from features.registry import get_feature

logger = logging.getLogger(__name__)


class DataNotAvailableError(Exception):
    """Raised when the requested data does not exist in S3."""

    pass


class S3DataService:
    """
    Stateless service for fetching financial data from the S3 data lake.
    Uses IAM role credentials (attached to the EC2 instance).
    """

    def __init__(self):
        # AWS_ACCESS_KEY_ID/AWS_SECRET_ACCESS_KEY are only set in local dev
        # (.env); when unset, boto3 falls back to its default credential
        # chain (EC2 instance role in production).
        self.s3 = boto3.client(
            "s3",
            region_name=settings.S3_REGION,
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
        )
        self.bucket = settings.S3_BUCKET

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def get_broker(account_id: str) -> str:
        """Detect broker from account ID prefix."""
        return "dhan" if account_id.startswith("11") else "zerodha"

    def _build_s3_key(
        self, feature_config: dict, account_id: str, date_str: str, broker: str | None = None
    ) -> str:
        """Construct the full S3 object key for a given feature + account + date."""
        broker = broker or self.get_broker(account_id)
        file_path = feature_config["file_pattern"].format(
            broker=broker, account=account_id, date=date_str
        )

        if feature_config["s3_source"] == "reports":
            prefix = settings.S3_REPORTS_PREFIX
        else:
            prefix = settings.S3_RAW_PREFIX

        return f"{prefix}{file_path}"

    def fetch_raw_for_account(
        self, feature_key: str, account_id: str, date_str: str, broker: str, index_col: int | None = None
    ) -> pd.DataFrame | None:
        """
        Fetch a single feature's CSV for one account, using an explicitly
        supplied broker (e.g. resolved from the Account Holders DB) instead
        of the account-id-prefix heuristic. Pass index_col=0 for files whose
        unnamed first column holds row labels (e.g. balance).
        """
        feature_config = get_feature(feature_key)
        if not feature_config:
            raise ValueError(f"Unknown feature: {feature_key}")
        s3_key = self._build_s3_key(feature_config, account_id, date_str, broker=broker)
        logger.info("Fetching: s3://%s/%s", self.bucket, s3_key)
        return self.fetch_csv(s3_key, index_col=index_col)

    def fetch_allocation(self, logic_id: str) -> pd.DataFrame | None:
        """
        Fetch the current-allocation history CSV for one logic from
        s3://<bucket>/<S3_ALLOCATION_PREFIX>{logic_id}/current_allocation.csv
        (columns: id, strategy, allocation, date — one row per allocation
        change). Returns None if the object does not exist.
        """
        s3_key = f"{settings.S3_ALLOCATION_PREFIX}{logic_id}/current_allocation.csv"
        logger.info("Fetching: s3://%s/%s", self.bucket, s3_key)
        return self.fetch_csv(s3_key)

    def fetch_orders_range(
        self, account_id: str, broker: str, from_date: str, to_date: str
    ) -> pd.DataFrame | None:
        """
        Fetch and concatenate the raw 'orders' CSV for one account across
        every calendar day in [from_date, to_date] (both YYYYMMDD).

        Days with no S3 object (holidays, weekends, no trading activity)
        are silently skipped. Returns None if no day in the range had data.
        """
        from datetime import datetime, timedelta

        start = datetime.strptime(from_date, "%Y%m%d")
        end = datetime.strptime(to_date, "%Y%m%d")

        frames: list[pd.DataFrame] = []
        day = start
        while day <= end:
            date_str = day.strftime("%Y%m%d")
            df = self.fetch_raw_for_account("orders", account_id, date_str, broker)
            if df is not None and not df.empty:
                frames.append(df)
            day += timedelta(days=1)

        if not frames:
            return None
        return pd.concat(frames, ignore_index=True)

    # ------------------------------------------------------------------
    # Core fetch
    # ------------------------------------------------------------------
    def fetch_csv(self, s3_key: str, index_col: int | None = None) -> pd.DataFrame | None:
        """
        Fetch a CSV file from S3 and return as a DataFrame.
        Returns None if the file does not exist.
        """
        try:
            response = self.s3.get_object(Bucket=self.bucket, Key=s3_key)
            body = response["Body"].read()
            df = pd.read_csv(io.BytesIO(body), index_col=index_col)

            # Drop the auto-index column if present
            if "Unnamed: 0" in df.columns:
                df.drop(columns=["Unnamed: 0"], inplace=True)

            return df

        except ClientError as e:
            error_code = e.response["Error"]["Code"]
            if error_code in ("NoSuchKey", "404"):
                logger.info("S3 key not found: %s", s3_key)
                return None
            logger.error("S3 error fetching %s: %s", s3_key, e)
            raise

        except Exception as e:
            logger.error("Unexpected error fetching %s: %s", s3_key, e)
            raise

    # ------------------------------------------------------------------
    # High-level API
    # ------------------------------------------------------------------
    def fetch_feature_data(
        self,
        feature_key: str,
        account_ids: list[str],
        date_str: str,
        strategy: str | None = None,
        aggregate: bool = False,
    ) -> dict:
        """
        Fetch data for a feature across one or more accounts.

        Returns a dict:
          {
            "feature": "pnl_detailed",
            "date": "20260130",
            "accounts_requested": ["LI7971"],
            "accounts_available": ["LI7971"],
            "accounts_missing": [],
            "data": [ ... ]   # list of dicts (DataFrame rows)
          }
        """
        feature_config = get_feature(feature_key)
        if not feature_config:
            raise ValueError(f"Unknown feature: {feature_key}")

        # Fetch data for each account
        account_data: list[tuple[str, pd.DataFrame]] = []
        accounts_missing: list[str] = []

        for account_id in account_ids:
            s3_key = self._build_s3_key(feature_config, account_id, date_str)
            logger.info("Fetching: s3://%s/%s", self.bucket, s3_key)

            df = self.fetch_csv(s3_key)
            if df is not None and not df.empty:
                account_data.append((account_id, df))
            else:
                accounts_missing.append(account_id)

        # If no data at all, return empty result with message
        if not account_data:
            return {
                "feature": feature_key,
                "label": feature_config["label"],
                "date": date_str,
                "accounts_requested": account_ids,
                "accounts_available": [],
                "accounts_missing": accounts_missing,
                "data": None,
                "message": "Data not available for the requested date/accounts",
            }

        # Process data through the feature's processor
        processor = get_processor(feature_config["processor"])
        result_df = processor(
            account_data,
            aggregate=aggregate,
            aggregation_columns=feature_config.get("aggregation_columns", []),
        )

        # Optional strategy filter
        if strategy:
            result_df = filter_by_strategy(result_df, strategy)

        import numpy as np
        # Convert to JSON-safe format
        # Replace NaN/inf with None for clean JSON
        result_df.replace([np.inf, -np.inf], np.nan, inplace=True)
        result_df = result_df.astype(object).where(pd.notnull(result_df), None)

        return {
            "feature": feature_key,
            "label": feature_config["label"],
            "date": date_str,
            "accounts_requested": account_ids,
            "accounts_available": [aid for aid, _ in account_data],
            "accounts_missing": accounts_missing,
            "record_count": len(result_df),
            "data": result_df.to_dict(orient="records"),
        }
