from pathlib import Path
import hashlib, json
import pandas as pd
import pytest
from src.data.prepare import normalize
from src.data.schema import FEATURES


def test_kaggle_schema():
    row = dict.fromkeys(FEATURES, 0.0)
    row.update({"ID": 23, "default.payment.next.month": 1})
    result = normalize(pd.DataFrame([row]))
    assert list(result) == FEATURES + ["default"]
    assert result.iloc[0]["default"] == 1


@pytest.mark.parametrize("value", [None, 0.1, 2])
def test_bad_target(value):
    row = dict.fromkeys(FEATURES, 0)
    with pytest.raises(ValueError):
        normalize(pd.DataFrame([dict(row, default=value)]))


def test_data_matches_training_snapshot():
    path = Path("data/credit.csv")
    if not path.exists():
        pytest.skip("Prepare the training snapshot first")
    assert (
        hashlib.sha256(path.read_bytes()).hexdigest()
        == json.loads(Path("models/manifest.json").read_text())["data_sha256"]
    )
