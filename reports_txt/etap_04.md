# Этап 4. Дополненный CI/CD-пайплайн

Проект «Промышленное развертывание кредитной скоринговой системы с полным MLOps-циклом»

| Файл | Назначение |
|---|---|
| `.github/workflows/ci.yml` | Workflow scoring. Сборка, сканирование, тесты, публикация в GitHub Container Registry и порядок развертывания |
| `.github/workflows/release.yml` | Повторно используемый workflow deploy-monitor. Выпуск Helm, проверки через HTTPS и попытка отката |
| `.github/actionlint.yaml` | Описание пользовательской метки runner для локальной проверки actionlint |

## 4.1. Сборка и безопасность

Матрица запускает три сборки Dockerfile на ubuntu-latest. Backend содержит FastAPI и ONNX Runtime, frontend — NGINX и веб-интерфейс, tools — зависимости обучения, валидации и DVC.

| Проверка | Реализация | Когда процесс останавливается |
|---|---|---|
| Образы Docker | Trivy, image-ref для каждой цели сборки | Обнаружена уязвимость HIGH или CRITICAL с доступным исправлением. Установлено ignore-unfixed=true |
| Файлы проекта | Trivy, scan-type=fs, scanners=secret,misconfig | Обнаружена проблема уровня CRITICAL |
| Terraform | fmt, init -backend=false и validate для infra/bootstrap и infra | Ошибка форматирования, инициализации или схемы |
| Helm | lint и template | Ошибка шаблона или генерации манифеста |

После успешной проверки каждого образа выполняется docker save с gzip. Артефакты backend, frontend и tools содержат image.tgz и хранятся один день. Задание publish загружает эти же образы через docker load. Повторная сборка между окружениями не выполняется.

## 4.4. Проверки ML и API

Задание test использует Python 3.12 и зависимости requirements.txt. До запуска ML-проверок необходимо обеспечить доступ к исходному набору UCI и наличие исходных Joblib, ONNX и манифеста в проверяемой ревизии. Загружайте только доверенные файлы Joblib. Для PR из недоверенных веток не предоставляйте доступ к секретам и runner развертывания.

| Команда | Что проверяется |
|---|---|
| `python -m src.data.prepare` | Подготовка данных UCI |
| `python -m src.data.split` | Сверка SHA-256 CSV с models/manifest.json и восстановление тестовой выборки |
| `python -m src.evaluation.validate` | Проверка графов, хешей и качества моделей |
| `python -m pytest -q` | Тесты API и входных данных |
| `python -m src.monitoring.demo` | Срабатывание сигнала о переобучении при искусственном сдвиге данных |

Порог абсолютного расхождения FP32 с исходной сетью составляет 0,00001. Для основной модели требуются ROC AUC от 0,70 и F1 от 0,40. Для INT8 допустимо снижение ROC AUC до 0,01 относительно FP32 при MAE менее 0,02. Обучение новой версии не входит в этот workflow. Тесты выполняются в окружении runner, а запуск приложения из образа проверяется при доставке.

## 4.5. Публикация образов и настройка окружений

После успешного тестирования push в main задание publish получает разрешение packages:write и авторизуется в ghcr.io через GITHUB_TOKEN.

Helm разворачивает backend и frontend. Образ tools предназначен для задач обработки данных. SHA коммита идентифицирует сборку. Поле version ответа API содержит SHA-256 конкретного ONNX-файла. Это разные идентификаторы.

В Settings → Environments создайте staging и production. Для каждого окружения задайте собственные значения.

| Имя | Тип | Значение |
|---|---|---|
| CREDIT_HOST | Variable | DNS-имя без https:// и пути, например credit-staging.example.org |
| KUBE_CONFIG_B64 | Secret | Закодированный в Base64 kubeconfig с правами на целевое пространство имён |
| API_KEY | Secret | Значение API_KEY из Kubernetes Secret credit-key соответствующего окружения |

Используется kubeconfig с минимальными правами и встроенными данными сертификатов. Если он зависит от внешней команды аутентификации, она должна быть доступна на runner. Не включайте секреты и их Base64-представления в Git, логи и отчёт.

