import html
import json
from typing import Any, cast

from telebot import types
from telebot.async_telebot import AsyncTeleBot

from calories_bot.calorie_estimator import CalorieEstimator
from calories_bot.database import (
    AccessRepository,
    MealRepository,
    NutritionSummary,
    ProductRepository,
    ProductRow,
)
from calories_bot.keyboards import (
    access_keyboard,
    main_menu_keyboard,
    products_keyboard,
    profile_keyboard,
)
from calories_bot.messages import (
    HOW_TO_ADD_MEAL_TEXT,
    INVALID_MODEL_JSON_TEXT,
    NO_MEALS_TEXT,
    PHOTO_PROCESSING_TEXT,
    START_DIALOG_TEXT,
    TEXT_FALLBACK_TEXT,
    TEXT_PROCESSING_TEXT,
    UNKNOWN_USER_TEXT,
)
from calories_bot.product_search import ProductSearch

PENDING_AUTH = "auth"
PENDING_PRODUCT_ADD = "product_add"


def register_handlers(
    bot: AsyncTeleBot,
    access: AccessRepository,
    meals: MealRepository,
    products: ProductRepository,
    product_search: ProductSearch,
    estimator: CalorieEstimator,
) -> None:
    pending_actions: dict[int, str] = {}

    @bot.message_handler(commands=["start", "help"])
    async def handle_start(message: types.Message) -> None:
        user = message.from_user
        pass_key = _command_args(message.text)

        if user is None:
            await bot.send_message(message.chat.id, UNKNOWN_USER_TEXT)
            return

        if pass_key:
            authorized = await access.authorize_with_key(user.id, user.username, pass_key)

            if authorized:
                await bot.send_message(message.chat.id, "✅ Доступ открыт.")
                await send_start_dialog(bot, message.chat.id)
                return

            await bot.send_message(
                message.chat.id,
                ACCESS_DENIED_TEXT,
                reply_markup=access_keyboard(),
            )
            return

        if not await access.is_authorized(user.id):
            await bot.send_message(
                message.chat.id,
                ACCESS_REQUIRED_TEXT,
                reply_markup=access_keyboard(),
            )
            return

        await send_start_dialog(bot, message.chat.id)

    @bot.message_handler(commands=["auth"])
    async def handle_auth(message: types.Message) -> None:
        user = message.from_user

        if user is None:
            await bot.send_message(message.chat.id, UNKNOWN_USER_TEXT)
            return

        pass_key = _command_args(message.text)

        if not pass_key:
            pending_actions[user.id] = PENDING_AUTH
            await bot.send_message(message.chat.id, AUTH_PROMPT_TEXT)
            return

        authorized = await access.authorize_with_key(user.id, user.username, pass_key)

        if not authorized:
            await bot.send_message(
                message.chat.id,
                ACCESS_DENIED_TEXT,
                reply_markup=access_keyboard(),
            )
            return

        await bot.send_message(message.chat.id, "✅ Доступ открыт.")
        await send_start_dialog(bot, message.chat.id)

    @bot.message_handler(commands=["today"])
    async def handle_today(message: types.Message) -> None:
        user = message.from_user

        if user is None:
            await bot.send_message(message.chat.id, UNKNOWN_USER_TEXT)
            return

        if not await ensure_authorized(bot, access, message):
            return

        summary = await meals.get_today_nutrition(user.id)
        await bot.send_message(message.chat.id, format_nutrition_summary("📊 Сегодня", summary))

    @bot.message_handler(commands=["total"])
    async def handle_total(message: types.Message) -> None:
        user = message.from_user

        if user is None:
            await bot.send_message(message.chat.id, UNKNOWN_USER_TEXT)
            return

        if not await ensure_authorized(bot, access, message):
            return

        summary = await meals.get_total_nutrition(user.id)
        await bot.send_message(message.chat.id, format_nutrition_summary("📈 Всего", summary))

    @bot.message_handler(commands=["history"])
    async def handle_history(message: types.Message) -> None:
        user = message.from_user

        if user is None:
            await bot.send_message(message.chat.id, UNKNOWN_USER_TEXT)
            return

        if not await ensure_authorized(bot, access, message):
            return

        await send_history(bot, meals, message.chat.id, user.id, "📜 Последние записи:")

    @bot.message_handler(commands=["reset_today"])
    async def handle_reset_today(message: types.Message) -> None:
        user = message.from_user

        if user is None:
            await bot.send_message(message.chat.id, UNKNOWN_USER_TEXT)
            return

        if not await ensure_authorized(bot, access, message):
            return

        deleted = await meals.reset_today(user.id)

        await bot.send_message(
            message.chat.id,
            f"🗑 Удалено сегодняшних записей: <b>{deleted}</b>.",
        )

    @bot.message_handler(commands=["products"])
    async def handle_products(message: types.Message) -> None:
        user = message.from_user

        if user is None:
            await bot.send_message(message.chat.id, UNKNOWN_USER_TEXT)
            return

        if not await ensure_authorized(bot, access, message):
            return

        await send_products(bot, products, message.chat.id, user.id)

    @bot.message_handler(commands=["product_add"])
    async def handle_product_add(message: types.Message) -> None:
        user = message.from_user

        if user is None:
            await bot.send_message(message.chat.id, UNKNOWN_USER_TEXT)
            return

        if not await ensure_authorized(bot, access, message):
            return

        product_description = _command_args(message.text)

        if not product_description:
            await bot.send_message(
                message.chat.id,
                _PRODUCT_ADD_HELP_TEXT,
                reply_markup=profile_keyboard(),
            )
            return

        await add_user_product(
            bot=bot,
            products=products,
            product_search=product_search,
            estimator=estimator,
            chat_id=message.chat.id,
            user_id=user.id,
            product_description=product_description,
        )

    @bot.message_handler(commands=["product_delete"])
    async def handle_product_delete(message: types.Message) -> None:
        user = message.from_user

        if user is None:
            await bot.send_message(message.chat.id, UNKNOWN_USER_TEXT)
            return

        if not await ensure_authorized(bot, access, message):
            return

        product_id_text = _command_args(message.text)

        if not product_id_text or not product_id_text.isdigit():
            await bot.send_message(
                message.chat.id,
                "🧾 Открой список продуктов и нажми кнопку удаления рядом с нужным продуктом.",
                reply_markup=products_keyboard([]),
            )
            return

        product_id = int(product_id_text)
        deleted = await products.delete_product(user.id, product_id)

        if not deleted:
            await bot.send_message(message.chat.id, "🤔 Не нашел такой продукт в твоей базе.")
            return

        try:
            await product_search.delete_product(product_id)
        except Exception:
            pass

        await bot.send_message(message.chat.id, f"🗑 Удалил продукт <b>#{product_id}</b>.")

    @bot.callback_query_handler(func=lambda call: call.data == "main_menu")
    async def callback_main_menu(call: types.CallbackQuery) -> None:
        await bot.answer_callback_query(call.id)
        if not await ensure_callback_authorized(bot, access, call):
            return

        callback_message = _callback_message(call)

        if callback_message is None:
            return

        await bot.edit_message_text(
            START_DIALOG_TEXT,
            chat_id=callback_message.chat.id,
            message_id=callback_message.message_id,
            reply_markup=main_menu_keyboard(),
        )

    @bot.callback_query_handler(func=lambda call: call.data == "auth_prompt")
    async def callback_auth_prompt(call: types.CallbackQuery) -> None:
        await bot.answer_callback_query(call.id)
        callback_message = _callback_message(call)

        if callback_message is None:
            return

        pending_actions[call.from_user.id] = PENDING_AUTH
        await bot.send_message(callback_message.chat.id, AUTH_PROMPT_TEXT)

    @bot.callback_query_handler(func=lambda call: call.data == "how_to_add_meal")
    async def callback_how_to_add_meal(call: types.CallbackQuery) -> None:
        await bot.answer_callback_query(call.id)
        if not await ensure_callback_authorized(bot, access, call):
            return

        callback_message = _callback_message(call)

        if callback_message is None:
            return

        await bot.send_message(
            callback_message.chat.id,
            HOW_TO_ADD_MEAL_TEXT,
            reply_markup=profile_keyboard(),
        )

    @bot.callback_query_handler(func=lambda call: call.data == "product_add_prompt")
    async def callback_product_add_prompt(call: types.CallbackQuery) -> None:
        await bot.answer_callback_query(call.id)
        if not await ensure_callback_authorized(bot, access, call):
            return

        callback_message = _callback_message(call)

        if callback_message is None:
            return

        pending_actions[call.from_user.id] = PENDING_PRODUCT_ADD
        await bot.send_message(
            callback_message.chat.id,
            _PRODUCT_ADD_HELP_TEXT,
            reply_markup=profile_keyboard(),
        )

    @bot.callback_query_handler(func=lambda call: call.data == "today_nutrition")
    async def callback_today_nutrition(call: types.CallbackQuery) -> None:
        await bot.answer_callback_query(call.id)
        if not await ensure_callback_authorized(bot, access, call):
            return

        user_id = call.from_user.id
        summary = await meals.get_today_nutrition(user_id)
        callback_message = _callback_message(call)

        if callback_message is None:
            return

        await bot.send_message(
            callback_message.chat.id,
            format_nutrition_summary("📊 Сегодня", summary),
        )

    @bot.callback_query_handler(func=lambda call: call.data == "history")
    async def callback_history(call: types.CallbackQuery) -> None:
        await bot.answer_callback_query(call.id)
        if not await ensure_callback_authorized(bot, access, call):
            return

        callback_message = _callback_message(call)

        if callback_message is None:
            return

        await send_history(
            bot,
            meals,
            callback_message.chat.id,
            call.from_user.id,
            "📜 <b>Последние записи:</b>",
        )

    @bot.callback_query_handler(func=lambda call: call.data == "products")
    async def callback_products(call: types.CallbackQuery) -> None:
        await bot.answer_callback_query(call.id)
        if not await ensure_callback_authorized(bot, access, call):
            return

        callback_message = _callback_message(call)

        if callback_message is None:
            return

        await send_products(bot, products, callback_message.chat.id, call.from_user.id)

    @bot.callback_query_handler(func=lambda call: str(call.data).startswith("product_delete:"))
    async def callback_product_delete(call: types.CallbackQuery) -> None:
        await bot.answer_callback_query(call.id)
        if not await ensure_callback_authorized(bot, access, call):
            return

        callback_message = _callback_message(call)

        if callback_message is None:
            return

        product_id = _callback_product_id(call.data)

        if product_id is None:
            await bot.send_message(callback_message.chat.id, "🤔 Не понял, какой продукт удалить.")
            return

        deleted = await products.delete_product(call.from_user.id, product_id)

        if not deleted:
            await bot.send_message(callback_message.chat.id, "🤔 Не нашел такой продукт в твоей базе.")
            return

        try:
            await product_search.delete_product(product_id)
        except Exception:
            pass

        await bot.send_message(callback_message.chat.id, f"🗑 Удалил продукт <b>#{product_id}</b>.")
        await send_products(bot, products, callback_message.chat.id, call.from_user.id)

    @bot.callback_query_handler(func=lambda call: call.data == "reset_today")
    async def callback_reset_today(call: types.CallbackQuery) -> None:
        await bot.answer_callback_query(call.id)
        if not await ensure_callback_authorized(bot, access, call):
            return

        user_id = call.from_user.id
        deleted = await meals.reset_today(user_id)
        callback_message = _callback_message(call)

        if callback_message is None:
            return

        await bot.send_message(
            callback_message.chat.id,
            f"🗑 Удалено сегодняшних записей: <b>{deleted}</b>.",
        )

    @bot.message_handler(content_types=["photo"])
    async def handle_photo(message: types.Message) -> None:
        user = message.from_user

        if user is None:
            await bot.send_message(message.chat.id, UNKNOWN_USER_TEXT)
            return

        if not await ensure_authorized(bot, access, message):
            return

        processing_message = await bot.send_message(message.chat.id, PHOTO_PROCESSING_TEXT)

        try:
            relevant_products = (
                await product_search.search_products(
                    products=products,
                    user_id=user.id,
                    query=message.caption,
                )
                if message.caption
                else []
            )
            if not message.photo:
                await bot.edit_message_text(
                    "🤔 Не нашел фото в сообщении.",
                    chat_id=message.chat.id,
                    message_id=processing_message.message_id,
                )
                return

            photo = message.photo[-1]
            file_info = await bot.get_file(photo.file_id)
            image_bytes = await bot.download_file(file_info.file_path)
            result = await estimator.estimate_by_photo(
                image_bytes,
                user_food_details=message.caption,
                user_products=relevant_products,
            )

            await meals.save_meal(
                user_id=user.id,
                username=user.username,
                calories=result["calories"],
                proteins=result["proteins"],
                fats=result["fats"],
                carbs=result["carbs"],
                dish_name=result["dish_name"],
                description=result["description"],
                confidence=result["confidence"],
            )

            today_summary = await meals.get_today_nutrition(user.id)

            answer = format_meal_estimate(
                result=result,
                today_summary=today_summary,
                relevant_products=relevant_products,
            )

            await bot.edit_message_text(
                answer,
                chat_id=message.chat.id,
                message_id=processing_message.message_id,
                reply_markup=profile_keyboard(),
            )

        except json.JSONDecodeError:
            await bot.edit_message_text(
                INVALID_MODEL_JSON_TEXT,
                chat_id=message.chat.id,
                message_id=processing_message.message_id,
            )

        except Exception as exc:
            await bot.edit_message_text(
                f"⚠️ Ошибка при обработке фото:\n<code>{html.escape(str(exc))}</code>",
                chat_id=message.chat.id,
                message_id=processing_message.message_id,
            )

    @bot.message_handler(content_types=["text"])
    async def handle_text(message: types.Message) -> None:
        user = message.from_user
        food_description = message.text.strip() if message.text else ""

        if user is None:
            await bot.send_message(message.chat.id, UNKNOWN_USER_TEXT)
            return

        pending_action = pending_actions.get(user.id)

        if pending_action == PENDING_AUTH:
            pending_actions.pop(user.id, None)
            authorized = await access.authorize_with_key(user.id, user.username, food_description)

            if not authorized:
                await bot.send_message(
                    message.chat.id,
                    ACCESS_DENIED_TEXT,
                    reply_markup=access_keyboard(),
                )
                return

            await bot.send_message(message.chat.id, "✅ Доступ открыт.")
            await send_start_dialog(bot, message.chat.id)
            return

        if not await ensure_authorized(bot, access, message):
            return

        if not food_description:
            await bot.send_message(
                message.chat.id,
                TEXT_FALLBACK_TEXT,
                reply_markup=main_menu_keyboard(),
            )
            return

        product_description = (
            food_description
            if pending_action == PENDING_PRODUCT_ADD
            else _extract_inline_product_add(food_description)
        )

        if product_description:
            pending_actions.pop(user.id, None)
            await add_user_product(
                bot=bot,
                products=products,
                product_search=product_search,
                estimator=estimator,
                chat_id=message.chat.id,
                user_id=user.id,
                product_description=product_description,
            )
            return

        processing_message = await bot.send_message(message.chat.id, TEXT_PROCESSING_TEXT)

        try:
            relevant_products = await product_search.search_products(
                products=products,
                user_id=user.id,
                query=food_description,
            )
            result = await estimator.estimate_by_text(
                food_description,
                user_products=relevant_products,
            )

            await meals.save_meal(
                user_id=user.id,
                username=user.username,
                calories=result["calories"],
                proteins=result["proteins"],
                fats=result["fats"],
                carbs=result["carbs"],
                dish_name=result["dish_name"],
                description=result["description"],
                confidence=result["confidence"],
            )

            today_summary = await meals.get_today_nutrition(user.id)

            answer = format_meal_estimate(
                result=result,
                today_summary=today_summary,
                relevant_products=relevant_products,
            )

            await bot.edit_message_text(
                answer,
                chat_id=message.chat.id,
                message_id=processing_message.message_id,
                reply_markup=profile_keyboard(),
            )

        except json.JSONDecodeError:
            await bot.edit_message_text(
                INVALID_MODEL_JSON_TEXT,
                chat_id=message.chat.id,
                message_id=processing_message.message_id,
            )

        except Exception as exc:
            await bot.edit_message_text(
                f"⚠️ Ошибка при обработке описания:\n<code>{html.escape(str(exc))}</code>",
                chat_id=message.chat.id,
                message_id=processing_message.message_id,
            )


