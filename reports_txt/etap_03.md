# Этап 3. Контейнеризация и оркестрация

Проект «Промышленное развертывание кредитной скоринговой системы с полным MLOps-циклом»

**Цель этапа** — собрать отдельные образы API и веб-интерфейса, проверить управление данными через DVC и подготовить обновление сервиса в Kubernetes. Для локального запуска используется Docker Compose. Для развертывания в кластере этапа 2 используется Helm.

Все команды выполняются в Bash из корня существующего репозитория. Для локальной проверки достаточно Docker с BuildKit, Compose V2, curl, jq и openssl. Kubernetes и облачные ключи на этом шаге не нужны.

## 3.1. Локальный запуск в WSL2

```bash
cd ~/mifi/automation_development_and_testing
git rev-parse --short HEAD
docker compose version
docker buildx version
```

Сервис использует результаты первого этапа. Для запуска нужны модели `models/a.onnx`, `models/b.onnx` и их общий `models/manifest.json`. Образ `credit-tools:1.0.0`, который использовался при обучении, можно использовать повторно.

Если API_KEY уже задан в окружении или в файле .env, Compose использует существующее значение. Для первого запуска команда ниже создаёт .env с правами владельца, только если файла и переменной ещё нет. Если в существующем .env отсутствует API_KEY, добавьте его вручную. Не публикуйте ключ в Git или в отчёте.

```bash
if [[ ! -e .env && -z "${API_KEY:-}" ]]; then
  (umask 077; printf 'API_KEY=%s\n' "$(openssl rand -hex 32)" > .env)
fi

docker compose config --quiet &&
  docker compose up -d --build --wait --wait-timeout 180
docker compose ps
```

Compose собирает цели backend и frontend из одного Dockerfile. После загрузки моделей API проходит проверку готовности. Затем запускается NGINX. В локальной конфигурации оба порта привязаны к 127.0.0.1.

| Адрес | Назначение |
|---|---|
| http://localhost:8081/ | Форма скоринга |
| http://localhost:8080/docs | Swagger UI |
| http://localhost:8080/health | Проверка процесса |
| http://localhost:8080/ready | Готовность обеих ONNX-сессий |
| http://localhost:8080/metrics | Метрики приложения |

### Проверка запроса через NGINX

Первая команда проверяет готовность API. Следующие две отправляют одну и ту же заявку из example.json через веб-сервер. Ожидаются HTTP 401 без ключа и HTTP 200 с ключом.

```bash
curl -fsS http://127.0.0.1:8080/ready | jq -e '.ready == true'

curl -sS -o /dev/null -w 'HTTP %{http_code}\n' \
  -H 'Content-Type: application/json' -d @example.json \
  http://127.0.0.1:8081/predict

docker compose exec -T backend python -c \
  'import os; print("X-API-Key: " + os.environ["API_KEY"])' |
  curl -fsS -H @- -H 'Content-Type: application/json' \
    -d @example.json http://127.0.0.1:8081/predict |
  jq -e 'select((.probability | type) == "number" and
    .probability >= 0 and .probability <= 1 and
    (.arm == "a" or .arm == "b") and (.version | length) == 64)'
```

Заголовок передаётся по каналу из действующего контейнера. В ответе probability означает вероятность дефолта, arm — группу эксперимента, version — SHA-256 модели. При одинаковом subject и неизменном B_PERCENT повторные запросы попадают в одну группу.

### Диагностика и сбор результатов

```bash
docker compose images
docker compose logs --tail=80 backend frontend
docker stats --no-stream $(docker compose ps -q)
curl -fsS http://127.0.0.1:8080/metrics | grep '^score_' | head -20
```

Для остановки локального проекта выполняется команда `docker compose down`.

## 3.2. Организация Docker-образов

