from datetime import datetime, timezone
import hashlib
from typing import Any, TypedDict

import aiosqlite


class NutritionSummary(TypedDict):
    calories: int
    proteins: int
    fats: int
    carbs: int


class MealRow(TypedDict):
    dish_name: str
    calories: int
    proteins: int
    fats: int
    carbs: int
    created_at: str


class ProductRow(TypedDict):
    id: int
    name: str
    serving: str
    calories: int
    proteins: int
    fats: int
    carbs: int
    aliases: str | None
    notes: str | None
    created_at: str
    updated_at: str


class AccessKeyRow(TypedDict):
    id: int
    label: str | None
    created_at: str
    used_by_user_id: int | None
    used_at: str | None
    revoked_at: str | None


class MealRepository:
    def __init__(self, db_path: str) -> None:
        self._db_path = db_path

    async def init(self) -> None:
        async with aiosqlite.connect(self._db_path) as conn:
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS meals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    username TEXT,
                    calories INTEGER NOT NULL,
                    proteins INTEGER NOT NULL DEFAULT 0,
                    fats INTEGER NOT NULL DEFAULT 0,
                    carbs INTEGER NOT NULL DEFAULT 0,
                    dish_name TEXT NOT NULL,
                    description TEXT,
                    confidence TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            await self._ensure_nutrition_columns(conn)
            await conn.commit()

    async def save_meal(
        self,
        user_id: int,
        username: str | None,
        calories: int,
        proteins: int,
        fats: int,
        carbs: int,
        dish_name: str,
        description: str | None,
        confidence: str | None,
    ) -> None:
        created_at = datetime.now(timezone.utc).isoformat()

        async with aiosqlite.connect(self._db_path) as conn:
            await conn.execute(
                """
                INSERT INTO meals (
                    user_id,
                    username,
                    calories,
                    proteins,
                    fats,
                    carbs,
                    dish_name,
                    description,
                    confidence,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    username,
                    calories,
                    proteins,
                    fats,
                    carbs,
                    dish_name,
                    description,
                    confidence,
                    created_at,
                ),
            )
            await conn.commit()

    async def get_total_nutrition(self, user_id: int) -> NutritionSummary:
        return await self._get_nutrition_summary(
            user_id=user_id,
            date_filter=None,
        )

    async def get_today_nutrition(self, user_id: int) -> NutritionSummary:
        today = datetime.now(timezone.utc).date().isoformat()
        return await self._get_nutrition_summary(
            user_id=user_id,
            date_filter=today,
        )

    async def reset_today(self, user_id: int) -> int:
        today = datetime.now(timezone.utc).date().isoformat()

        async with aiosqlite.connect(self._db_path) as conn:
            cursor = await conn.execute(
                """
                DELETE FROM meals
                WHERE user_id = ?
                  AND DATE(created_at) = DATE(?)
                """,
                (user_id, today),
            )
            await conn.commit()

        return cursor.rowcount

    async def get_recent_meals(self, user_id: int, limit: int = 5) -> list[MealRow]:
        async with aiosqlite.connect(self._db_path) as conn:
            cursor = await conn.execute(
                """
                SELECT dish_name, calories, proteins, fats, carbs, created_at
                FROM meals
                WHERE user_id = ?
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (user_id, limit),
            )
            rows = await cursor.fetchall()

        return [
            {
                "dish_name": str(row[0]),
                "calories": int(row[1]),
                "proteins": int(row[2]),
                "fats": int(row[3]),
                "carbs": int(row[4]),
                "created_at": str(row[5]),
            }
            for row in rows
        ]

    async def _get_nutrition_summary(
        self,
        user_id: int,
        date_filter: str | None,
    ) -> NutritionSummary:
        where_date = "AND DATE(created_at) = DATE(?)" if date_filter else ""
        params: tuple[int] | tuple[int, str] = (user_id,) if date_filter is None else (user_id, date_filter)

        async with aiosqlite.connect(self._db_path) as conn:
            cursor = await conn.execute(
                f"""
                SELECT
                    COALESCE(SUM(calories), 0),
                    COALESCE(SUM(proteins), 0),
                    COALESCE(SUM(fats), 0),
                    COALESCE(SUM(carbs), 0)
                FROM meals
                WHERE user_id = ?
                {where_date}
                """,
                params,
            )
            row = await cursor.fetchone()

        if row is None:
            raise RuntimeError("Failed to load nutrition summary")

        return {
            "calories": int(row[0]),
            "proteins": int(row[1]),
            "fats": int(row[2]),
            "carbs": int(row[3]),
        }

    async def _ensure_nutrition_columns(self, conn: aiosqlite.Connection) -> None:
        cursor = await conn.execute("PRAGMA table_info(meals)")
        existing_columns = {str(row[1]) for row in await cursor.fetchall()}

        for column in ("proteins", "fats", "carbs"):
            if column not in existing_columns:
                await conn.execute(
                    f"ALTER TABLE meals ADD COLUMN {column} INTEGER NOT NULL DEFAULT 0"
                )


