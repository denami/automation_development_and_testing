import hashlib, json, numpy as np, pandas as pd
from pathlib import Path
from sklearn.model_selection import train_test_split
from src.data.schema import FEATURES


def main():
    p = Path("data/credit.csv")
    assert (
        hashlib.sha256(p.read_bytes()).hexdigest()
        == json.load(open("models/manifest.json"))["data_sha256"]
    )
    df = pd.read_csv(p)
    _, te = train_test_split(df, test_size=0.2, stratify=df.default, random_state=42)
    np.savez(
        "data/test.npz", x=te[FEATURES].to_numpy("float32"), y=te.default.to_numpy()
    )


if __name__ == "__main__":
    main()
