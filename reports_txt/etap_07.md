# Этап 7. Пайплайн переобучения и автоматизация

**Результат успешного обучения** — проверенный набор ONNX-моделей, отчёт о качестве и манифест с хешами. A

## 7.1. Локальная проверка на CPU

Для первого прогона достаточно уже собранного образа `credit-tools:1.0.0` и подготовленного на этапе 1 файла `data/credit.csv`. 

### Обучение и валидация в Docker

Выполните блок в Bash из корня проекта. Кандидат получает отдельный каталог. Исходный CSV подключается только для чтения. Скрипту обучения нужна возможность записать `data/test.npz`, поэтому внутри контейнера используется копия CSV.

```bash
mkdir -p reports
RUN_DIR="$(mktemp -d "$PWD/reports/retrain-XXXXXXXX")"
(
  set -euo pipefail
  test -s data/credit.csv
  mkdir "$RUN_DIR"/{data,models,reports}
  docker run --rm --network none \
    --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -e OPENBLAS_NUM_THREADS=1 -e OMP_NUM_THREADS=1 -e MKL_NUM_THREADS=1 \
    -v "$PWD/data/credit.csv:/input/credit.csv:ro" \
    -v "$RUN_DIR/data:/app/data" \
    -v "$RUN_DIR/models:/app/models" \
    -v "$RUN_DIR/reports:/app/reports" \
    credit-tools:1.0.0 sh -ec '
      cp /input/credit.csv data/credit.csv
      python -m src.training.train
      python -m src.evaluation.validate
    ' 2>&1 | tee "$RUN_DIR/run.log"
  jq -e '.a.auc >= 0.70 and .a.f1 >= 0.40 and
         .a_int8.auc >= (.a.auc - 0.01) and .a_int8.mae < 0.02' \
    "$RUN_DIR/reports/quality.json"
  jq '{train,test,data_sha256,versions}' "$RUN_DIR/models/manifest.json"
  jq '{a,b,a_int8}' "$RUN_DIR/reports/quality.json"
  printf 'Проверка пройдена. Каталог %s\n' "$RUN_DIR"
)
```

Файл quality.json записывается до финальных проверок, поэтому одного его наличия недостаточно. 
В run.log сохраняется вывод обучения и проверки. В каталоге data остаются копия снимка и тестовая выборка.

Сравните кандидата с исходной версией из репозитория в той же сессии.

```bash
jq -s '{
  same_data: (.[0].data_sha256 == .[1].data_sha256),
  same_a: (.[0].versions.a == .[1].versions.a),
  same_b: (.[0].versions.b == .[1].versions.b)
}' models/manifest.json "$RUN_DIR/models/manifest.json"
```

Различие хешей говорит об изменении содержимого файлов. Для оценки качества сравнивайте метрики на одной и той же контрольной выборке. При изменении снимка обучение заново делит данные, поэтому сравнение двух файлов quality.json может отражать изменение состава выборки.

### Проверка логики принятия решения

Поместите прилагаемый `verify_pipeline.py` в корень репозитория. Тест использует Python 3.12 из образа и импортирует исходный `src.training.pipeline` из рабочей копии.

```bash
docker run --rm -i --network none \
  --user "$(id -u):$(id -g)" -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$PWD/src:/app/src:ro" credit-tools:1.0.0 \
  python - < verify_pipeline.py
```

### Результаты переобучения

В контейнере `credit-tools:1.0.0` выполнены `src.training.train` и `src.evaluation.validate`. В каталоге `reports/retrain-mqCKGdRT/` созданы два файла joblib, три ONNX, манифест и отчёт о качестве. Обучение выполнено на 24 000 строках с 19 признаками, проверка — на 6 000 строках.

