# GiveMeCalories

Красивый локальный сайт для дневника КБЖУ. Приложение оценивает блюдо по фото или текстовому описанию через OpenAI, сохраняет записи в SQLite и учитывает личную базу продуктов.

## Что умеет

- Считать калории, белки, жиры и углеводы по фото.
- Считать КБЖУ по текстовому описанию.
- Показывать итоги за день, общую статистику и последние записи.
- Сохранять личные продукты и использовать их при следующих оценках.
- Искать похожие личные продукты через keyword search, Ollama embeddings и Qdrant.
- Работать как обычный сайт без внешнего мессенджера, ключей доступа и отдельной авторизации.

## Настройка

Скопируйте `.env.example` в `.env` и заполните значения:

```env
OPENAI_API_KEY=...
OPENAI_BASE_URL=
OPENAI_MODEL=gpt-4o-mini
DB_PATH=calories.db
HOST=127.0.0.1
PORT=8000
LOG_LEVEL=INFO
QDRANT_URL=http://localhost:6333
QDRANT_COLLECTION=user_products
OLLAMA_BASE_URL=http://localhost:11434
EMBEDDING_MODEL=qwen3-embedding:4b
```

`OPENAI_API_KEY` нужен для оценки блюд и разбора личных продуктов. Без него сайт откроется, но AI-действия вернут подсказку добавить ключ.

Для локального Ollama при запуске без Docker можно указать:

```env
OPENAI_API_KEY=ollama
OPENAI_BASE_URL=http://localhost:11434/v1
OPENAI_MODEL=gemma4:12b
```

## Запуск

```bash
uv run give-me-calories
```

или напрямую:

```bash
uv run python main.py
```

После запуска откройте:

```text
http://127.0.0.1:8000
```

## Docker Compose

```bash
docker compose up -d --build
```

Сайт будет доступен на `http://127.0.0.1:8000`. В docker-режиме база SQLite хранится в `./data/calories.db`, Qdrant доступен приложению как `http://qdrant:6333`, Ollama - как `http://ollama:11434`.

Обычный `docker-compose.yml` сам переопределяет `OPENAI_BASE_URL` на `http://ollama:11434/v1`, потому что `localhost` внутри web-контейнера указывает не на Ollama, а на сам web-контейнер.

Запуск всех сервисов в host network mode:

```bash
docker compose -f docker-compose.host.yml up -d --build
```

В host-варианте сайт обращается к Qdrant и Ollama через `localhost`. Этот режим в первую очередь рассчитан на Linux; в Docker Desktop для Windows/macOS поддержка host networking зависит от версии и настроек Docker.

## Личные продукты

Пример описания продукта:

```text
протеин Maxler, 1 порция 30 г: 120 ккал, Б 24, Ж 2, У 3
```

После сохранения обычный ввод вроде:

```text
выпил 1 порцию протеина и 500 мл молока
```

сначала ищет релевантные продукты в SQLite/Qdrant, затем передает найденные КБЖУ в prompt модели как более точный источник.

## Локальная инфраструктура

Для embeddings и векторного поиска можно поднять Ollama и Qdrant:

```bash
docker compose up -d qdrant ollama
```

Ollama доступна на `http://localhost:11434`, Qdrant REST API - на `http://localhost:6333`.

Модель embeddings по умолчанию:

```text
qwen3-embedding:4b
```
