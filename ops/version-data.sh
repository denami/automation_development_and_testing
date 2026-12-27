#!/usr/bin/env bash
set -euo pipefail
: "${BUCKET:?Set BUCKET}"
test -d .dvc || dvc init
dvc remote add -f -d yc "s3://$BUCKET/dvc"
dvc remote modify yc endpointurl https://storage.yandexcloud.net
dvc remote modify yc region ru-central1
dvc add data/credit.csv
dvc push data/credit.csv.dvc
