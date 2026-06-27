from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from give_me_calories.calorie_estimator import CalorieEstimator
from give_me_calories.config import Settings, load_settings
from give_me_calories.database import MealRepository, ProductRepository
from give_me_calories.product_search import ProductSearch


WEB_USER_ID = 1
WEB_USERNAME = "web"
STATIC_DIR = Path(__file__).with_name("web_static")
MAX_JSON_BYTES = 12 * 1024 * 1024


class UserFacingError(RuntimeError):
    pass


@dataclass
class AppServices:
    settings: Settings
    meals: MealRepository
    products: ProductRepository
    product_search: ProductSearch
    estimator: CalorieEstimator | None = None

    async def init(self) -> None:
        await self.meals.init()
        await self.products.init()

    def get_estimator(self) -> CalorieEstimator:
        if self.estimator is not None:
            return self.estimator

        if not self.settings.openai_api_key:
            raise UserFacingError("Добавьте OPENAI_API_KEY в .env, чтобы считать КБЖУ.")

        self.estimator = CalorieEstimator(
            api_key=self.settings.openai_api_key,
            base_url=self.settings.openai_base_url,
            model=self.settings.openai_model,
        )
        return self.estimator


class CaloriesServer(ThreadingHTTPServer):
    services: AppServices


class RequestHandler(BaseHTTPRequestHandler):
    server: CaloriesServer

    def do_GET(self) -> None:
        if self.path == "/" or self.path == "/index.html":
            self._send_static_file(STATIC_DIR / "index.html")
            return

        if self.path == "/api/dashboard":
            self._run_json(self._dashboard())
            return

        if self.path == "/api/health":
            self._send_json({"ok": True})
            return

        if self.path.startswith("/assets/"):
            relative_path = unquote(self.path.removeprefix("/assets/"))
            self._send_static_file(STATIC_DIR / "assets" / relative_path)
            return

        self._send_error(HTTPStatus.NOT_FOUND, "Страница не найдена.")

    def do_POST(self) -> None:
        if self.path == "/api/estimate":
            self._run_json(self._estimate())
            return

        if self.path == "/api/products":
            self._run_json(self._add_product())
            return

        if self.path == "/api/reset-today":
            self._run_json(self._reset_today())
            return

        self._send_error(HTTPStatus.NOT_FOUND, "Маршрут не найден.")

    def do_DELETE(self) -> None:
        if self.path.startswith("/api/products/"):
            product_id = self.path.removeprefix("/api/products/")
            self._run_json(self._delete_product(product_id))
            return

        self._send_error(HTTPStatus.NOT_FOUND, "Маршрут не найден.")

    async def _dashboard(self) -> dict[str, Any]:
        return await self._dashboard_payload()

    async def _estimate(self) -> dict[str, Any]:
        payload = self._read_json()
        description = str(payload.get("description") or "").strip()
        image_data = str(payload.get("imageData") or "").strip()

        if not description and not image_data:
            raise UserFacingError("Добавьте описание или фото блюда.")

        services = self.server.services
        estimator = services.get_estimator()
        user_products = []

        if description:
            user_products = await services.product_search.search_products(
                products=services.products,
                user_id=WEB_USER_ID,
                query=description,
                limit=5,
            )

        if image_data:
            estimate = await estimator.estimate_by_photo(
                image_bytes=_decode_data_url(image_data),
                user_food_details=description or None,
                user_products=user_products,
            )
        else:
            estimate = await estimator.estimate_by_text(
                food_description=description,
                user_products=user_products,
            )

        await services.meals.save_meal(
            user_id=WEB_USER_ID,
            username=WEB_USERNAME,
            calories=int(estimate["calories"]),
            proteins=int(estimate["proteins"]),
            fats=int(estimate["fats"]),
            carbs=int(estimate["carbs"]),
            dish_name=str(estimate["dish_name"]),
            description=str(estimate["description"]),
            confidence=str(estimate["confidence"]),
        )

        return {
            "estimate": estimate,
            "matchedProducts": user_products,
            "dashboard": await self._dashboard_payload(),
        }

    async def _add_product(self) -> dict[str, Any]:
        payload = self._read_json()
        description = str(payload.get("description") or "").strip()

        if not description:
            raise UserFacingError("Добавьте описание продукта.")

        services = self.server.services
        parsed = await services.get_estimator().parse_user_product(description)
        product = await services.products.save_product(
            user_id=WEB_USER_ID,
            name=str(parsed["name"]),
            serving=str(parsed["serving"]),
            calories=int(parsed["calories"]),
            proteins=int(parsed["proteins"]),
            fats=int(parsed["fats"]),
            carbs=int(parsed["carbs"]),
            aliases=parsed.get("aliases"),
            notes=parsed.get("notes"),
        )

        try:
            await services.product_search.index_product(WEB_USER_ID, product)
        except Exception:
            pass

        return {
            "product": product,
            "dashboard": await self._dashboard_payload(),
        }

    async def _delete_product(self, product_id_text: str) -> dict[str, Any]:
        if not product_id_text.isdigit():
            raise UserFacingError("Некорректный ID продукта.")

        product_id = int(product_id_text)
        services = self.server.services
        deleted = await services.products.delete_product(WEB_USER_ID, product_id)

        if deleted:
            try:
                await services.product_search.delete_product(product_id)
            except Exception:
                pass

        return {
            "deleted": deleted,
            "dashboard": await self._dashboard_payload(),
        }

    async def _reset_today(self) -> dict[str, Any]:
        deleted = await self.server.services.meals.reset_today(WEB_USER_ID)
        return {
            "deleted": deleted,
            "dashboard": await self._dashboard_payload(),
        }

    async def _dashboard_payload(self) -> dict[str, Any]:
        services = self.server.services
        today, total, recent, products = await asyncio.gather(
            services.meals.get_today_nutrition(WEB_USER_ID),
            services.meals.get_total_nutrition(WEB_USER_ID),
            services.meals.get_recent_meals(WEB_USER_ID, limit=8),
            services.products.list_products(WEB_USER_ID, limit=24),
        )
        return {
            "today": today,
            "total": total,
            "recentMeals": recent,
            "products": products,
        }

    def _run_json(self, coroutine: Any) -> None:
        try:
            payload = asyncio.run(coroutine)
        except UserFacingError as exc:
            self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
        except json.JSONDecodeError:
            self._send_json({"error": "Не удалось прочитать JSON."}, status=HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self.log_error("Request failed: %s", exc)
            self._send_json(
                {"error": "Что-то пошло не так. Проверьте настройки и попробуйте снова."},
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )
        else:
            self._send_json(payload)

    def _read_json(self) -> dict[str, Any]:
        content_length = int(self.headers.get("Content-Length", "0"))

        if content_length <= 0:
            return {}

        if content_length > MAX_JSON_BYTES:
            raise UserFacingError("Файл слишком большой. Попробуйте фото до 10 МБ.")

        raw_body = self.rfile.read(content_length)
        data = json.loads(raw_body.decode("utf-8"))

        if not isinstance(data, dict):
            raise UserFacingError("Ожидался JSON-объект.")

        return data

    def _send_static_file(self, path: Path) -> None:
        resolved = path.resolve()
        static_root = STATIC_DIR.resolve()

        if not resolved.is_file() or static_root not in resolved.parents and resolved != static_root:
            self._send_error(HTTPStatus.NOT_FOUND, "Файл не найден.")
            return

        content_type = _content_type(resolved)
        body = resolved.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, payload: dict[str, Any], status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_error(self, status: HTTPStatus, message: str) -> None:
        self._send_json({"error": message}, status=status)

    def log_message(self, format: str, *args: Any) -> None:
        print(f"{self.address_string()} - {format % args}")


def create_services(settings: Settings) -> AppServices:
    return AppServices(
        settings=settings,
        meals=MealRepository(settings.db_path),
        products=ProductRepository(settings.db_path),
        product_search=ProductSearch(
            qdrant_url=settings.qdrant_url,
            ollama_base_url=settings.ollama_base_url,
            embedding_model=settings.embedding_model,
            collection_name=settings.qdrant_collection,
        ),
    )


def run() -> None:
    settings = load_settings()
    services = create_services(settings)
    asyncio.run(services.init())

    server = CaloriesServer((settings.host, settings.port), RequestHandler)
    server.services = services

    print(f"GiveMeCalories is running at http://{settings.host}:{settings.port}")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def _decode_data_url(data_url: str) -> bytes:
    if "," in data_url:
        header, encoded = data_url.split(",", 1)
        if ";base64" not in header:
            raise UserFacingError("Фото должно быть передано в base64.")
    else:
        encoded = data_url

    try:
        return base64.b64decode(encoded, validate=True)
    except ValueError as exc:
        raise UserFacingError("Не удалось прочитать фото.") from exc


def _content_type(path: Path) -> str:
    suffix = path.suffix.lower()
    return {
        ".html": "text/html; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".js": "text/javascript; charset=utf-8",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".svg": "image/svg+xml",
    }.get(suffix, "application/octet-stream")
