import time, os, json, joblib, sys
import numpy as np
from concurrent.futures import ThreadPoolExecutor
from src.runtime import session
from pathlib import Path


def main():
    gpu = "--gpu" in sys.argv
    if gpu:
        import onnxruntime

        onnxruntime.preload_dlls(directory="")
    device = "gpu" if gpu else "cpu"
    x = np.load("data/test.npz")["x"]
    rows = []
    for name in ["a"] if gpu else ["native", "a", "a_int8"]:
        if name == "native":
            m = joblib.load("models/a.joblib")
            run = lambda batch: m.predict_proba(batch)[:, 1]
        else:
            s = session(name, gpu=gpu)
            run = lambda batch: s.run(None, {"x": batch})[0].ravel()
        for n in (1, 32, 256):
            for workers in (1, 4):
                for _ in range(40):
                    run(x[:n])

                def measure(i):
                    j = i * n % (len(x) - n)
                    start = time.perf_counter_ns()
                    run(x[j : j + n])
                    return (time.perf_counter_ns() - start) / 1000

                with ThreadPoolExecutor(workers) as pool:
                    start = time.perf_counter()
                    times = list(pool.map(measure, range(2000)))
                    sec = time.perf_counter() - start
                rows.append(
                    dict(
                        model=name,
                        batch=n,
                        workers=workers,
                        p50_us=round(float(np.median(times)), 2),
                        p95_us=round(float(np.percentile(times, 95)), 2),
                        rows_sec=round(len(times) * n / sec),
                    )
                )
        if gpu:
            trace = Path(s.end_profiling())
            if not any(
                e.get("args", {}).get("provider") == "CUDAExecutionProvider"
                and e["args"].get("op_name")
                in ["MatMul", "Gemm", "FusedGemm", "FusedMatMul"]
                for e in json.loads(trace.read_text())
            ):
                raise RuntimeError("No CUDA matrix operations")
            trace.unlink()
    report = dict(instance=os.getenv("INSTANCE", "local"), device=device, rows=rows)
    Path(f"reports/{device}.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report))


if __name__ == "__main__":
    main()
