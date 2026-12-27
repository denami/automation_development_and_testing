# Этап 5. Мониторинг и observability

Проект «Промышленное развертывание кредитной скоринговой системы с полным MLOps-циклом»

**Цель** — обнаружить недоступность сервиса, рост задержки, ошибки обработки заявок и изменение качества прогнозов. Для диагностики оператор сопоставляет метрики приложения, состояние Pod, логи и историю релизов.

Команды выполняются в Bash из корня существующего репозитория. Локальная конфигурация Compose запускает только backend и frontend.

## 5.1. Архитектура и конфигурация

```mermaid
flowchart TD
    API[FastAPI] -->|Метрики| P[Prometheus]
    K[Узлы и Pod] --> P
    ML[Отчёт о дрейфе] --> PG[Pushgateway]
    PG --> P
    API -->|stdout| A[Grafana Alloy]
    A --> L[Loki]
    L --> G[Grafana]
    P --> G
    P --> AM[Alertmanager]
    L --> AM
    AM -->|После настройки| W[Webhook дежурной команды]
```

| Файл | Назначение |
|---|---|
| `src/service/app.py` | Счётчик запросов, гистограммы задержек и прогнозов, JSON-события |
| `chart/templates/monitor.yaml` | ServiceMonitor и три правила для API |
| `ops/install.sh` | Последовательная установка четырёх Helm-релизов в monitoring |
| `ops/obs.yaml` | Хранение метрик Prometheus и источник Loki для Grafana |
| `ops/dashboard.yaml` | ConfigMap с дашбордом из 11 панелей |
| `ops/alloy.yaml` | Сбор логов Pod из staging и production |
| `ops/loki.yaml` | Хранение логов и настройка вычисления правил Loki |
| `ops/rules.yaml` | Правило по логам и два правила качества данных и моделей |
| `src/monitoring/drift.py` | Вычисление ML-метрик и отправка в Pushgateway |
| `RUNBOOK.md` | Действия дежурного и критерии восстановления |

## 5.2. Проверка метрик приложения в Docker Compose

Используется ключ API_KEY.

```bash
docker compose config --quiet &&
  docker compose up -d --build --wait --wait-timeout 180
docker compose ps
curl -fsS http://127.0.0.1:8080/ready | jq -e '.ready == true'
```

### Контрольные запросы

Запросы через NGINX. Первый содержит корректные данные без ключа, второй — пустой объект, третий — корректную заявку с ключом из действующего контейнера. Выполняйте третий запрос целиком, чтобы заголовок передавался через канал и не попадал в терминал.

```bash
URL=http://127.0.0.1:8081/predict
curl -sS -o /dev/null -w 'Без ключа HTTP %{http_code}\n' \
  -H 'Content-Type: application/json' -d @example.json "$URL"
curl -sS -o /dev/null -w 'Пустая заявка HTTP %{http_code}\n' \
  -H 'Content-Type: application/json' -d '{}' "$URL"
docker compose exec -T backend python -c \
  'import os; print("X-API-Key: " + os.environ["API_KEY"])' |
  curl -fsS -H @- -H 'Content-Type: application/json' \
    -d @example.json "$URL" | jq '{arm, probability, version}'
```

При первом обращении к чистому процессу ожидаются 401, 422 и 200. Проверьте изменение счётчиков и события приложения.

```bash
curl -fsS http://127.0.0.1:8080/metrics |
  grep -E '^score_(requests_total|seconds_count|probability_count)'
docker compose logs --since 5m backend | grep '"event": "score"'
```

| Метрика | Что измеряет | Изменение от трёх запросов |
|---|---|---|
| `score_requests_total{status="…"}` | Количество запросов к /predict по коду ответа | По одному для 200, 401 и 422 |
| `score_seconds_count` | Число измерений времени обработки запроса | +3 |
| `score_seconds_bucket` | Накопленные количества запросов в границах времени | Используется для p95 |
| `score_probability_count{arm="…"}` | Число выданных прогнозов по группам A/B | +1 в одной группе |
| `score_probability_bucket` | Распределение вероятностей дефолта по группам | Один новый прогноз |

Счётчики накопительные и начинаются заново при перезапуске процесса. В приложении измеряется время обработки /predict, включая ответы с ошибками. Замер не включает весь путь от браузера через сеть. Метрики этапа 1 отражают только вызов модели. Для сравнения единиц времени 0,25 секунды равны 250 мс.

