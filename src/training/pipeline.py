"""One isolated pod per run. Input snapshots are published by the data owner."""

import boto3, os, json, subprocess, sys
from datetime import date
from pathlib import Path
from botocore.exceptions import ClientError


def main():
    s3 = boto3.client(
        "s3", endpoint_url="https://storage.yandexcloud.net", region_name="ru-central1"
    )
    bucket = os.environ["BUCKET"]
    day = os.environ["RUN_DAY"]
    for name in ["reference.csv", "current.csv", "credit.csv"]:
        s3.download_file(bucket, "inputs/" + name, "data/" + name)

    def run(script):
        subprocess.run([sys.executable, "-m", script], check=True)

    def upload(path, key):
        s3.upload_file(str(path), bucket, key)

    run("src.monitoring.drift")
    for p in Path("reports").glob("drift.*"):
        upload(p, "monitor/" + day + "/" + p.name)
    import hashlib

    digest = hashlib.sha256(Path("data/credit.csv").read_bytes()).hexdigest()
    try:
        previous = s3.get_object(Bucket=bucket, Key="candidates/latest.json")[
            "Body"
        ].read()
        changed = json.loads(previous)["data_sha256"] != digest
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "NoSuchKey":
            raise
        changed = True
    if (
        changed
        or date.fromisoformat(day).weekday() == 0
        or json.load(open("reports/drift.json"))["retrain"]
        or os.getenv("FORCE", "").lower() == "true"
    ):
        run("src.training.train")
        run("src.evaluation.validate")
        meta = json.load(open("models/manifest.json"))
        prefix = "candidates/" + day + "/" + meta["versions"]["a"] + "/"
        for p in list(Path("models").glob("*.onnx")) + [
            Path("reports/quality.json"),
            Path("models/manifest.json"),
        ]:
            upload(p, prefix + p.name)
        s3.put_object(
            Bucket=bucket,
            Key="candidates/latest.json",
            Body=json.dumps(dict(meta, prefix=prefix)).encode(),
        )
        print("Validated candidate", prefix)


if __name__ == "__main__":
    main()
