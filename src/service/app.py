import os, json, hashlib, hmac, time
from pathlib import Path
import numpy as np
import onnxruntime as rt
from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import BaseModel, Field, FiniteFloat
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST
from src.data.schema import FEATURES

app = FastAPI(title="Credit scoring lab")
key = os.environ["API_KEY"]
pct = int(os.getenv("B_PERCENT", "10"))
if not key or not 0 <= pct <= 100:
    raise ValueError("API_KEY / B_PERCENT")
meta = json.loads(Path("models/manifest.json").read_text())
if meta["features"] != FEATURES:
    raise ValueError("schema mismatch")
sessions = {}
opt = rt.SessionOptions()
opt.intra_op_num_threads = 1
opt.inter_op_num_threads = 1
for arm in ["a", "b"]:
    payload = Path(f"models/{arm}.onnx").read_bytes()
    if hashlib.sha256(payload).hexdigest() != meta["versions"][arm]:
        raise ValueError("model mismatch")
    sessions[arm] = rt.InferenceSession(
        payload, opt, providers=["CPUExecutionProvider"]
    )
    sessions[arm].run(None, {"x": np.zeros((1, len(FEATURES)), np.float32)})
requests = Counter("score_requests", "HTTP calls", ["status"])
latency = Histogram(
    "score_seconds",
    "Request latency",
    buckets=(0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2),
)
scores = Histogram(
    "score_probability",
    "Default probability",
    ["arm"],
    buckets=[i / 10 for i in range(11)],
)


class Request(BaseModel):
    subject: str = Field(min_length=1, max_length=96)
    features: dict[str, FiniteFloat]


@app.middleware("http")
async def stats(request, call_next):
    if request.url.path != "/predict":
        return await call_next(request)
    start = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        requests.labels(str(status)).inc()
        latency.observe(time.perf_counter() - start)
        print(json.dumps(dict(event="score", status=status)), flush=True)


@app.get("/health")
@app.get("/ready")
def health():
    return {"ready": len(sessions) == 2}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/predict")
def predict(body: Request, x_api_key: str = Header(default="")):
    if not hmac.compare_digest(x_api_key.encode(), key.encode()):
        raise HTTPException(401)
    if body.features.keys() != set(FEATURES) or any(
        abs(v) > 1e10 for v in body.features.values()
    ):
        raise HTTPException(422, "schema")
    arm = (
        "b"
        if int(hashlib.sha256(body.subject.encode()).hexdigest(), 16) % 100 < pct
        else "a"
    )
    x = np.array([[body.features[f] for f in FEATURES]], np.float32)
    p = float(sessions[arm].run(None, {"x": x})[0][0, 0])
    scores.labels(arm).observe(p)
    return dict(probability=p, arm=arm, version=meta["versions"][arm])