Контрольные запросы 401 и 422 не вызывают тревогу по 5xx. Запросы к /health, /ready и /metrics не увеличивают счётчик скоринга.

## 5.3. Установка в Kubernetes

```bash
kubectl config current-context
kubectl get nodes
kubectl get storageclass
helm list -A
bash -n ops/install.sh
helm lint chart --set monitoring=true
helm template credit chart -n staging --set monitoring=true |
  grep -E '^kind: (ServiceMonitor|PrometheusRule)$'
```

```bash
bash ops/install.sh
helm list -n monitoring
kubectl -n monitoring get pods,pvc,svc
kubectl get crd servicemonitors.monitoring.coreos.com prometheusrules.monitoring.coreos.com
```

| Релиз | Helm-чарт | Версия | Задача |
|---|---|---|---|
| obs | kube-prometheus-stack | 96.11.0 | Prometheus Operator, Grafana, Alertmanager, node-exporter и kube-state-metrics |
| push | prometheus-pushgateway | 3.11.2 | Метрики периодических заданий |
| loki | loki | 6.29.0 | Хранение и анализ логов |
| alloy | alloy | 1.17.0 | Сбор логов через Kubernetes API |

Prometheus хранит данные 15 дней. Для Loki используется одна реплика SingleBinary и файловое хранилище.

### Подключение релиза credit

Если на этапе 3 релиз установлен с monitoring=false, включите мониторинг после установки CRD. 

```bash
NS=staging
helm list -n "$NS"
helm get values credit -n "$NS" --all | grep '^monitoring:'
helm upgrade credit ./chart -n "$NS" --reuse-values \
  --set monitoring=true --atomic --timeout 6m
kubectl -n "$NS" get servicemonitor credit
kubectl -n "$NS" get prometheusrule credit
kubectl -n "$NS" get svc backend --show-labels
kubectl -n "$NS" get endpointslices -l kubernetes.io/service-name=backend
```

### Связь объектов
Prometheus выбирает ServiceMonitor по метке `release=obs`. ServiceMonitor выбирает Service по `app=backend` и опрашивает именованный порт `http` каждые 15 секунд. NetworkPolicy должна разрешать вход из namespace monitoring на TCP 8080. При отсутствии данных проверьте всю цепочку и состояние Targets.

## 5.4. Grafana и Prometheus

Каждый port-forward работает до остановки соответствующей команды.

```bash
kubectl -n monitoring port-forward svc/obs-grafana 3000:80
```

```bash
kubectl -n monitoring port-forward svc/obs-kube-prometheus-stack-prometheus 9090:9090
```

```bash
kubectl -n monitoring port-forward svc/obs-kube-prometheus-stack-alertmanager 9093:9093
```

- Grafana — http://localhost:3000
- Prometheus Targets — http://localhost:9090/targets
- Prometheus Alerts — http://localhost:9090/alerts
- Alertmanager — http://localhost:9093

Для входа в Grafana  учётные находятся в Secret obs-grafana. В Grafana дашборд с UID credit-risk. 

### Состав дашборда

| Панели | Содержимое | Источник |
|---|---|---|
| 1–2 | Запросы в секунду по HTTP-статусам и p95 в секундах | FastAPI |
| 3–5 | CPU, рабочая память контейнеров и доступные реплики | kubelet и kube-state-metrics |
| 6 | Доля успешных прогнозов по группам A/B | FastAPI |
| 7–10 | Доля изменившихся признаков, сдвиг частоты дефолтов, ROC AUC и F1 | Задание мониторинга через Pushgateway |
| 11 | Журнал backend | Loki |

### Проверка поступления данных

```bash
curl -fsS http://localhost:9090/api/v1/targets |
  jq '.data.activeTargets[] | select(.labels.service=="backend") |
      {namespace:.labels.namespace,pod:.labels.pod,health,lastError}'
curl -fsS http://localhost:9090/api/v1/rules |
  jq '.data.groups[].rules[] | select(.name | test("^(Scoring|Credit)")) |
      {name,state,health,lastError}'
```

Ожидается health=up для целей backend. Пустая выборка требует проверки меток. Вторая команда показывает правила Prometheus. Правило ScoringLogErrors исполняется отдельно в Loki.

