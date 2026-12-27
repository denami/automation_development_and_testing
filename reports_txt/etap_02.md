# Этап 2. Cloud Infrastructure as Code

Проект «Промышленное развертывание кредитной скоринговой системы с полным MLOps-циклом»

**Цель** — воспроизводимо подготовить сеть, управляемый Kubernetes, хранилища и облачный мониторинг для сервиса кредитного скоринга. Конфигурация рассчитана на Yandex Cloud. В рабочем профиле используются только CPU.

**Статус** — подготовлена конфигурация Terraform. Форматирование и инициализация обоих корневых каталогов без backend проверены. Среда подготовки блокирует Unix-сокет процесса провайдера, поэтому проверку схемы через validate нужно завершить на WSL2. Облачные ресурсы не создавались. Фактический результат plan, подключение к удалённому состоянию и работоспособность кластера предстоит проверить.

## 2.1. Архитектура

```mermaid
flowchart TD
    T[Terraform] --> S[Object Storage для состояния]
    T --> V[VPC и Security Group]
    T --> K[Managed Kubernetes]
    T --> B[Object Storage для данных]
    T --> M[Cloud Logging и Monitoring]
    V --> N[Подсеть и NAT]
    K --> W[CPU-пул от 2 до 5 узлов]
    W --> N
    K --> L[События и логи автомасштабирования]
    L --> M
```

Контур рассчитан на одну зону доступности. Две начальные рабочие машины позволяют распределить реплики приложения по разным узлам. Отказ всей зоны остаётся риском. Для промышленной эксплуатации потребуется отдельно спроектировать региональный кластер, распределение узлов по зонам и восстановление после аварии.

## 2.2. Состав Terraform

| Путь | Назначение |
|---|---|
| `infra/bootstrap/main.tf` | Отдельный корневой проект с локальным состоянием. Создаёт бакет для состояния основной инфраструктуры |
| `infra/provider.tf` | Провайдер, S3 backend, входные параметры, вызовы модулей и выход cluster_id |
| `infra/vpc/main.tf` | Сеть, подсеть, NAT-шлюз, маршрутизация и правила доступа |
| `infra/kubernetes/main.tf` | Зональный кластер, пул узлов, Calico и отправка событий |
| `infra/storage/main.tf` | Отдельный версионируемый бакет для данных и моделей |
| `infra/monitoring/main.tf` | Группа логов и облачный график CPU для виртуальных машин каталога |
| `infra/example.tfvars.example` | Образец входных параметров без секретов |
| `check_infra.sh` | Проверка обоих корневых проектов через Docker без доступа к облачному аккаунту |

В обоих корневых каталогах используется провайдер `yandex-cloud/yandex` версии 0.140.1. Файлы `.terraform.lock.hcl` фиксируют зависимости и контрольные суммы. Для проверки выбран Terraform 1.10.5.

## 2.3. Сеть и доступ

| Компонент | Настройка |
|---|---|
| Подсеть узлов | 10.80.0.0/20 |
| Диапазон Pod | 10.96.0.0/16 |
| Диапазон Service | 10.112.0.0/16 |
| Исходящий маршрут | 0.0.0.0/0 через NAT-шлюз |
| Узлы | Без отдельных публичных IP-адресов |
| API Kubernetes | Публичный адрес, TCP 443 и 6443 для admin_cidr |
| NodePort | TCP 30000–32767 из admin_cidr |
| Внутренний трафик | Внутри группы безопасности и диапазонов кластера |
| Проверки доступности | Проверки балансировщика и ICMP из частных диапазонов |
| Исходящий трафик группы | Разрешён на все адреса IPv4 |

Адресс `192.0.2.1/32` приведен в качестве пиримера.

Terraform включает Calico. Политика `NetworkPolicy` для приложений находится в `chart/templates/app.yaml` основного проекта и применяется при установке Helm-чарта на этапе 3. Она разрешает вход на TCP 8080 из пространств ingress-контроллера и мониторинга, блокирует исходящие соединения выбранных Pod. Сверьте реальные метки пространств имён. До установки чарта эта политика не действует.

## 2.4. Вычислительные ресурсы