async def send_start_dialog(bot: AsyncTeleBot, chat_id: int) -> None:
    await bot.send_message(
        chat_id,
        START_DIALOG_TEXT,
        reply_markup=main_menu_keyboard(),
    )


async def ensure_authorized(
    bot: AsyncTeleBot,
    access: AccessRepository,
    message: types.Message,
) -> bool:
    user = message.from_user

    if user is None:
        await bot.send_message(message.chat.id, UNKNOWN_USER_TEXT)
        return False

    if await access.is_authorized(user.id):
        return True

    await bot.send_message(
        message.chat.id,
        ACCESS_REQUIRED_TEXT,
        reply_markup=access_keyboard(),
    )
    return False


async def ensure_callback_authorized(
    bot: AsyncTeleBot,
    access: AccessRepository,
    call: types.CallbackQuery,
) -> bool:
    if await access.is_authorized(call.from_user.id):
        return True

    callback_message = _callback_message(call)

    if callback_message is not None:
        await bot.send_message(
            callback_message.chat.id,
            ACCESS_REQUIRED_TEXT,
            reply_markup=access_keyboard(),
        )

    return False


async def add_user_product(
    bot: AsyncTeleBot,
    products: ProductRepository,
    product_search: ProductSearch,
    estimator: CalorieEstimator,
    chat_id: int,
    user_id: int,
    product_description: str,
) -> None:
    processing_message = await bot.send_message(chat_id, "🧾 Запоминаю продукт...")

    try:
        parsed = await estimator.parse_user_product(product_description)
        product = await products.save_product(
            user_id=user_id,
            name=parsed["name"],
            serving=parsed["serving"],
            calories=parsed["calories"],
            proteins=parsed["proteins"],
            fats=parsed["fats"],
            carbs=parsed["carbs"],
            aliases=parsed["aliases"],
            notes=parsed["notes"],
        )

        index_warning = ""

        try:
            await product_search.index_product(user_id, product)
        except Exception as exc:
            index_warning = (
                "\n\n⚠️ Сохранил в SQLite, но не смог обновить Qdrant-индекс: "
                f"<code>{html.escape(str(exc))}</code>"
            )

        await bot.edit_message_text(
            f"{format_product_saved(product)}{index_warning}",
            chat_id=chat_id,
            message_id=processing_message.message_id,
            reply_markup=profile_keyboard(),
        )

    except json.JSONDecodeError:
        await bot.edit_message_text(
            INVALID_MODEL_JSON_TEXT,
            chat_id=chat_id,
            message_id=processing_message.message_id,
        )

    except Exception as exc:
        await bot.edit_message_text(
            f"⚠️ Не смог сохранить продукт:\n<code>{html.escape(str(exc))}</code>",
            chat_id=chat_id,
            message_id=processing_message.message_id,
        )


