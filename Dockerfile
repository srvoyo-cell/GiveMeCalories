FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY pyproject.toml uv.lock ./
COPY give_me_calories ./give_me_calories
COPY main.py ./

RUN uv sync --frozen --no-dev

CMD ["uv", "run", "--no-sync", "give-me-calories"]
