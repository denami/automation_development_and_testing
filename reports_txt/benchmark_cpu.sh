#!/usr/bin/env bash
# Запуск из корня проекта в Bash. Нужны docker и jq.
set -euo pipefail
export LC_ALL=C
image=credit-tools:1.0.0
for f in data/test.npz models/{a.joblib,a.onnx,a_int8.onnx}; do
  [[ -s "$f" ]] || { echo "Не найден $f. Проверьте каталог проекта." >&2; exit 1; }
done
command -v jq >/dev/null
mkdir -p reports
out=$(mktemp -d "$PWD/reports/cpu-profiles-XXXXXXXX")
echo "Результаты в $out"
docker info --format '{{.OperatingSystem}} {{.KernelVersion}} CPUs={{.NCPU}} RAM_bytes={{.MemTotal}}' > "$out/host.txt"
docker image inspect "$image" --format '{{.Id}}' >> "$out/host.txt"
lscpu >> "$out/host.txt" || cat /proc/cpuinfo >> "$out/host.txt"
free -h >> "$out/host.txt"
sha256sum data/test.npz models/{a.joblib,a.onnx,a_int8.onnx} > "$out/sha256.txt"
cpus=(0.5 1 2)
for round in 1 2 3; do
  for i in 0 1 2; do
    cpu=${cpus[$(((round-1+i)%3))]}
    dest="$out/cpu-${cpu}-run-$round"
    mkdir "$dest"
    echo "Серия $round/3, CPU $cpu, RAM 1 GiB"
    if ! docker run --rm --cpus="$cpu" --memory=1g --memory-swap=1g \
      --user "$(id -u):$(id -g)" -e HOME=/tmp \
      -e OPENBLAS_NUM_THREADS=1 -e OMP_NUM_THREADS=1 -e INSTANCE="wsl2-cpu-$cpu" \
      -v "$PWD/data:/app/data:ro" -v "$PWD/models:/app/models:ro" \
      -v "$dest:/app/reports" "$image" python -m src.evaluation.benchmark \
      >"$dest/stdout.log" 2>"$dest/stderr.log"; then
      cat "$dest/stderr.log" >&2
      exit 1
    fi
    jq -e '.device=="cpu" and (.rows|length)==18 and ([.rows[]|[.model,.batch,.workers]]|unique|length)==18' "$dest/cpu.json" >/dev/null
    jq --argjson cpu "$cpu" --argjson run "$round" '.rows[] + {cpu:$cpu,run:$run}' "$dest/cpu.json" >> "$out/results.jsonstream"
  done
done
jq -s '
  def med: sort | .[1];
  group_by([.cpu,.model,.batch,.workers]) | map(
    if length != 3 then error("Expected three repetitions") else
    (.[0] | {cpu,model,batch,workers}) +
    {p50_us:(map(.p50_us)|med),p95_us:(map(.p95_us)|med),rows_sec:(map(.rows_sec)|med)} end
  ) | if length==54 then . else error("Expected 54 groups") end
' "$out/results.jsonstream" > "$out/summary.json"
jq -r '(["CPU","model","batch","workers","p50_us","p95_us","rows_sec"], (.[] | [.cpu,.model,.batch,.workers,.p50_us,.p95_us,.rows_sec])) | @csv' "$out/summary.json" > "$out/summary.csv"
echo "Медианы трёх прогонов для batch=1 и workers=1"
awk -F, 'NR==1 || ($3==1 && $4==1)' "$out/summary.csv"
echo "Все профили в $out/summary.csv"