| Модель | Размер, байт | ROC AUC | F1 | Recall | Смены класса относительно исходной модели |
|---|---:|---:|---:|---:|---:|
| A, ONNX FP32 | 44 088 | 0,768082 | 0,453453 | 0,341372 | 0 |
| B, ONNX FP32 | 14 130 | 0,768377 | 0,452663 | 0,345893 | 0 |
| A, ONNX INT8 | 14 753 | 0,767587 | 0,453546 | 0,342125 | 12 |

Максимальная абсолютная ошибка FP32 относительно соответствующей исходной модели составила 9,83 × 10⁻⁷ для A и 2,09 × 10⁻⁷ для B при допуске 10⁻⁵. У A после квантизации ROC AUC снизился на 0,000496 при допуске 0,01. MAE составила 0,003507 при пороге 0,02. Размер файла уменьшился на 66,54 %. При этом максимальная ошибка INT8 достигла 0,12114, а при пороге 0,5 изменились 12 из 6 000 решений (0,20 %). Перед переводом трафика на INT8 стоит разобрать эти случаи.

**Воспроизводимость.** Сравнение манифестов вернуло `same_data=true`, `same_a=true` и `same_b=true`. На том же снимке получены совпадающие SHA-256 обеих FP32-моделей, которые использовались в A/B-тесте этапа 6. Дополнительная проверка командой cmp подтвердила побайтовое совпадение всех трёх ONNX-файлов с исходными, включая квантованную модель A. Результат относится к двум прогонам на одном снимке данных в данном окружении. Файлы joblib побайтово не сравнивались. Значения для повторного прогона приведены ниже.

| Объект | SHA-256 |
|---|---|
| credit.csv | `8287872ae167e0723bc5b2aec16015e0e8f76583b65de76065722526fd2f8702` |
| a.onnx | `01cb774f671c2ba8c006dfd8cc1145e787e520abbc46d333c83c9a4665f3db9c` |
| b.onnx | `a977a0d59f3af92b7b06641aae6445566160cdc1df45cca1383672caf7a96182` |
| a_int8.onnx | `cb7fb9e151dee03d46ec9307d4fd8d50025e4654de25e439b868d42ef676198e` |

Команда проверки из корня проекта.

```bash
for name in a.onnx b.onnx a_int8.onnx; do
  cmp "models/$name" "reports/retrain-mqCKGdRT/models/$name" &&
    echo "$name совпадает"
done
```

```text
a.onnx совпадает
b.onnx совпадает
a_int8.onnx совпадает
```

Оценка INT8 приведена для фактически полученного файла.

## 7.2. Устройство пайплайна

| Файл проекта | Ответственность |
|---|---|
| `dags/credit.py` | Расписание, параметры и создание pod через KubernetesPodOperator |
| `src/training/pipeline.py` | Обмен с Yandex Object Storage и выбор ветви выполнения |
| `src/monitoring/drift.py` | Сравнение двух периодов через Evidently и расчёт качества |
| `src/training/train.py` | Разделение данных, обучение A и B, экспорт ONNX и квантизация A |
| `src/evaluation/validate.py` | Проверка модели и формирование quality.json |

В Airflow определена **одна задача** `monitor_and_train`. Схема ниже показывает последовательность операций внутри её pod. Отдельных задач для каждой операции в интерфейсе Airflow нет.

```mermaid
flowchart TD
    A[Airflow запускает pod] --> B[Загрузка трёх CSV]
    B --> C[Проверка дрифта и качества]
    C --> D[Сохранение отчётов]
    D --> E{Есть условие переобучения?}
    E -->|Нет| F[Завершение без кандидата]
    E -->|Да| G[Обучение A и B и экспорт ONNX]
    G --> H{Валидация пройдена?}
    H -->|Да| I[Загрузка файлов кандидата]
    I --> J[Обновление latest.json]
    H -->|Нет| K[Ошибка задачи]
    C -->|Ошибка| K
```

### Расписание Airflow

