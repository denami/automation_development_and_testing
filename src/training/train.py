import os, json, hashlib, joblib
from pathlib import Path
import numpy as np
import pandas as pd
import onnx
from onnx import helper as h, numpy_helper as nh, TensorProto as T
from onnxruntime.quantization import quantize_dynamic, QuantType
from sklearn.neural_network import MLPClassifier
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from src.data.schema import FEATURES


def export(model, path):
    scale, net = model.steps[0][1], model.steps[1][1]
    nodes, params = [], []

    def const(name, values):
        params.append(nh.from_array(values.astype("float32"), name))
        return name

    def op(kind, out, *args):
        nodes.append(h.make_node(kind, list(args), [out]))
        return out

    x = op("Sub", "centered", "x", const("mean", scale.mean_))
    x = op("Div", "scaled", x, const("std", scale.scale_))
    for i, (w, b) in enumerate(zip(net.coefs_, net.intercepts_)):
        x = op("MatMul", f"m{i}", x, const(f"w{i}", w))
        x = op("Add", f"z{i}", x, const(f"b{i}", b))
        x = (
            op("Sigmoid", "p", x)
            if i == len(net.coefs_) - 1
            else op("Relu", f"r{i}", x)
        )
    graph = h.make_graph(
        nodes,
        "scoring",
        [h.make_tensor_value_info("x", T.FLOAT, [None, len(FEATURES)])],
        [h.make_tensor_value_info("p", T.FLOAT, [None, 1])],
        params,
    )
    m = h.make_model(graph, opset_imports=[h.make_opsetid("", 17)], ir_version=9)
    onnx.checker.check_model(m)
    onnx.save(m, path)


if __name__ == "__main__":
    source = Path(os.getenv("DATA", "data/credit.csv"))
    df = pd.read_csv(source)
    X = df[FEATURES].to_numpy("float32")
    y = df.default.to_numpy()
    if not np.isfinite(X).all() or set(y) != {0, 1}:
        raise ValueError("Expected finite features and binary labels")
    tr, te = train_test_split(
        np.arange(len(y)), test_size=0.2, stratify=y, random_state=42
    )
    out = Path("models")
    out.mkdir(exist_ok=True)
    np.savez("data/test.npz", x=X[te], y=y[te])
    for arm, shape, seed in [("a", (128, 64), 42), ("b", (64, 32), 43)]:
        net = make_pipeline(
            StandardScaler(),
            MLPClassifier(
                shape,
                early_stopping=True,
                random_state=seed,
                max_iter=100,
                batch_size=256,
                n_iter_no_change=8,
            ),
        )
        net.fit(X[tr], y[tr])
        joblib.dump(net, out / f"{arm}.joblib")
        export(net, out / f"{arm}.onnx")
    quantize_dynamic(
        "models/a.onnx",
        "models/a_int8.onnx",
        per_channel=True,
        weight_type=QuantType.QInt8,
    )
    meta = dict(
        features=FEATURES,
        train=len(tr),
        test=len(te),
        data_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        versions={
            p.stem: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in out.glob("*.onnx")
        },
    )
    (out / "manifest.json").write_text(json.dumps(meta, indent=2))
