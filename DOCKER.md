# Локальный запуск в Linux или WSL

Из корня credit выполните команды ниже. Сгенерированный ключ сохранится в .env. Не публикуйте его. Для существующего .env добавьте API_KEY вручную, если ключ ещё не задан.

```bash
test -f .env || (umask 077; printf 'API_KEY=%s\n' "$(openssl rand -hex 32)" > .env)
docker compose config --quiet
docker compose up -d --build --wait
docker compose ps
curl -fsS http://127.0.0.1:8080/ready
curl -fsS http://127.0.0.1:8081/predict -H "X-API-Key: $(sed -n 's/^API_KEY=//p' .env)" -H 'Content-Type: application/json' -d @example.json
```

Откройте http://localhost:8081 и вставьте значение ключа из .env в поле формы. Swagger доступен по http://localhost:8080/docs. API работает на CPU с готовыми моделями. Порты доступны только локально. При запуске через SSH пробросьте оба порта.

Логи — `docker compose logs -f --tail=100`. Остановка — `docker compose down`.