| Стадия Dockerfile | Назначение |
|---|---|
| build | Создаёт wheel-пакеты из requirements-api.txt |
| backend | Устанавливает зависимости из временно подключённого каталога wheels, получает код и две модели ONNX FP32 |
| webbuild | Подставляет имена признаков из src/data/schema.py в UI |
| frontend | Раздаёт подготовленный HTML через NGINX |
| tools | Содержит библиотеки обучения, Git, DVC с поддержкой S3 и инструменты проверки |

Backend запускается от UID 10001, frontend — от UID 101. В образе API используется CPUExecutionProvider. При старте приложение сверяет схему признаков и хеши моделей, создаёт две сессии и выполняет прогрев. Файл .dockerignore ограничивает контекст сборки. Обучающие данные, файлы Joblib и секреты для запуска API не требуются.

Для измерения размеров уже запущенных образов используется `docker compose images`. Повторная сборка с тегом версии понадобится при публикации в реестр.

## 3.3. Версионирование данных через DVC

Проверка установленного инструмента и локального восстановления выполняется без подключения к Object Storage. Исходный CSV монтируется только для чтения. Копия и кеш существуют внутри временного контейнера.

```bash
docker run --rm credit-tools:1.0.0 dvc version
docker run --rm -e HOME=/tmp -e DVC_NO_ANALYTICS=1 \
  --mount "type=bind,src=$PWD/data/credit.csv,dst=/input.csv,readonly" \
  credit-tools:1.0.0 sh -ec '
    cd "$(mktemp -d)"
    dvc init --no-scm
    cp /input.csv sample.csv
    dvc add sample.csv
    rm sample.csv
    dvc checkout sample.csv.dvc
    sha256sum /input.csv sample.csv
    test "$(sha256sum /input.csv | cut -d " " -f1)" = "$(sha256sum sample.csv | cut -d " " -f1)"
    dvc status
  '
```

Критерий успеха — одинаковые SHA-256 исходного и восстановленного файлов и нулевой код завершения. Эта проверка подтверждает локальное восстановление. Постоянная история данных создаётся отдельно в Git и DVC.

### Публикация данных после подготовки Object Storage

В репозитории предусмотрен `ops/version-data.sh`. Он инициализирует DVC при необходимости, настраивает remote yc как основной, выполняет dvc add и dvc push. Перед запуском проверьте существующий remote, поскольку скрипт заменяет его адрес. Задайте через защищённое окружение BUCKET, AWS_ACCESS_KEY_ID и AWS_SECRET_ACCESS_KEY. Для BUCKET используется бакет данных этапа 2. Бакет Terraform state для этого не предназначен.

```bash
docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -e BUCKET -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY \
  -v "$PWD:/repo" -w /repo credit-tools:1.0.0 bash ops/version-data.sh
git status --short
```

В Git сохраняются файл data/credit.csv.dvc, конфигурация .dvc/config без ключей и правила исключений. Если скрипт ещё не запускался, удалённое версионирование остаётся неподтверждённым.

## 3.4. Оркестрация в Kubernetes

Манифесты формируются из `chart/templates/app.yaml` и параметров `chart/values.yaml`. Для проверки исходного чарта без доступа к кластеру достаточно Helm 3.

```bash
helm lint ./chart --set monitoring=false
helm template credit ./chart -n staging --set monitoring=false |
  grep '^kind:'
```

При отключённом мониторинге рендерятся 10 ресурсов. После установки Prometheus Operator параметр monitoring=true добавляет ServiceMonitor и PrometheusRule.

| Ресурс | Назначение |
|---|---|
| Два Deployment | Независимые выпуски backend и frontend, по две начальные реплики |
| Два Service | Маршрутизация с порта 80 на порт 8080 контейнеров |
| ConfigMap credit-config | B_PERCENT для распределения запросов A/B, по умолчанию 10 |
| Ingress credit | Точный путь /predict ведёт к API, префикс / ведёт к frontend |
| Два PodDisruptionBudget | Для каждого компонента minAvailable=1 при добровольных прерываниях |
| HorizontalPodAutoscaler | От 2 до 10 реплик backend, целевая средняя загрузка CPU 65% от requests |
| NetworkPolicy | Вход на 8080 из пространств ingress-контроллера и мониторинга, исходящие соединения Pod запрещены |