async def send_history(
    bot: AsyncTeleBot,
    meals: MealRepository,
    chat_id: int,
    user_id: int,
    title: str,
) -> None:
    rows = await meals.get_recent_meals(user_id)

    if not rows:
        await bot.send_message(chat_id, NO_MEALS_TEXT)
        return

    lines = [title]

    for row in rows:
        lines.append(
            (
                f"- {html.escape(row['dish_name'])}: <b>{row['calories']} ккал</b>, "
                f"Б {row['proteins']} г / Ж {row['fats']} г / У {row['carbs']} г"
            )
        )

    await bot.send_message(chat_id, "\n".join(lines))


async def send_products(
    bot: AsyncTeleBot,
    products: ProductRepository,
    chat_id: int,
    user_id: int,
) -> None:
    rows = await products.list_products(user_id)

    if not rows:
        await bot.send_message(
            chat_id,
            "🧾 В твоей базе пока нет продуктов.",
            reply_markup=products_keyboard([]),
        )
        return

    lines = ["🧾 <b>Твои продукты:</b>"]

    for product in rows:
        lines.append(format_product_line(product))

    await bot.send_message(
        chat_id,
        "\n".join(lines),
        reply_markup=products_keyboard([product["id"] for product in rows]),
    )


def format_nutrition_summary(title: str, summary: NutritionSummary) -> str:
    return f"""
<b>{html.escape(title)}</b>
🔥 Калории: <b>{summary["calories"]} ккал</b>
🥩 Белки: <b>{summary["proteins"]} г</b>
🥑 Жиры: <b>{summary["fats"]} г</b>
🍚 Углеводы: <b>{summary["carbs"]} г</b>
""".strip()