| Параметр | Значение |
|---|---|
| DAG | `credit_training` |
| Расписание | `0 3 * * *`, каждый день в 03:00 UTC |
| Начало расписания | 1 января 2025 года, UTC |
| Обработка пропущенных интервалов | `catchup=False` |
| Параллельные запуски | `max_active_runs=1` |
| Повторные попытки | Две после исходной попытки, через 10 минут |
| Namespace и Secret | `airflow` и `credit-training` |
| Команда pod | `python -m src.training.pipeline` |
| Завершение | Логи передаются Airflow, pod удаляется |

Переменная RUN_DAY получает `{{ ds }}` — логическую дату запуска. Для стандартного суточного интервала Airflow 2.10 понедельник 03:00 UTC является началом интервала, который завершится во вторник в 03:00 UTC. Для проверки недельного условия смотрите RUN_DAY в параметрах задачи. При ручном запуске учитывается логическая дата этого запуска.

### Условия переобучения

Достаточно одного из пяти условий из таблицы тестов. Изменение данных и дрифт проверяются при очередном запуске DAG. Загрузка файла в бакет сама по себе не запускает Airflow. Хеш вычисляется по байтам credit.csv, поэтому даже изменение порядка строк может стать причиной переобучения.

На этапе 6 искусственный сдвиг затронул 7 из 19 признаков (36,84 %). Это выше порога 30 %. Также сигнал возникает, если хотя бы в одной группе падение ROC AUC превышает 0,03, падение F1 превышает 0,05 или concept_gap превышает 0,08. Локальный демонстрационный JSON не передаётся автоматически в DAG. Задача заново вычисляет показатели на двух CSV из бакета.

## 7.3. Подготовка данных и Airflow

### Входные файлы Yandex Object Storage

| Ключ | Содержание |
|---|---|
| `inputs/credit.csv` | Подготовленные обучающие данные с 19 признаками и бинарной меткой default |
| `inputs/reference.csv` | Эталонный период с признаками, arm, version, probability и default |
| `inputs/current.csv` | Текущий непересекающийся период с теми же полями |

Для каждой группы a и b в каждом периоде нужны минимум 200 известных исходов обоих классов в совокупности. В каждом периоде должны присутствовать оба класса. Версия внутри группы должна совпадать между периодами. Нужен хотя бы один общий интервал вероятностей с 30 размеченными наблюдениями в каждом периоде. Неизвестный исход оставляют пустым.

Источник данных должен подготовить согласованные файлы до начала задания. Пайплайн последовательно скачивает объекты по фиксированным ключам. Замена одного файла в процессе скачивания может смешать периоды. Для демонстрации используйте отдельный тестовый бакет. В рабочий бакет искусственные исходы не загружают.

### Подключение к Kubernetes

Следующие шаги предполагают уже установленный Airflow 2.10 с совместимым провайдером `apache-airflow-providers-cncf-kubernetes` и доступом к целевому кластеру. Наличие k3d само по себе этого не обеспечивает. Сначала проверьте контекст и namespace.

```bash
kubectl config current-context
kubectl get pods -n airflow
kubectl get svc -n monitoring push
```

Для локального кластера `mycluster` можно загрузить готовый образ напрямую, если в нём установлен Airflow. Это позволяет проверить DAG независимо от публикации tools в GHCR.

```bash
k3d image import credit-tools:1.0.0 -c mycluster
```

Для изолированной проверки можно оставить значение пустым. Права S3 должны позволять читать входные файлы и latest.json, записывать monitor/ и candidates/ и корректно определять отсутствие latest.json.

```bash
(
  set -eu
  umask 077
  cfg="$(mktemp)"
  trap 'rm -f "$cfg"' EXIT
  read -rp 'Тестовый бакет: ' bucket
  read -rsp 'Access key ID: ' access_id
  printf '\n'
  read -rsp 'Secret access key: ' access_secret
  printf '\n'
  read -rp 'Pushgateway URL или Enter: ' gateway
  test -n "$bucket" && test -n "$access_id" && test -n "$access_secret" || exit 1
  printf '%s\n' "BUCKET=$bucket" "AWS_ACCESS_KEY_ID=$access_id" \
    "AWS_SECRET_ACCESS_KEY=$access_secret" "PUSHGATEWAY=$gateway" > "$cfg"
  kubectl -n airflow create secret generic credit-training --from-env-file="$cfg"
)
```