| Параметр CPU-пула | Значение |
|---|---|
| Платформа | standard-v3 |
| Один узел | 4 vCPU, 16 ГиБ RAM, сетевой SSD 96 ГиБ |
| Минимум / старт / максимум | 2 / 2 / 5 узлов |
| Начальная суммарная ёмкость | 8 vCPU, 32 ГиБ RAM, 192 ГиБ дисков |
| Метка узла | pool=cpu |
| Среда выполнения | containerd |

В эксперименте этапа 1 для одной заявки в одном потоке ONNX FP32 обрабатывал 7 102 строки/с при 1 CPU и 8 005 при 2 CPU. Прирост 12,7% послужил основанием для начального лимита 1 CPU на реплику. Размер узла учитывает несколько реплик, системные Pod и будущий мониторинг. Замеры инференса не определяют необходимый размер всего кластера. Параметры узлов следует проверить под нагрузкой до принятия решения о постоянной эксплуатации.

Автомасштабирование пула меняет число узлов. HPA на этапе 3 меняет число реплик приложения. В файле параметров оставлено `gpu = false`. Условная ветка GPU в исходном модуле сохранена, при таком значении ресурс GPU-группы в план не включается. 

## 2.5. Хранение состояния и мониторинг

Для Terraform state создаётся отдельный бакет. Основной проект обращается к `https://storage.yandexcloud.net`, регион `ru-central1`, ключ `credit/main.tfstate`. Имя бакета передаётся при init. 

Основной бакет данных имеет другое имя. Доступ приложений к моделям и данным не должен открывать доступ к состоянию Terraform. Для обоих бакетов включены версии и защита Terraform `prevent_destroy`. Эта защита не предотвращает ручное удаление через API. 

Логи событий мастера и автомасштабирования направляются в группу Cloud Logging с хранением 168 часов. График CPU охватывает каталог и может включать посторонние виртуальные машины. Мониторинг HTTP, Prometheus, Grafana и Loki относятся к этапу 5.

## 2.6. Локальная проверка

Для запуска локальной проверки необходиом выполнить скрипт.

```bash
./check_infra.sh
```

Сценарий монтирует infra только для чтения, создаёт временные каталоги внутри контейнера, проверяет форматирование и выполняет init с отключённым backend и validate для bootstrap и основного проекта. Нужен доступ к реестру Docker и источнику провайдера. Облачные ключи не передаются. При успехе ожидаются два сообщения об успешной валидации. Сохраните вывод для отчёта.

Для локального Terraform.

```bash
terraform version
terraform -chdir=infra fmt -recursive -check -diff
for dir in infra/bootstrap infra; do
  terraform -chdir="$dir" init -backend=false -lockfile=readonly &&
    terraform -chdir="$dir" validate || break
done
```

## 2.7. Подготовка Yandex Cloud

Для команд выбран локальный Terraform 1.10.5, настроенные yc CLI и kubectl. 

```bash
yc config get cloud-id
yc config get folder-id
yc managed-kubernetes list-versions
yc iam service-account list
```

Сервисные аккаунты идентификаторы поступают в master_sa и node_sa. Модули не создают IAM-назначения.

- Для управления кластером необходимы роли `k8s.clusters.agent`, `vpc.publicAdmin` и право записи логов `logging.writer` в целевом каталоге.
- Для получения образов из Yandex Container Registry узлам необходима роль `container-registry.images.puller` в каталоге реестра. Доступ к приватному GHCR настраивается отдельно.
- Оператору Terraform требуются права на используемые ресурсы и назначение сервисных аккаунтов. Для S3 backend подготовьте отдельный статический ключ с доступом к состоянию. Не выдавайте этот ключ рабочим Pod.

Указание параметров в текущем сеансе Bash. Команды рассчитаны на профиль yc с заданными cloud-id и folder-id.

```bash
umask 077
export TF_VAR_cloud="$(yc config get cloud-id)"
export TF_VAR_folder="$(yc config get folder-id)"
export YC_TOKEN="$(yc iam create-token)"
read -rp 'Уникальное имя бакета состояния: ' STATE_BUCKET
export STATE_BUCKET
```