Для проверки RPS и p95 подайте трафик в staging через HTTPS. Задайте CREDIT_HOST как DNS-имя без схемы и используйте ключ тестового окружения. Следующий пример отправляет 40 запросов с интервалом 2 секунды. Один и тот же псевдоним попадает в одну группу A/B.

```bash
read -rsp 'Ключ staging: ' STAGING_KEY
echo
for i in {1..40}; do
  printf 'X-API-Key: %s\n' "$STAGING_KEY" |
    curl -fsS --max-time 5 -H @- -H 'Content-Type: application/json' \
      -d @example.json "https://${CREDIT_HOST:?}/predict" -o /dev/null || break
  sleep 2
done
unset STAGING_KEY
```

В Prometheus запросы для rate.

**Частота запросов по кодам ответа**

```promql
sum by (status) (rate(score_requests_total{namespace="staging"}[5m]))
```

**Задержка p95 в миллисекундах**

```promql
1000 * histogram_quantile(0.95,
  sum by (le) (rate(score_seconds_bucket{namespace="staging"}[5m]))
)
```

**Средняя загрузка CPU в ядрах по Pod**

```promql
sum by (pod) (
  rate(container_cpu_usage_seconds_total{namespace="staging",container="backend"}[5m])
)
```

**Использование памяти в MiB**

```promql
container_memory_working_set_bytes{namespace="staging",container="backend"} / 1024 / 1024
```

## 5.5. Централизованное логирование

FastAPI пишет в stdout JSON-событие с именем score и HTTP-статусом. В штатном событии отсутствуют ключ API, идентификатор клиента, сумма долга и признаки заявки. Alloy собирает логи контейнеров в staging и production, добавляет метки namespace, container, pod и отправляет записи в Loki.

В Grafana Explore выберите источник Loki. Для поиска всех событий скоринга используйте LogQL.

```logql
{namespace="staging",container="backend"} | json | event="score"
```

Для поиска ошибок сервера используется отдельный запрос.

```logql
{namespace="staging",container="backend"} | json | event="score" | status >= 500 | __error__=""
```

Если журнал пуст,  вывод kubectl logs с результатом в Grafana.

```bash
kubectl -n staging logs -l app=backend --since=15m --tail=100
kubectl -n monitoring logs deployment/alloy --since=15m --tail=100
kubectl -n monitoring get pods -l app.kubernetes.io/name=loki
```

Текущий фильтр Alloy исключает все пространства имён. Логи не содержат arm и version, поэтому определить проблемную модель по одной строке журнала нельзя.

## 5.6. Алерты и пороги

| Правило | Условие | Непрерывная длительность | Уровень |
|---|---|---|---|
| ScoringErrors | Доля 5xx выше 1% за окно 5 минут | 3 минуты | critical |
| ScoringLatency | p95 выше 0,25 с за окно 5 минут | 5 минут | warning |
| ScoringUnavailable | Число доступных реплик backend меньше 1 | 1 минута | critical |
| ScoringLogErrors | Более трёх совпадений Traceback, ERROR или 5xx в логах за 5 минут по namespace | 1 минута | critical |
| CreditDrift | Доля изменившихся признаков ≥ 0,30, сдвиг частоты дефолтов > 0,08, снижение AUC > 0,03 или снижение F1 > 0,05 | Без дополнительной выдержки | warning |
| CreditReportMissing | Нет credit_drift_share или с последней отправки прошло более 28 часов | 30 минут | warning |

Число совпадений в логах может отличаться от числа ошибочных HTTP-запросов. ScoringUnavailable проверяет нулевое значение метрики реплик. При полном исчезновении ряда требуется отдельная проверка отсутствия метрики. До первого запуска задания этапа 6 ожидаемы пустые ML-панели и предупреждение CreditReportMissing.

## 5.8. Runbook и критерии приёмки

Основной регламент находится в `RUNBOOK.md`.

```bash
NS=staging
helm history credit -n "$NS"
kubectl -n "$NS" get deployment,pods,hpa,events
kubectl -n "$NS" top pods
kubectl -n "$NS" logs -l app=backend --since=15m --tail=100
```

### Результаты предварительной проверки

В доступной копии проекта тестовый клиент FastAPI сформировал три события с ожидаемыми кодами ответа. Счётчик задержки увеличивается на три, а счётчик прогнозов — на один. Проверены JSON дашборда, синтаксис десяти запросов PromQL и пяти правил Prometheus. Helm сформирует манифесты четырёх релизов мониторинга и приложения.
