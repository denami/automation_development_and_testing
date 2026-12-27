# Данные

Из корня проекта выполните одну из команд.

- Для [Kaggle](https://www.kaggle.com/datasets/uciml/default-of-credit-card-clients-dataset) используйте `python -m src.data.prepare --kaggle data/UCI_Credit_Card.csv`. Вместо CSV можно передать ZIP с единственным CSV.
- Для автоматической загрузки исходной таблицы UCI используйте `python -m src.data.prepare`.

Обе команды создают credit.csv с одинаковой схемой и порядком колонок. Команда `python -m src.data.split` проверяет SHA-256 по models/manifest.json и создаёт test.npz. Запускайте команды из корня проекта. Исходные данные и выборки исключены из Git.