Задание release требует self-hosted Linux runner с метками self-hosted, linux и credit. На нём нужны Bash, Helm 3, curl, jq, base64 и сетевой доступ к Kubernetes API и обоим HTTPS-хостам. Для ручной диагностики нужен kubectl. Runner развертывания следует изолировать от выполнения непроверенных PR. До первого выпуска проверьте правила защиты production и доступ к приватным пакетам GHCR.

### Зависимости от этапов 2, 3 и 5

Workflow не создаёт namespace, секреты и ingress-контроллер. Для каждого окружения используются credit-key и credit-tls, настройки DNS, соответствие ingressClass и ingressNamespace, метку узлов pool=cpu и доступ к Metrics API. Проверяйте только имена секретов.

```bash
kubectl config current-context
kubectl get nodes -L pool
kubectl get ingressclass
for ns in staging production; do
  kubectl -n "$ns" get secret credit-key credit-tls -o name
done
kubectl get crd servicemonitors.monitoring.coreos.com prometheusrules.monitoring.coreos.com
```

**До установки Prometheus Operator** обратите внимание на monitoring=true в chart/values.yaml. Если обе CRD ещё не установлены, добавьте аргумент `--set monitoring=false` к существующей команде helm upgrade в release.yml. В текущем workflow этот аргумент отсутствует. После подключения мониторинга уберите временное переопределение. Изменение ссылки Trivy в ci.yml само по себе этого не делает.

## 4.6. Доставка и автоматический откат

Сначала release.yml вызывается с target=staging. Переход к production зависит от успешного завершения staging. Временный kubeconfig создаётся с umask 077 и удаляется завершающим шагом с условием always().

Helm выполняет upgrade --install с флагом --atomic и таймаутом 6 минут. Kubernetes обновляет Deployment через RollingUpdate. При неудачном обновлении Helm пытается восстановить предыдущую ревизию. Для неудачной первой установки --atomic удаляет незавершённый выпуск.

После успешной команды Helm шаг Monitor and roll back выполняет 10 циклов с паузой 3 секунды. В каждом цикле curl запрашивает главную страницу и отправляет example.json на /predict с ключом окружения. Таймаут каждого запроса составляет 5 секунд. Фильтр jq проверяет диапазон probability от 0 до 1 и длину version, равную 64.

При ошибке HTTP или проверки jq обработчик ERR вызывает `helm rollback credit 0` в текущем namespace. Задание завершается с ошибкой. При первом успешном install с последующим провалом HTTP-проверки предыдущей ревизии ещё нет. В этом случае нужен ручной разбор. При любом сбое проверьте историю Helm и состояние Pod.

```bash
NS=staging
helm history credit -n "$NS"
kubectl -n "$NS" get deployment,pods,svc,ingress
kubectl -n "$NS" rollout status deployment/backend
kubectl -n "$NS" logs deployment/backend --tail=80
```

Текущая проверка подтверждает базовую доступность. Она не сверяет SHA модели с манифестом и не измеряет длительную деградацию p95 или долю ошибок. Для усиления проверки стоит сравнивать version с models/manifest.json по возвращённому arm и контролировать метрики этапа 5. Blue-Green через Istio и постепенный Canary в данном workflow не реализованы. Распределение A/B между моделями внутри API выполняется независимо от выпуска контейнеров.

## 4.7. Подтверждение результатов

| Проверка | Результат |
|---|---|
| Первый запуск GitHub Actions | Остановка при разрешении отсутствующей ссылки Trivy до сборки |
| Исправленный ci.yml и существующий release.yml | Статическая проверка actionlint 1.7.7 пройдена |
| Генерация Helm-шаблонов | 12 ресурсов с monitoring=true и 10 с monitoring=false |
| Реальная сборка и Trivy после исправления | Требуется новый запуск GitHub Actions |
| GHCR, staging, production и восстановление реального релиза | Требуется проверка на целевой инфраструктуре |
