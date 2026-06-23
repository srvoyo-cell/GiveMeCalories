FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY pyproject.toml uv.lock ./
COPY calories_bot ./calories_bot
COPY main.py ./

RUN uv sync --frozen --no-dev

CMD ["uv", "run", "calories-bot"]
