import os
import warnings

import pandas as pd
from dotenv import load_dotenv

import config
from dataset import load_dataset, universe_tag
from s3_utils import export_to_s3_csv, get_s3_client, split_s3_uri

warnings.filterwarnings("ignore")


def build_rs_score_file() -> pd.DataFrame:
    dataset = load_dataset()

    result = dataset.rs.T
    result.index.name = "stock"
    result.columns = [d.strftime("%Y-%m-%d") for d in result.columns]
    result = result.reset_index().sort_values("stock").reset_index(drop=True)

    return result


def save_rs_score_file(df: pd.DataFrame) -> None:
    filename = f"rs_score_{universe_tag()}.csv"

    if config.SAVE_FILE_LOCALLY:
        os.makedirs(config.LOCAL_OUTPUT_FOLDER, exist_ok=True)
        local_path = os.path.join(config.LOCAL_OUTPUT_FOLDER, filename)
        df.to_csv(local_path, index=False)
        print(f"[main] Saved locally: {local_path}")

    s3_client = get_s3_client()
    bucket, prefix = split_s3_uri(config.S3_PATH_TO_SAVE)
    key = f"{prefix.rstrip('/')}/{filename}"
    export_to_s3_csv(s3_client, bucket, df, key)


def main():
    load_dotenv()
    result = build_rs_score_file()
    print(f"[main] RS (vol-adjusted 63d momentum) file built: {result.shape[0]} stocks x {result.shape[1] - 1} dates")
    save_rs_score_file(result)
    print("[main] Done.")


if __name__ == "__main__":
    main()
