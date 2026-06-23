import asyncio
from typing import Any, cast

from telebot import asyncio_helper
from telebot.async_telebot import AsyncTeleBot

from calories_bot.calorie_estimator import CalorieEstimator
from calories_bot.config import load_settings
from calories_bot.database import AccessRepository, MealRepository, ProductRepository
from calories_bot.handlers import register_handlers
from calories_bot.product_search import ProductSearch


async def main() -> None:
    settings = load_settings()

    if settings.telegram_proxy:
        cast(Any, asyncio_helper).proxy = settings.telegram_proxy

    bot = AsyncTeleBot(settings.telegram_bot_token, parse_mode="HTML")
    access = AccessRepository(settings.db_path)
    meals = MealRepository(settings.db_path)
    products = ProductRepository(settings.db_path)
    product_search = ProductSearch(
        qdrant_url=settings.qdrant_url,
        ollama_base_url=settings.ollama_base_url,
        embedding_model=settings.embedding_model,
        collection_name=settings.qdrant_collection,
    )
    estimator = CalorieEstimator(
        api_key=settings.openai_api_key,
        base_url=settings.openai_base_url,
        model=settings.openai_model,
    )

    register_handlers(bot, access, meals, products, product_search, estimator)

    await access.init()
    await meals.init()
    await products.init()
    print("Bot started")

    try:
        await bot.infinity_polling(
            skip_pending=True,
            timeout=60,
            request_timeout=120,
        )
    finally:
        await bot.close_session()


def run() -> None:
    asyncio.run(main())
