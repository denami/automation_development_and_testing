from pathlib import Path
import hashlib, zipfile, urllib.request
import pandas as pd
from src.data.schema import FEATURES


def load_uci():
    p = Path("data")
    p.mkdir(exist_ok=True)
    z = p / "uci.zip"
    if not z.exists():
        urllib.request.urlretrieve(
            "https://archive.ics.uci.edu/static/public/350/default+of+credit+card+clients.zip",
            z,
        )
    if (
        hashlib.sha256(z.read_bytes()).hexdigest()
        != "56c885f84457f6680f8438f02bfcdac9579323d8a94465ee5f26e32baa727602"
    ):
        raise ValueError("Check UCI release")
    with zipfile.ZipFile(z) as f:
        df = pd.read_excel(f.open(f.namelist()[0]), header=1)
    return df.rename(columns={df.columns[-1]: "default"})


def normalize(df):
    df = df.rename(columns={"default.payment.next.month": "default"})
    selected = df[FEATURES + ["default"]].apply(pd.to_numeric, errors="raise")
    if selected.isna().any().any() or (selected % 1 != 0).any().any():
        raise ValueError("Expected complete integer-valued UCI fields")
    if not selected["default"].isin([0, 1]).all():
        raise ValueError("Invalid default")
    return selected.astype("int64")


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Prepare UCI or Kaggle credit records")
    parser.add_argument(
        "--kaggle", type=Path, help="UCI_Credit_Card.csv or its ZIP file"
    )
    args = parser.parse_args()
    df = pd.read_csv(args.kaggle) if args.kaggle else load_uci()
    Path("data").mkdir(exist_ok=True)
    normalize(df).to_csv("data/credit.csv", index=False, lineterminator="\n")


if __name__ == "__main__":
    main()