Команда создаёт новый Secret и не заменяет существующий. При установленном стеке этапа 5 адрес сервиса проекта — `http://push.monitoring.svc:9091`. При ошибке отправки метрик процесс мониторинга может завершиться до публикации отчётов в S3.

### Запуск DAG

`dags/credit.py` в каталоге DAG, который синхронизируется с Airflow. В окружении CLI той же установки Airflow задает переменную образа. В DAG по умолчанию указан `credit-tools:dev`.

```bash
airflow variables set credit_tools_image credit-tools:1.0.0
airflow dags list-import-errors
airflow dags list | grep credit_training
airflow tasks list credit_training
```

До включения расписания необходим Secret и все три входных объекта. После снятия паузы планировщик может сразу поставить в очередь последний доступный интервал. Проверьте список запусков перед ручным тестом.

```bash
airflow dags unpause credit_training
airflow dags list-runs -d credit_training
```

Для отдельного принудительного прогона на тестовом бакете.

```bash
airflow dags trigger credit_training --conf '{"force":true}'
airflow dags list-runs -d credit_training
```

Лог задачи monitor_and_train. Строка `Validated candidate` содержит префикс опубликованной версии.

## 7.4. Проверка и хранение кандидата

Обучение использует стратифицированное разделение 80/20 с seed 42. Каждая модель включает StandardScaler и MLPClassifier с ранней остановкой. У A скрытые слои 128 и 64 нейрона, у B — 64 и 32. Для A дополнительно создаётся INT8-версия.

| Проверка | Условие в validate.py |
|---|---|
| Все три ONNX | Совпадение SHA-256 с manifest.json, корректный граф, конечные вероятности от 0 до 1 |
| A и B в FP32 | Абсолютное отличие от соответствующей исходной модели не более 0,00001 |
| A | ROC AUC ≥ 0,70 и F1 ≥ 0,40 |
| A INT8 | ROC AUC ≥ AUC модели A − 0,01 и MAE < 0,02 |

Скрипт также выводит Recall, максимальную ошибку и число смен классификации. Для B отдельный минимальный порог F1 и ROC AUC в коде отсутствует.

| Путь в бакете | Результат |
|---|---|
| `monitor/<RUN_DAY>/` | drift.json и drift.html после успешного мониторинга |
| `candidates/<RUN_DAY>/<SHA-256 модели A>/` | a.onnx, b.onnx, a_int8.onnx, quality.json и manifest.json |
| `candidates/latest.json` | Манифест последнего проверенного кандидата с полем prefix |

Файлы joblib и test.npz остаются в рабочем каталоге pod и удаляются вместе с ним.

Проверить результат можно из сli.

```bash
(
  set -euo pipefail
  read -rp 'Бакет: ' BUCKET
  read -rp 'RUN_DAY (YYYY-MM-DD): ' RUN_DAY
  yc_s3() {
    aws --endpoint-url https://storage.yandexcloud.net --region ru-central1 s3 "$@"
  }
  yc_s3 cp "s3://$BUCKET/monitor/$RUN_DAY/drift.json" - | jq .
  latest="$(yc_s3 cp "s3://$BUCKET/candidates/latest.json" -)"
  prefix="$(jq -er '.prefix' <<< "$latest")"
  printf 'Последний кандидат %s\n' "$prefix"
  yc_s3 ls "s3://$BUCKET/$prefix"
  yc_s3 cp "s3://$BUCKET/${prefix}quality.json" - | jq '{a,b,a_int8}'
)
```
