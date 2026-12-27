"""Evaluate two disjoint mature cohorts, grouped by model hash."""

import os, json
from pathlib import Path
import numpy as np
import pandas as pd
from evidently.report import Report
from evidently.metrics import DatasetDriftMetric
from sklearn.metrics import roc_auc_score, f1_score
from prometheus_client import CollectorRegistry, Gauge, push_to_gateway
from src.data.schema import FEATURES


def evaluate(ref, cur):
    report = Report(metrics=[DatasetDriftMetric()])
    report.run(reference_data=ref[FEATURES], current_data=cur[FEATURES])
    report.save_html("reports/drift.html")
    share = report.as_dict()["metrics"][0]["result"]["share_of_drifted_columns"]
    results = {"share": share, "retrain": share >= 0.3, "arms": {}}
    registry = CollectorRegistry()
    Gauge("credit_drift_share", "Fraction drifting", registry=registry).set(share)
    metrics = {
        k: Gauge("credit_" + k, k, ["arm"], registry=registry)
        for k in ["auc", "f1", "concept_gap", "auc_drop", "f1_drop"]
    }
    for arm in ["a", "b"]:
        a, b = [d.loc[d.arm == arm].dropna(subset=["default"]) for d in (ref, cur)]
        if min(len(a), len(b)) < 200 or any(d.default.nunique() != 2 for d in [a, b]):
            raise ValueError(f"Insufficient mature labels for {arm}")
        if pd.concat([a, b]).version.nunique() != 1:
            raise ValueError("Compare the same model version")

        def score(d):
            return roc_auc_score(d.default, d.probability), f1_score(
                d.default, d.probability >= 0.5
            )

        old, base = score(a)
        auc, f1 = score(b)

        def bins(d):
            return d.groupby(
                np.minimum((d.probability * 10).astype(int), 9)
            ).default.agg(["mean", "size"])

        pairs = bins(a).join(bins(b), lsuffix="_ref", rsuffix="_cur", how="inner")
        pairs = pairs.query("size_ref >= 30 and size_cur >= 30")
        if pairs.empty:
            raise ValueError("No comparable risk bins")
        gap = float(
            np.average(abs(pairs.mean_cur - pairs.mean_ref), weights=pairs.size_cur)
        )
        values = dict(
            auc=float(auc),
            f1=float(f1),
            auc_drop=float(old - auc),
            f1_drop=float(base - f1),
            concept_gap=gap,
        )
        results["arms"][arm] = values
        for k, v in values.items():
            metrics[k].labels(arm).set(v)
        results["retrain"] |= gap > 0.08 or old - auc > 0.03 or base - f1 > 0.05
    results["retrain"] = bool(results["retrain"])
    Path("reports/drift.json").write_text(json.dumps(results, indent=2))
    if os.getenv("PUSHGATEWAY"):
        push_to_gateway(
            os.environ["PUSHGATEWAY"], job="credit_drift", registry=registry
        )
    return results


if __name__ == "__main__":
    print(
        evaluate(*[pd.read_csv("data/" + p + ".csv") for p in ["reference", "current"]])
    )
