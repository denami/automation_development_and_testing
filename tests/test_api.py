import os

os.environ["API_KEY"] = "test"
from fastapi.testclient import TestClient
from src.service.app import app, FEATURES

client = TestClient(app)
body = dict(subject="demo", features=dict.fromkeys(FEATURES, 0))


def call(b):
    return client.post("/predict", json=b, headers={"x-api-key": "test"})


def test_auth():
    assert client.post("/predict", json=body).status_code == 401


def test_schema():
    assert call(dict(body, features={})).status_code == 422


def test_sticky():
    r = call(body).json()
    assert 0 <= r["probability"] <= 1 and r == call(body).json()


def test_ready():
    assert client.get("/ready").json()["ready"]


def test_metrics():
    assert "score_requests" in client.get("/metrics").text
