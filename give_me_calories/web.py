from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
from pathlib import Path
import time
from typing import Any
from urllib.parse import unquote
import uuid

from give_me_calories.calorie_estimator import CalorieEstimator
from give_me_calories.config import Settings, load_settings
from give_me_calories.database import MealRepository, ProductRepository
from give_me_calories.product_search import ProductSearch


WEB_USER_ID = 1
WEB_USERNAME = "web"
STATIC_DIR = Path(__file__).with_name("web_static")
MAX_JSON_BYTES = 12 * 1024 * 1024
LOG_PREVIEW_CHARS = 180

logger = logging.getLogger("give_me_calories.web")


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
        logger.info("Initializing repositories db_path=%s", self.settings.db_path)
        await self.meals.init()
        await self.products.init()
        logger.info("Repositories initialized")

    def get_estimator(self) -> CalorieEstimator:
        if self.estimator is not None:
            logger.debug("Reusing CalorieEstimator model=%s", self.settings.openai_model)
            return self.estimator

        if not self.settings.openai_api_key:
            logger.warning("OpenAI API key is not configured")
            raise UserFacingError("Добавьте OPENAI_API_KEY в .env, чтобы считать КБЖУ.")

        logger.info(
            "Creating CalorieEstimator model=%s base_url=%s",
            self.settings.openai_model,
            self.settings.openai_base_url or "default",
        )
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
    _request_id: str
    _request_started_at: float
    _response_status: int
    _response_bytes: int

    def do_GET(self) -> None:
        self._handle_request(self._route_get)

    def do_POST(self) -> None:
        self._handle_request(self._route_post)

    def do_DELETE(self) -> None:
        self._handle_request(self._route_delete)

    def _route_get(self) -> None:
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

    def _route_post(self) -> None:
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

    def _route_delete(self) -> None:
        if self.path.startswith("/api/products/"):
            product_id = self.path.removeprefix("/api/products/")
            self._run_json(self._delete_product(product_id))
            return

        self._send_error(HTTPStatus.NOT_FOUND, "Маршрут не найден.")

    async def _dashboard(self) -> dict[str, Any]:
        logger.debug(
            "Dashboard requested request_id=%s user_id=%s",
            self._request_id,
            WEB_USER_ID,
        )
        payload = await self._dashboard_payload()
        logger.info(
            "Dashboard loaded request_id=%s recent_meals=%s products=%s today_calories=%s",
            self._request_id,
            len(payload["recentMeals"]),
            len(payload["products"]),
            payload["today"]["calories"],
        )
        return payload

    async def _estimate(self) -> dict[str, Any]:
        payload = self._read_json()
        description = str(payload.get("description") or "").strip()
        image_data = str(payload.get("imageData") or "").strip()
        has_image = bool(image_data)

        logger.info(
            "Estimate requested request_id=%s has_description=%s description_preview=%r has_image=%s image_chars=%s",
            self._request_id,
            bool(description),
            _preview(description),
            has_image,
            len(image_data),
        )

        if not description and not image_data:
            logger.warning("Estimate rejected request_id=%s reason=empty_input", self._request_id)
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
            logger.info(
                "Matched user products request_id=%s count=%s ids=%s",
                self._request_id,
                len(user_products),
                [product["id"] for product in user_products],
            )

        if image_data:
            image_bytes = _decode_data_url(image_data)
            logger.debug(
                "Decoded estimate image request_id=%s image_bytes=%s",
                self._request_id,
                len(image_bytes),
            )
            estimate = await estimator.estimate_by_photo(
                image_bytes=image_bytes,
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
        logger.info(
            "Meal saved request_id=%s dish=%r calories=%s proteins=%s fats=%s carbs=%s confidence=%s",
            self._request_id,
            estimate["dish_name"],
            estimate["calories"],
            estimate["proteins"],
            estimate["fats"],
            estimate["carbs"],
            estimate["confidence"],
        )

        return {
            "estimate": estimate,
            "matchedProducts": user_products,
            "dashboard": await self._dashboard_payload(),
        }

    async def _add_product(self) -> dict[str, Any]:
        payload = self._read_json()
        description = str(payload.get("description") or "").strip()
        logger.info(
            "Product add requested request_id=%s description_preview=%r description_chars=%s",
            self._request_id,
            _preview(description),
            len(description),
        )

        if not description:
            logger.warning("Product add rejected request_id=%s reason=empty_description", self._request_id)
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
        logger.info(
            "Product saved request_id=%s product_id=%s name=%r calories=%s proteins=%s fats=%s carbs=%s",
            self._request_id,
            product["id"],
            product["name"],
            product["calories"],
            product["proteins"],
            product["fats"],
            product["carbs"],
        )

        try:
            await services.product_search.index_product(WEB_USER_ID, product)
        except Exception:
            logger.exception(
                "Failed to index product request_id=%s product_id=%s",
                self._request_id,
                product["id"],
            )
        else:
            logger.info(
                "Product indexed request_id=%s product_id=%s",
                self._request_id,
                product["id"],
            )

        return {
            "product": product,
            "dashboard": await self._dashboard_payload(),
        }

    async def _delete_product(self, product_id_text: str) -> dict[str, Any]:
        logger.info(
            "Product delete requested request_id=%s product_id_text=%r",
            self._request_id,
            product_id_text,
        )
        if not product_id_text.isdigit():
            logger.warning(
                "Product delete rejected request_id=%s product_id_text=%r",
                self._request_id,
                product_id_text,
            )
            raise UserFacingError("Некорректный ID продукта.")

        product_id = int(product_id_text)
        services = self.server.services
        deleted = await services.products.delete_product(WEB_USER_ID, product_id)
        logger.info(
            "Product delete completed request_id=%s product_id=%s deleted=%s",
            self._request_id,
            product_id,
            deleted,
        )

        if deleted:
            try:
                await services.product_search.delete_product(product_id)
            except Exception:
                logger.exception(
                    "Failed to delete product from search index request_id=%s product_id=%s",
                    self._request_id,
                    product_id,
                )
            else:
                logger.info(
                    "Product deleted from search index request_id=%s product_id=%s",
                    self._request_id,
                    product_id,
                )

        return {
            "deleted": deleted,
            "dashboard": await self._dashboard_payload(),
        }

    async def _reset_today(self) -> dict[str, Any]:
        logger.info("Reset today requested request_id=%s user_id=%s", self._request_id, WEB_USER_ID)
        deleted = await self.server.services.meals.reset_today(WEB_USER_ID)
        logger.info(
            "Reset today completed request_id=%s deleted=%s",
            self._request_id,
            deleted,
        )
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

    def _handle_request(self, route: Any) -> None:
        self._request_id = uuid.uuid4().hex[:12]
        self._request_started_at = time.perf_counter()
        self._response_status = 0
        self._response_bytes = 0

        logger.info(
            "Request started request_id=%s method=%s path=%s client=%s user_agent=%r content_length=%s",
            self._request_id,
            self.command,
            self.path,
            self.client_address[0],
            self.headers.get("User-Agent", ""),
            self.headers.get("Content-Length", "0"),
        )

        try:
            route()
        except Exception:
            logger.exception(
                "Unhandled request error request_id=%s method=%s path=%s",
                self._request_id,
                self.command,
                self.path,
            )
            if not self._response_status:
                self._send_json(
                    {"error": "Что-то пошло не так. Проверьте настройки и попробуйте снова."},
                    status=HTTPStatus.INTERNAL_SERVER_ERROR,
                )
        finally:
            elapsed_ms = (time.perf_counter() - self._request_started_at) * 1000
            logger.info(
                "Request finished request_id=%s method=%s path=%s status=%s response_bytes=%s duration_ms=%.2f",
                self._request_id,
                self.command,
                self.path,
                self._response_status or "-",
                self._response_bytes,
                elapsed_ms,
            )

    def _run_json(self, coroutine: Any) -> None:
        try:
            payload = asyncio.run(coroutine)
        except UserFacingError as exc:
            logger.warning(
                "User-facing request error request_id=%s message=%r",
                self._request_id,
                str(exc),
            )
            self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
        except json.JSONDecodeError:
            logger.warning("JSON decode failed request_id=%s", self._request_id)
            self._send_json({"error": "Не удалось прочитать JSON."}, status=HTTPStatus.BAD_REQUEST)
        except Exception:
            logger.exception("Request coroutine failed request_id=%s", self._request_id)
            self._send_json(
                {"error": "Что-то пошло не так. Проверьте настройки и попробуйте снова."},
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )
        else:
            self._send_json(payload)

    def _read_json(self) -> dict[str, Any]:
        content_length = int(self.headers.get("Content-Length", "0"))
        logger.debug("Reading JSON request_id=%s content_length=%s", self._request_id, content_length)

        if content_length <= 0:
            return {}

        if content_length > MAX_JSON_BYTES:
            raise UserFacingError("Файл слишком большой. Попробуйте фото до 10 МБ.")

        raw_body = self.rfile.read(content_length)
        data = json.loads(raw_body.decode("utf-8"))

        if not isinstance(data, dict):
            raise UserFacingError("Ожидался JSON-объект.")

        logger.debug(
            "JSON parsed request_id=%s keys=%s",
            self._request_id,
            sorted(str(key) for key in data.keys()),
        )
        return data

    def _send_static_file(self, path: Path) -> None:
        resolved = path.resolve()
        static_root = STATIC_DIR.resolve()
        logger.debug(
            "Static file requested request_id=%s path=%s resolved=%s",
            self._request_id,
            path,
            resolved,
        )

        if not resolved.is_file() or static_root not in resolved.parents and resolved != static_root:
            logger.warning(
                "Static file not found request_id=%s resolved=%s",
                self._request_id,
                resolved,
            )
            self._send_error(HTTPStatus.NOT_FOUND, "Файл не найден.")
            return

        content_type = _content_type(resolved)
        body = resolved.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        self._response_bytes = len(body)
        logger.debug(
            "Static file sent request_id=%s resolved=%s content_type=%s bytes=%s",
            self._request_id,
            resolved,
            content_type,
            len(body),
        )

    def _send_json(self, payload: dict[str, Any], status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        self._response_bytes = len(body)
        logger.debug(
            "JSON sent request_id=%s status=%s bytes=%s keys=%s",
            self._request_id,
            int(status),
            len(body),
            sorted(str(key) for key in payload.keys()),
        )

    def _send_error(self, status: HTTPStatus, message: str) -> None:
        logger.warning(
            "Sending error response request_id=%s status=%s message=%r",
            self._request_id,
            int(status),
            message,
        )
        self._send_json({"error": message}, status=status)

    def send_response(self, code: int, message: str | None = None) -> None:
        self._response_status = code
        super().send_response(code, message)

    def log_message(self, format: str, *args: Any) -> None:
        logger.debug(
            "HTTP server message request_id=%s client=%s message=%s",
            getattr(self, "_request_id", "-"),
            self.address_string(),
            format % args,
        )

    def log_error(self, format: str, *args: Any) -> None:
        logger.error(
            "HTTP server error request_id=%s client=%s message=%s",
            getattr(self, "_request_id", "-"),
            self.address_string(),
            format % args,
        )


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
    _configure_logging(settings.log_level)
    logger.info(
        "Starting GiveMeCalories host=%s port=%s db_path=%s model=%s qdrant_url=%s ollama_base_url=%s collection=%s log_level=%s",
        settings.host,
        settings.port,
        settings.db_path,
        settings.openai_model,
        settings.qdrant_url,
        settings.ollama_base_url,
        settings.qdrant_collection,
        settings.log_level,
    )
    services = create_services(settings)
    asyncio.run(services.init())

    server = CaloriesServer((settings.host, settings.port), RequestHandler)
    server.services = services

    logger.info("GiveMeCalories is running at http://%s:%s", settings.host, settings.port)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("Shutdown requested by keyboard interrupt")
    finally:
        server.server_close()
        logger.info("Server stopped")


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


def _configure_logging(log_level: str) -> None:
    level = getattr(logging, log_level.upper(), logging.INFO)
    logging.basicConfig(
        level=logging.WARNING,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    logging.getLogger("give_me_calories").setLevel(level)


def _preview(value: str) -> str:
    normalized = " ".join(value.split())

    if len(normalized) <= LOG_PREVIEW_CHARS:
        return normalized

    return f"{normalized[:LOG_PREVIEW_CHARS]}..."