class ProductRepository:
    def __init__(self, db_path: str) -> None:
        self._db_path = db_path

    async def init(self) -> None:
        async with aiosqlite.connect(self._db_path) as conn:
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS user_products (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    serving TEXT NOT NULL,
                    calories INTEGER NOT NULL,
                    proteins INTEGER NOT NULL,
                    fats INTEGER NOT NULL,
                    carbs INTEGER NOT NULL,
                    aliases TEXT,
                    notes TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            await conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_user_products_user_id
                ON user_products (user_id)
                """
            )
            await conn.commit()

    async def save_product(
        self,
        user_id: int,
        name: str,
        serving: str,
        calories: int,
        proteins: int,
        fats: int,
        carbs: int,
        aliases: str | None = None,
        notes: str | None = None,
    ) -> ProductRow:
        now = datetime.now(timezone.utc).isoformat()

        async with aiosqlite.connect(self._db_path) as conn:
            cursor = await conn.execute(
                """
                INSERT INTO user_products (
                    user_id,
                    name,
                    serving,
                    calories,
                    proteins,
                    fats,
                    carbs,
                    aliases,
                    notes,
                    created_at,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    name,
                    serving,
                    calories,
                    proteins,
                    fats,
                    carbs,
                    aliases,
                    notes,
                    now,
                    now,
                ),
            )
            await conn.commit()

            if cursor.lastrowid is None:
                raise RuntimeError("Failed to save user product")

            product_id = int(cursor.lastrowid)

        return {
            "id": product_id,
            "name": name,
            "serving": serving,
            "calories": calories,
            "proteins": proteins,
            "fats": fats,
            "carbs": carbs,
            "aliases": aliases,
            "notes": notes,
            "created_at": now,
            "updated_at": now,
        }

    async def list_products(self, user_id: int, limit: int = 30) -> list[ProductRow]:
        async with aiosqlite.connect(self._db_path) as conn:
            cursor = await conn.execute(
                """
                SELECT
                    id,
                    name,
                    serving,
                    calories,
                    proteins,
                    fats,
                    carbs,
                    aliases,
                    notes,
                    created_at,
                    updated_at
                FROM user_products
                WHERE user_id = ?
                ORDER BY updated_at DESC, id DESC
                LIMIT ?
                """,
                (user_id, limit),
            )
            rows = await cursor.fetchall()

        return [_product_from_row(row) for row in rows]

    async def get_products_by_ids(
        self,
        user_id: int,
        product_ids: list[int],
    ) -> list[ProductRow]:
        if not product_ids:
            return []

        placeholders = ", ".join("?" for _ in product_ids)

        async with aiosqlite.connect(self._db_path) as conn:
            cursor = await conn.execute(
                f"""
                SELECT
                    id,
                    name,
                    serving,
                    calories,
                    proteins,
                    fats,
                    carbs,
                    aliases,
                    notes,
                    created_at,
                    updated_at
                FROM user_products
                WHERE user_id = ?
                  AND id IN ({placeholders})
                """,
                (user_id, *product_ids),
            )
            rows = await cursor.fetchall()

        products_by_id = {}

        for row in rows:
            product = _product_from_row(row)
            products_by_id[product["id"]] = product

        return [products_by_id[product_id] for product_id in product_ids if product_id in products_by_id]

    async def search_products_keyword(
        self,
        user_id: int,
        query: str,
        limit: int = 5,
    ) -> list[ProductRow]:
        words = [word.strip().lower() for word in query.split() if len(word.strip()) >= 3]

        if not words:
            return []

        where_parts = []
        params: list[object] = [user_id]

        for word in words[:8]:
            like = f"%{word}%"
            where_parts.append(
                """
                (
                    LOWER(name) LIKE ?
                    OR LOWER(COALESCE(aliases, '')) LIKE ?
                    OR LOWER(COALESCE(notes, '')) LIKE ?
                )
                """
            )
            params.extend([like, like, like])

        params.append(limit)

        async with aiosqlite.connect(self._db_path) as conn:
            cursor = await conn.execute(
                f"""
                SELECT
                    id,
                    name,
                    serving,
                    calories,
                    proteins,
                    fats,
                    carbs,
                    aliases,
                    notes,
                    created_at,
                    updated_at
                FROM user_products
                WHERE user_id = ?
                  AND ({" OR ".join(where_parts)})
                ORDER BY updated_at DESC, id DESC
                LIMIT ?
                """,
                tuple(params),
            )
            rows = await cursor.fetchall()

        return [_product_from_row(row) for row in rows]

    async def delete_product(self, user_id: int, product_id: int) -> bool:
        async with aiosqlite.connect(self._db_path) as conn:
            cursor = await conn.execute(
                """
                DELETE FROM user_products
                WHERE user_id = ?
                  AND id = ?
                """,
                (user_id, product_id),
            )
            await conn.commit()

        return cursor.rowcount > 0