Секреты credit-key и credit-tls создаются отдельно. В Deployment ключ API передаётся через secretKeyRef. При его ротации требуется перезапуск backend. Calico или другой совместимый сетевой плагин должен обеспечивать применение NetworkPolicy.

### Ресурсы и масштабирование

В исходном шаблоне у обоих компонентов заданы requests 250m CPU и 256 MiB памяти, limits 1 CPU и 512 MiB. При таком CPU request целевая загрузка HPA составляет в среднем 162,5m на Pod backend. Метрики CPU предоставляет Metrics API.

На этапе 1 для пилотной версии API предлагались requests 500m и 512 MiB, limits 1 CPU и 1 GiB. Это рекомендация для проверки под нагрузкой. Фактические значения перед выпуском проверяются по отрендеренному Deployment. Тест ONNX не измеряет потребление памяти всего приложения.

## 3.5. Развертывание в существующем кластере

Следующие шаги выполняются после создания кластера. В WSL2 для проверки приложения достаточно Compose. В Kubernetes нужны доступные узлы с меткой pool=cpu, работающий ingress-контроллер, DNS и TLS. Для приватного реестра imagePullSecrets в целевом namespace.

```bash
kubectl config current-context
kubectl get nodes -L pool
kubectl get ingressclass
kubectl top nodes
```

Если образы уже опубликованы пайплайном.

```bash
: "${IMAGE_PREFIX:?Укажите префикс реестра}"
TAG="$(git rev-parse HEAD)"
for component in backend frontend; do
  image="${IMAGE_PREFIX}-${component}:${TAG}"
  docker build --target "$component" -t "$image" . && docker push "$image" || break
done
```

Для первого выпуска в новом пространстве staging создайте необходимые ресурсы. KEY_FILE — путь к защищённому файлу с единственной строкой API_KEY=значение. TLS-сертификат должен соответствовать CREDIT_HOST.

```bash
kubectl create namespace staging
kubectl -n staging create secret generic credit-key --from-env-file="$KEY_FILE"
kubectl -n staging create secret tls credit-tls --cert=fullchain.pem --key=privkey.pem
```

Задаются CREDIT_HOST, INGRESS_CLASS и INGRESS_NS в соответствии с DNS, классом и пространством имён установленного контроллера. До этапа 5 мониторинг отключён, чтобы установка не зависела от наличия CRD Prometheus Operator.

```bash
helm upgrade --install credit ./chart -n staging --atomic --wait --timeout 6m \
  --set-string image="${IMAGE_PREFIX:?}" --set-string tag="${TAG:?}" \
  --set-string host="${CREDIT_HOST:?}" \
  --set-string ingressClass="${INGRESS_CLASS:?}" \
  --set-string ingressNamespace="${INGRESS_NS:?}" \
  --set monitoring=false
kubectl -n staging get deploy,pods,svc,ingress,pdb,hpa,networkpolicy
kubectl -n staging rollout status deployment/backend
kubectl -n staging rollout status deployment/frontend
helm history credit -n staging
```

## 3.6. Обновление и откат

Стратегия RollingUpdate допускает один дополнительный Pod и задаёт maxUnavailable=0. В кластере должны быть свободные ресурсы для запуска новой реплики. Для backend проверка готовности выполняется через /ready, проверка работоспособности — через /health. Для frontend готовность определяется по ответу на /.

Для демонстрации обновления запускется `kubectl -n staging get pods -w` в отдельном терминале. Новую версия публикуется helm upgrade с новым TAG и проверьте смену Pod. Helm с флагом --atomic попытается отменить неудачное обновление.
