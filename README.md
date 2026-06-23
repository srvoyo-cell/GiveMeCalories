# Calories Bot Telegram

Telegram-бот, который оценивает КБЖУ блюда по фото или текстовому описанию через OpenAI, сохраняет историю в SQLite и умеет учитывать личные продукты пользователя.

## Что умеет

- Считать калории, белки, жиры и углеводы по фото.
- Считать КБЖУ по текстовому описанию.
- Хранить дневник питания в SQLite.
- Показывать итоги за день, общую статистику и последние записи.
- Хранить личную базу продуктов пользователя.
- Искать похожие личные продукты через embeddings в Ollama и Qdrant.
- Пускать пользователей только после ввода pass key.

## Настройка

Скопируйте `.env.example` в `.env` и заполните значения:

```env
TELEGRAM_BOT_TOKEN=...
OPENAI_API_KEY=...
OPENAI_BASE_URL=
OPENAI_MODEL=gpt-4o-mini
DB_PATH=calories.db
TELEGRAM_PROXY=http://127.0.0.1:10809
QDRANT_URL=http://localhost:6333
QDRANT_COLLECTION=user_products
OLLAMA_BASE_URL=http://localhost:11434
EMBEDDING_MODEL=qwen3-embedding:4b
```

## Запуск

```bash
uv run python main.py
```

или через console script:

```bash
uv run calories-bot
```

Через Docker Compose:

```bash
docker compose up -d --build
```

В docker-режиме база SQLite хранится в `./data/calories.db`, Qdrant доступен боту как `http://qdrant:6333`, Ollama - как `http://ollama:11434`.

Если для Telegram/OpenAI нужен proxy в Docker, задайте `DOCKER_TELEGRAM_PROXY`, `DOCKER_HTTP_PROXY` или `DOCKER_HTTPS_PROXY` адресом, доступным из контейнера. Значение `127.0.0.1` внутри контейнера указывает на сам контейнер.

Запуск всех сервисов в host network mode:

```bash
docker compose -f docker-compose.host.yml up -d --build
```

В host-варианте бот обращается к Qdrant и Ollama через `localhost`. Этот режим в первую очередь рассчитан на Linux; в Docker Desktop для Windows/macOS поддержка host networking зависит от версии и настроек Docker.

## Pass Key

Перед использованием бота нужно сгенерировать одноразовые ключи:

```bash
uv run python scripts/generate_pass_keys.py --count 3 --label friends
```

Если бот запущен через Docker Compose, генерируйте ключи в контейнерную базу:

```bash
uv run python scripts/generate_pass_keys.py --db-path data/calories.db --count 3 --label friends
```

Скрипт сохраняет в SQLite только SHA-256 хэши, а реальные ключи печатает один раз в консоль.

Пользовательский сценарий в Telegram:

1. Нажать кнопку `Ввести ключ`.
2. Отправить pass key следующим сообщением.
3. После успешной авторизации пользоваться меню бота.

После успешной авторизации Telegram `user_id` сохраняется в `authorized_users`, а pass key помечается использованным.

## Личные Продукты

Пользовательский сценарий в Telegram:

1. Нажать кнопку `Добавить продукт`.
2. Отправить описание продукта одним сообщением.
3. Открыть `Мои продукты`, чтобы посмотреть список.
4. Удалять продукты inline-кнопками `Удалить #ID` под списком.

Пример описания продукта:

```text
протеин Maxler, 1 порция 30 г: 120 ккал, Б 24, Ж 2, У 3
```

После этого обычный ввод вроде:

```text
выпил 1 порцию протеина и 500 мл молока
```

сначала ищет релевантные продукты пользователя в SQLite/Qdrant, затем передает найденные КБЖУ в prompt модели как более точный источник.

## Локальная Инфраструктура

Для embeddings и векторного поиска можно поднять Ollama и Qdrant:

```bash
docker compose up -d
```

Ollama доступна на `http://localhost:11434`, Qdrant REST API - на `http://localhost:6333`.

Модель embeddings по умолчанию:

```text
qwen3-embedding:4b
```
