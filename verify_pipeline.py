from contextlib import chdir
import os, sys, json, hashlib, subprocess, tempfile
from pathlib import Path
from unittest.mock import patch, MagicMock

class Missing(Exception):
    response = {"Error": {"Code": "NoSuchKey"}}

sdk = MagicMock()
with patch.dict(sys.modules, {"boto3": sdk, "botocore": MagicMock(),
                              "botocore.exceptions": MagicMock(ClientError=Missing)}):
    from src.training import pipeline

def check(case, expected):
    s3 = MagicMock()
    sdk.client.return_value = s3
    day = "2026-12-28" if case == "monday" else "2026-12-29"
    os.environ.update(BUCKET="test", RUN_DAY=day, FORCE=str(case == "force"))
    for folder in ("data", "models", "reports"):
        Path(folder).mkdir()
    def download(bucket, key, dest):
        Path(dest).write_bytes(b"snapshot")
    s3.download_file.side_effect = download
    sha = hashlib.sha256(b"snapshot").hexdigest()
    if case == "first":
        s3.get_object.side_effect = Missing()
    else:
        prev = "old" if case == "changed" else sha
        s3.get_object.return_value["Body"].read.return_value = json.dumps({"data_sha256":prev})
    calls = []
    def run(cmd, check):
        assert check
        stage = cmd[-1].split(".")[-1]
        calls.append(stage)
        if stage == "drift":
            if case == "bad_input":
                raise subprocess.CalledProcessError(1, cmd)
            Path("reports/drift.json").write_text(json.dumps({"retrain":case in ("drift","bad_model")}))
            Path("reports/drift.html").touch()
        elif stage == "train":
            for name in ("a","b","a_int8"):
                Path("models", name + ".onnx").touch()
            Path("models/manifest.json").write_text('{"versions":{"a":"abc"}}')
        elif stage == "validate":
            if case == "bad_model":
                raise subprocess.CalledProcessError(1, cmd)
            Path("reports/quality.json").touch()
    failed = False
    with patch.object(pipeline.subprocess, "run", run):
        try:
            pipeline.main()
        except subprocess.CalledProcessError:
            failed = True
    assert failed == case.startswith("bad_")
    assert calls == (["drift","train","validate"] if expected or case=="bad_model" else ["drift"])
    assert s3.put_object.call_count == int(expected)
    keys = [c.args[2] for c in s3.upload_file.call_args_list]
    assert len(keys) == (0 if case=="bad_input" else 7 if expected else 2)
    if expected:
        put = s3.put_object.call_args.kwargs
        assert put["Key"] == "candidates/latest.json"
        assert json.loads(put["Body"])["prefix"] == f"candidates/{day}/abc/"
    print("PASS",case)

for case in ("first","changed","monday","drift","force","stable","bad_input","bad_model"):
    with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
        check(case, case not in ("stable","bad_input","bad_model"))
