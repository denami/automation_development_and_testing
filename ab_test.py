import json
import subprocess
import http.client
import time
from collections import Counter
from pathlib import Path

TOTAL = 1000

api_key = subprocess.check_output(
    ["docker", "compose", "exec", "-T",
     "backend", "printenv", "API_KEY"],
    text=True
).strip()

payload = json.loads(Path("example.json").read_text())
manifest = json.loads(Path("models/manifest.json").read_text())

headers = {
    "Content-Type": "application/json",
    "X-API-Key": api_key
}

conn = http.client.HTTPConnection(
    "127.0.0.1", 18080, timeout=10
)

counts = Counter()
versions = {}
errors = 0

start = time.perf_counter()

for i in range(TOTAL):
    payload["subject"] = f"client-{i}"

    conn.request(
        "POST",
        "/predict",
        body=json.dumps(payload),
        headers=headers
    )

    response = conn.getresponse()
    body = response.read()

    if response.status != 200:
        errors += 1
        if errors <= 3:
            print(response.status, body.decode())
        continue

    result = json.loads(body)
    arm = result["arm"]

    assert arm in ("a", "b")
    assert result["version"] == manifest["versions"][arm]
    assert 0 <= result["probability"] <= 1

    counts[arm] += 1
    versions[arm] = result["version"]

    if (i + 1) % 100 == 0:
        print(f"Processed: {i + 1}/{TOTAL}")

conn.close()

elapsed = time.perf_counter() - start

report = {
    "total_requests": TOTAL,
    "successful_requests": sum(counts.values()),
    "errors": errors,
    "model_a": counts["a"],
    "model_b": counts["b"],
    "model_a_percent": round(counts["a"] / TOTAL * 100, 2),
    "model_b_percent": round(counts["b"] / TOTAL * 100, 2),
    "duration_sec": round(elapsed, 3),
    "requests_per_sec": round(TOTAL / elapsed, 2),
    "versions": versions
}

Path("reports").mkdir(exist_ok=True)

Path("reports/ab_test.json").write_text(
    json.dumps(report, indent=2)
)

print(json.dumps(report, indent=2))

if errors or not counts["a"] or not counts["b"]:
    raise SystemExit(1)
