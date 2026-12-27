"""Synthetic cohort shift for pipeline testing only."""

import numpy as np, pandas as pd, json
from src.data.schema import FEATURES
from src.runtime import session
from src.monitoring.drift import evaluate


def main():
    d = np.load("data/test.npz")
    cohorts = []
    for i in range(2):
        ix = np.arange(i, len(d["x"]), 2)
        frame = pd.DataFrame(d["x"][ix], columns=FEATURES)
        frame["default"] = d["y"][ix]
        if i:
            frame.loc[:, FEATURES[-7:]] += 100000
            frame.loc[::4, "default"] = 1 - frame.loc[::4, "default"]
        frame["arm"] = np.where(frame.index % 2, "a", "b")
        for arm in ["a", "b"]:
            mask = frame.arm == arm
            frame.loc[mask, "version"] = json.load(open("models/manifest.json"))[
                "versions"
            ][arm]
            frame.loc[mask, "probability"] = (
                session(arm)
                .run(None, {"x": frame.loc[mask, FEATURES].to_numpy("float32")})[0]
                .ravel()
            )
        cohorts.append(frame)
    result = evaluate(*cohorts)
    print(result)
    assert result["retrain"]


if __name__ == "__main__":
    main()