def _product_from_row(row: Any) -> ProductRow:
    return {
        "id": int(row[0]),
        "name": str(row[1]),
        "serving": str(row[2]),
        "calories": int(row[3]),
        "proteins": int(row[4]),
        "fats": int(row[5]),
        "carbs": int(row[6]),
        "aliases": None if row[7] is None else str(row[7]),
        "notes": None if row[8] is None else str(row[8]),
        "created_at": str(row[9]),
        "updated_at": str(row[10]),
    }


class AccessRepository:
    def __init__(self, db_path: str) -> None:
        self._db_path = db_path

    async def init(self) -> None:
        async with aiosqlite.connect(self._db_path) as conn:
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS pass_keys (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    key_hash TEXT NOT NULL UNIQUE,
                    label TEXT,
                    created_at TEXT NOT NULL,
                    used_by_user_id INTEGER,
                    used_at TEXT,
                    revoked_at TEXT
                )
                """
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS authorized_users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    pass_key_id INTEGER,
                    authorized_at TEXT NOT NULL
                )
                """
            )
            await conn.commit()

    async def is_authorized(self, user_id: int) -> bool:
        async with aiosqlite.connect(self._db_path) as conn:
            cursor = await conn.execute(
                """
                SELECT 1
                FROM authorized_users
                WHERE user_id = ?
                LIMIT 1
                """,
                (user_id,),
            )
            row = await cursor.fetchone()

        return row is not None

    async def authorize_with_key(
        self,
        user_id: int,
        username: str | None,
        pass_key: str,
    ) -> bool:
        key_hash = hash_pass_key(pass_key)
        now = datetime.now(timezone.utc).isoformat()

        async with aiosqlite.connect(self._db_path) as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cursor = await conn.execute(
                """
                SELECT id
                FROM pass_keys
                WHERE key_hash = ?
                  AND used_by_user_id IS NULL
                  AND revoked_at IS NULL
                LIMIT 1
                """,
                (key_hash,),
            )
            row = await cursor.fetchone()

            if row is None:
                await conn.rollback()
                return False

            pass_key_id = int(row[0])
            await conn.execute(
                """
                UPDATE pass_keys
                SET used_by_user_id = ?,
                    used_at = ?
                WHERE id = ?
                """,
                (user_id, now, pass_key_id),
            )
            await conn.execute(
                """
                INSERT INTO authorized_users (
                    user_id,
                    username,
                    pass_key_id,
                    authorized_at
                )
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    username = excluded.username,
                    pass_key_id = excluded.pass_key_id,
                    authorized_at = excluded.authorized_at
                """,
                (user_id, username, pass_key_id, now),
            )
            await conn.commit()

        return True


def hash_pass_key(pass_key: str) -> str:
    normalized = pass_key.strip()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()
