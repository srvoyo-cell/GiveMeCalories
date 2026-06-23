from telebot import types


def access_keyboard() -> types.InlineKeyboardMarkup:
    keyboard = types.InlineKeyboardMarkup(row_width=1)
    keyboard.add(
        types.InlineKeyboardButton(
            text="🔑 Ввести ключ",
            callback_data="auth_prompt",
        )
    )
    return keyboard


def main_menu_keyboard() -> types.InlineKeyboardMarkup:
    keyboard = types.InlineKeyboardMarkup(row_width=1)

    keyboard.add(
        types.InlineKeyboardButton(
            text="📷 Добавить блюдо",
            callback_data="how_to_add_meal",
        ),
        types.InlineKeyboardButton(
            text="📊 Мой день",
            callback_data="today_nutrition",
        ),
        types.InlineKeyboardButton(
            text="📜 История",
            callback_data="history",
        ),
        types.InlineKeyboardButton(
            text="🧾 Мои продукты",
            callback_data="products",
        ),
        types.InlineKeyboardButton(
            text="➕ Добавить продукт",
            callback_data="product_add_prompt",
        ),
    )

    return keyboard


def profile_keyboard() -> types.InlineKeyboardMarkup:
    keyboard = types.InlineKeyboardMarkup(row_width=1)

    keyboard.add(
        types.InlineKeyboardButton(
            text="📊 Мой день",
            callback_data="today_nutrition",
        ),
        types.InlineKeyboardButton(
            text="📜 История",
            callback_data="history",
        ),
        types.InlineKeyboardButton(
            text="🧾 Мои продукты",
            callback_data="products",
        ),
        types.InlineKeyboardButton(
            text="➕ Добавить продукт",
            callback_data="product_add_prompt",
        ),
        types.InlineKeyboardButton(
            text="🗑 Сбросить сегодня",
            callback_data="reset_today",
        ),
        types.InlineKeyboardButton(
            text="⬅️ В меню",
            callback_data="main_menu",
        ),
    )

    return keyboard


def products_keyboard(product_ids: list[int]) -> types.InlineKeyboardMarkup:
    keyboard = types.InlineKeyboardMarkup(row_width=1)

    keyboard.add(
        types.InlineKeyboardButton(
            text="➕ Добавить продукт",
            callback_data="product_add_prompt",
        )
    )

    for product_id in product_ids:
        keyboard.add(
            types.InlineKeyboardButton(
                text=f"🗑 Удалить #{product_id}",
                callback_data=f"product_delete:{product_id}",
            )
        )

    keyboard.add(
        types.InlineKeyboardButton(
            text="⬅️ В меню",
            callback_data="main_menu",
        )
    )

    return keyboard