def format_meal_estimate(
    result: dict[str, Any],
    today_summary: NutritionSummary,
    relevant_products: list[ProductRow],
) -> str:
    relevant_products_text = format_relevant_products(relevant_products)

    return f"""
🍽 Блюдо: <b>{html.escape(result["dish_name"])}</b>

🔥 Калории: <b>{result["calories"]} ккал</b>
🥩 Белки: <b>{result["proteins"]} г</b>
🥑 Жиры: <b>{result["fats"]} г</b>
🍚 Углеводы: <b>{result["carbs"]} г</b>
🎯 Уверенность: <b>{html.escape(result["confidence"])}</b>

{html.escape(result["description"])}
{f"{chr(10)}{chr(10)}{relevant_products_text}" if relevant_products_text else ""}

{format_nutrition_summary("📊 Сегодня всего", today_summary)}
""".strip()


def format_relevant_products(products: list[ProductRow]) -> str:
    if not products:
        return ""

    lines = ["🔎 <b>Подсказки из твоей базы:</b>"]

    for product in products:
        lines.append(
            (
                f"- #{product['id']} {html.escape(product['name'])}, "
                f"{html.escape(product['serving'])}: "
                f"{product['calories']} ккал, "
                f"Б {product['proteins']} / Ж {product['fats']} / У {product['carbs']}"
            )
        )

    return "\n".join(lines)