## 2.8. Создание бакета и основной инфраструктуры

**Платные ресурсы появляются после применения плана.** 

### Бакет состояния

```bash
terraform -chdir=infra/bootstrap init
terraform -chdir=infra/bootstrap validate
terraform -chdir=infra/bootstrap plan -var="bucket=$STATE_BUCKET" -out=bootstrap.tfplan
terraform -chdir=infra/bootstrap show bootstrap.tfplan
```

После проверки имени бакета и стоимости применяется сохранённый план.

```bash
terraform -chdir=infra/bootstrap apply bootstrap.tfplan
```

После создания бакета предаставляется S3-аккаунту доступ к списку объектов бакета и чтению и записи объекта состояния. Ввод ключей без записи значений в историю команд.

```bash
read -rsp 'S3 Access Key ID: ' AWS_ACCESS_KEY_ID; echo
read -rsp 'S3 Secret Access Key: ' AWS_SECRET_ACCESS_KEY; echo
export AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY
```

### Основной проект

```bash
cp -n infra/example.tfvars.example infra/terraform.tfvars
nano infra/terraform.tfvars
```

Заполняются cloud, folder, zone, master_sa, node_sa, admin_cidr и k8s_version. Параметр bucket задаёт уникальное имя **бакета данных**. Он должен отличаться от STATE_BUCKET. Оставьте gpu равным false. Файл tfvars имеет приоритет над TF_VAR_cloud и TF_VAR_folder. Убедитесь, что выбран тот же каталог, что и при создании бакета.

```bash
terraform -chdir=infra init -backend-config="bucket=$STATE_BUCKET"
terraform -chdir=infra validate
terraform -chdir=infra plan -out=credit.tfplan
terraform -chdir=infra show credit.tfplan
```

Сохранённый план запускается без повторного запроса подтверждения.

```bash
terraform -chdir=infra apply credit.tfplan
```

## 2.9. Проверка и завершение работ

```bash
CLUSTER_ID="$(terraform -chdir=infra output -raw cluster_id)"
yc managed-kubernetes cluster get-credentials --id "$CLUSTER_ID" --external
kubectl config current-context
kubectl get nodes -L pool
kubectl get pods -A
terraform -chdir=infra state list
terraform -chdir=infra plan -detailed-exitcode
```

Для повторного plan код 0 означает отсутствие изменений, 1 — ошибку, 2 — наличие различий. Проверьте в Object Storage наличие версии объекта credit/main.tfstate без публикации его содержимого. В Cloud Logging проверьте поступление событий, а в Monitoring — наличие точек метрики CPU.

| Критерий приёмки | Статус на момент подготовки |
|---|---|
| Форматирование, загрузка модулей и провайдера без backend | Проверено |
| Проверка схемы провайдера в обоих каталогах | Требуется запуск на WSL2 |
| Бакет состояния, версии и права доступа | Требуется облачная проверка |
| Узлы Ready, сеть, NAT, Cloud Logging и Monitoring | Требуется облачная проверка |
| Применение NetworkPolicy | При установке приложения на этапе 3 |
| Повторный план без изменений | После развертывания |

После окончания работы следует удалить платные ресурсы. Общий destroy будет блокироваться защитой бакета. 

## 2.10. Вывод

Конфигурация отделяет хранение состояния от данных скоринга, ограничивает административный доступ и задаёт автомасштабирование CPU-пула. Для подтверждения работоспособности нужны успешная проверка схемы, план с заполненными параметрами и результаты проверки развернутого кластера.

### Документация

- [Создание кластера и сервисные аккаунты](https://yandex.cloud/ru/docs/managed-kubernetes/operations/kubernetes-cluster/kubernetes-cluster-create)
- [Группы безопасности Kubernetes](https://yandex.cloud/ru/docs/managed-kubernetes/operations/connect/security-groups)
- [Состояние Terraform в Object Storage](https://yandex.cloud/ru/docs/tutorials/infrastructure-management/terraform-state-storage)
- [Установка и настройка Terraform для Yandex Cloud](https://yandex.cloud/ru/docs/tutorials/infrastructure-management/terraform-quickstart)
