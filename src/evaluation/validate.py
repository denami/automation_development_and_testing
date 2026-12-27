import joblib, json, onnx, hashlib
import numpy as np
from src.runtime import session
from pathlib import Path
from sklearn.metrics import roc_auc_score, f1_score, recall_score


if __name__ == "__main__":
    d = np.load("data/test.npz")
    x, y = d["x"], d["y"]
    results = {}
    for arm in ["a", "b", "a_int8"]:
        path = Path(f"models/{arm}.onnx")
        assert (
            hashlib.sha256(path.read_bytes()).hexdigest()
            == json.load(open("models/manifest.json"))["versions"][arm]
        )
        onnx.checker.check_model(str(path))
        net = joblib.load(f"models/{arm[0]}.joblib")
        ref = net.predict_proba(x)[:, 1]
        s = session(arm)
        pred = np.concatenate(
            [s.run(None, {"x": batch})[0].ravel() for batch in np.array_split(x, 47)]
        )
        assert np.isfinite(pred).all() and pred.min() >= 0 and pred.max() <= 1
        if arm != "a_int8":
            np.testing.assert_allclose(pred, ref, rtol=0, atol=1e-5)
        for key, p in [(arm[0] + "_native", ref), (arm, pred)]:
            results[key] = dict(
                bytes=path.stat().st_size
                if key == arm
                else Path(f"models/{arm[0]}.joblib").stat().st_size,
                auc=float(roc_auc_score(y, p)),
                f1=float(f1_score(y, p >= 0.5)),
                recall=float(recall_score(y, p >= 0.5)),
                max_error=float(abs(p - ref).max()),
                mae=float(abs(p - ref).mean()),
                flips=int(((p >= 0.5) != (ref >= 0.5)).sum()),
            )
    print(json.dumps(results, indent=2))
    Path("reports/quality.json").write_text(json.dumps(results, indent=2))
    assert results["a"]["auc"] >= 0.70 and results["a"]["f1"] >= 0.4
    assert (
        results["a_int8"]["auc"] >= results["a"]["auc"] - 0.01
        and results["a_int8"]["mae"] < 0.02
    )