def format_product_saved(product: ProductRow) -> str:
    return f"""
✅ Сохранил продукт <b>#{product["id"]}</b>

{format_product_line(product)}
""".strip()


def format_product_line(product: ProductRow) -> str:
    aliases = f"\n  Алиасы: {html.escape(product['aliases'])}" if product["aliases"] else ""
    notes = f"\n  Заметки: {html.escape(product['notes'])}" if product["notes"] else ""

    return (
        f"#{product['id']} <b>{html.escape(product['name'])}</b>\n"
        f"  Порция: {html.escape(product['serving'])}\n"
        f"  КБЖУ: {product['calories']} ккал, "
        f"Б {product['proteins']} г / Ж {product['fats']} г / У {product['carbs']} г"
        f"{aliases}{notes}"
    )


def _command_args(text: str | None) -> str:
    if not text:
        return ""

    parts = text.split(maxsplit=1)
    return parts[1].strip() if len(parts) > 1 else ""


def _extract_inline_product_add(text: str) -> str:
    lowered = text.lower().strip()
    prefixes = (
        "запомни продукт:",
        "запомни продукт",
        "добавь продукт:",
        "добавь продукт",
        "сохрани продукт:",
        "сохрани продукт",
    )

    for prefix in prefixes:
        if lowered.startswith(prefix):
            return text[len(prefix) :].strip(" :\n\t")

    return ""


_PRODUCT_ADD_HELP_TEXT = """
🧾 Напиши продукт одним сообщением.

Например:
<code>протеин Maxler, 1 порция 30 г: 120 ккал, Б 24, Ж 2, У 3</code>

Еще пример:
<code>молоко 2.5%, на 100 мл 52 ккал, Б 3, Ж 2.5, У 4.7</code>
""".strip()

ACCESS_REQUIRED_TEXT = """
🔒 Доступ закрыт.

Нажми кнопку ниже и отправь pass key следующим сообщением.
""".strip()

ACCESS_DENIED_TEXT = "🔒 Ключ не найден, уже использован или отозван."

AUTH_PROMPT_TEXT = "🔑 Отправь pass key одним сообщением."


def _callback_product_id(callback_data: str | None) -> int | None:
    if not callback_data:
        return None

    _, _, product_id_text = callback_data.partition(":")

    if not product_id_text.isdigit():
        return None

    return int(product_id_text)


def _callback_message(call: types.CallbackQuery) -> Any | None:
    if call.message is None:
        return None

    return cast(Any, call.message)
