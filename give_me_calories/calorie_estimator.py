import base64
import json
from typing import Any, cast
from urllib.parse import urlsplit, urlunsplit

import httpx
from openai import AsyncOpenAI

from give_me_calories.database import ProductRow
from give_me_calories.product_search import product_to_document


class CalorieEstimator:
    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str | None = None,
    ) -> None:
        self._model = model
        self._base_url = base_url.rstrip("/") if base_url else None
        self._ollama_base_url = _ollama_base_url(self._base_url)
        self._client = AsyncOpenAI(
            api_key=api_key,
            base_url=self._base_url,
        )

    async def estimate_by_photo(
        self,
        image_bytes: bytes,
        user_food_details: str | None = None,
        user_products: list[ProductRow] | None = None,
    ) -> dict[str, Any]:
        image_data_url = _encode_image_to_data_url(image_bytes)
        prompt = _build_photo_prompt(user_food_details, user_products)

        return await self._request_estimate(
            [
                {
                    "type": "input_text",
                    "text": prompt,
                },
                {
                    "type": "input_image",
                    "image_url": image_data_url,
                },
            ]
        )

    async def estimate_by_text(
        self,
        food_description: str,
        user_products: list[ProductRow] | None = None,
    ) -> dict[str, Any]:
        return await self._request_estimate(
            [
                {
                    "type": "input_text",
                    "text": _build_text_prompt(food_description, user_products),
                },
            ]
        )

    async def parse_user_product(self, product_description: str) -> dict[str, Any]:
        text = await self._request_chat_json(
            messages=[
                {
                    "role": "user",
                    "content": _build_product_parse_prompt(product_description),
                }
            ],
            response_format=_PRODUCT_RESPONSE_FORMAT,
            max_tokens=400,
        )

        data = _loads_json_object(text)

        return {
            "name": str(data["name"]),
            "serving": str(data["serving"]),
            "calories": int(data["calories"]),
            "proteins": int(data["proteins"]),
            "fats": int(data["fats"]),
            "carbs": int(data["carbs"]),
            "aliases": str(data["aliases"]).strip() or None,
            "notes": str(data["notes"]).strip() or None,
        }

    async def _request_estimate(self, content: list[dict[str, str]]) -> dict[str, Any]:
        text = await self._request_chat_json(
            messages=[
                {
                    "role": "user",
                    "content": _to_chat_content(content),
                }
            ],
            response_format=_NUTRITION_RESPONSE_FORMAT,
            max_tokens=500,
        )

        data = _loads_json_object(text)

        return {
            "dish_name": str(data["dish_name"]),
            "calories": int(data["calories"]),
            "proteins": int(data["proteins"]),
            "fats": int(data["fats"]),
            "carbs": int(data["carbs"]),
            "description": str(data["description"]),
            "confidence": str(data["confidence"]),
        }

    async def _request_chat_json(
        self,
        messages: list[dict[str, Any]],
        response_format: dict[str, Any],
        max_tokens: int,
    ) -> str:
        if self._ollama_base_url:
            return await self._request_ollama_chat_json(
                messages=messages,
                response_format=response_format,
                max_tokens=max_tokens,
            )

        try:
            response = await self._client.chat.completions.create(
                model=self._model,
                messages=cast(Any, messages),
                response_format=cast(Any, _to_chat_response_format(response_format)),
                temperature=0.1,
                max_tokens=max_tokens,
            )
        except Exception as exc:
            if getattr(exc, "status_code", None) not in {400, 404, 422}:
                raise

            response = await self._client.chat.completions.create(
                model=self._model,
                messages=cast(Any, _add_plain_json_instruction(messages, response_format)),
                temperature=0.1,
                max_tokens=max_tokens,
            )

        text = response.choices[0].message.content

        if not text:
            raise RuntimeError("Модель вернула пустой ответ")

        return text

    async def _request_ollama_chat_json(
        self,
        messages: list[dict[str, Any]],
        response_format: dict[str, Any],
        max_tokens: int,
    ) -> str:
        request_body: dict[str, Any] = {
            "model": self._model,
            "messages": _to_ollama_messages(messages),
            "format": response_format["format"]["schema"],
            "stream": False,
            "think": False,
            "options": {
                "temperature": 0.1,
                "num_predict": max_tokens,
            },
        }

        async with httpx.AsyncClient(timeout=180) as client:
            response = await client.post(
                f"{self._ollama_base_url}/api/chat",
                json=request_body,
            )

            if response.status_code in {400, 422}:
                request_body.pop("think", None)
                response = await client.post(
                    f"{self._ollama_base_url}/api/chat",
                    json=request_body,
                )

            response.raise_for_status()

        data = response.json()
        message = data.get("message")

        if not isinstance(message, dict):
            raise RuntimeError("Ollama did not return a chat message")

        content = str(message.get("content") or "").strip()

        if not content:
            raise RuntimeError("Модель вернула пустой ответ")

        return content


def _encode_image_to_data_url(image_bytes: bytes, mime_type: str = "image/jpeg") -> str:
    encoded = base64.b64encode(image_bytes).decode("utf-8")
    return f"data:{mime_type};base64,{encoded}"


def _to_chat_content(content: list[dict[str, str]]) -> list[dict[str, Any]]:
    chat_content = []

    for item in content:
        if item["type"] == "input_text":
            chat_content.append(
                {
                    "type": "text",
                    "text": item["text"],
                }
            )
        elif item["type"] == "input_image":
            chat_content.append(
                {
                    "type": "image_url",
                    "image_url": {
                        "url": item["image_url"],
                    },
                }
            )

    return chat_content


def _to_ollama_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ollama_messages: list[dict[str, Any]] = []

    for message in messages:
        content = message["content"]
        text_parts: list[str] = []
        images: list[str] = []

        if isinstance(content, str):
            text_parts.append(content)
        elif isinstance(content, list):
            for item in content:
                if item.get("type") == "text":
                    text_parts.append(str(item.get("text") or ""))
                elif item.get("type") == "image_url":
                    image_url = item.get("image_url")

                    if isinstance(image_url, dict):
                        url = str(image_url.get("url") or "")
                    else:
                        url = str(image_url or "")

                    images.append(_strip_data_url(url))

        ollama_message: dict[str, Any] = {
            "role": message.get("role", "user"),
            "content": "\n\n".join(part for part in text_parts if part).strip(),
        }

        if images:
            ollama_message["images"] = images

        ollama_messages.append(ollama_message)

    return ollama_messages


def _strip_data_url(value: str) -> str:
    if "," in value:
        return value.split(",", 1)[1]

    return value


def _ollama_base_url(base_url: str | None) -> str | None:
    if not base_url:
        return None

    parsed = urlsplit(base_url)
    hostname = parsed.hostname or ""

    if hostname != "ollama" and parsed.port != 11434:
        return None

    path = parsed.path.rstrip("/")

    if path.endswith("/v1"):
        path = path[:-3].rstrip("/")

    return urlunsplit((parsed.scheme, parsed.netloc, path, "", "")).rstrip("/")


def _to_chat_response_format(response_format: dict[str, Any]) -> dict[str, Any]:
    format_config = response_format["format"]
    return {
        "type": "json_schema",
        "json_schema": {
            "name": format_config["name"],
            "strict": format_config["strict"],
            "schema": format_config["schema"],
        },
    }


def _add_plain_json_instruction(
    messages: list[dict[str, Any]],
    response_format: dict[str, Any],
) -> list[dict[str, Any]]:
    schema = response_format["format"]["schema"]
    instruction = (
        "\n\nВерни только валидный JSON без Markdown и пояснений. "
        f"JSON должен соответствовать этой схеме: {json.dumps(schema, ensure_ascii=False)}"
    )
    updated_messages = [dict(message) for message in messages]
    last_message = dict(updated_messages[-1])
    content = last_message["content"]

    if isinstance(content, str):
        last_message["content"] = content + instruction
    elif isinstance(content, list) and content:
        updated_content = [dict(item) for item in content]
        first_text = next((item for item in updated_content if item.get("type") == "text"), None)

        if first_text is None:
            updated_content.insert(0, {"type": "text", "text": instruction.strip()})
        else:
            first_text["text"] = str(first_text["text"]) + instruction

        last_message["content"] = updated_content

    updated_messages[-1] = last_message
    return updated_messages


def _loads_json_object(text: str) -> dict[str, Any]:
    cleaned = text.strip()

    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`").strip()

        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:].strip()

    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")

        if start == -1 or end == -1 or end <= start:
            raise

        data = json.loads(cleaned[start : end + 1])

    if not isinstance(data, dict):
        raise RuntimeError("Модель вернула JSON не в формате объекта")

    return data


def _build_photo_prompt(
    user_food_details: str | None,
    user_products: list[ProductRow] | None,
) -> str:
    prompt_parts = [_PHOTO_NUTRITION_ESTIMATE_PROMPT]
    user_products_context = _format_user_products_context(user_products)

    if user_products_context:
        prompt_parts.append(user_products_context)

    if user_food_details:
        prompt_parts.append(
            f"""
Данные от пользователя о блюде:
{user_food_details.strip()}
""".strip()
        )

    return "\n\n".join(prompt_parts)


def _build_text_prompt(
    food_description: str,
    user_products: list[ProductRow] | None,
) -> str:
    prompt_parts = [_TEXT_NUTRITION_ESTIMATE_PROMPT]
    user_products_context = _format_user_products_context(user_products)

    if user_products_context:
        prompt_parts.append(user_products_context)

    prompt_parts.append(
        f"""
Описание еды от пользователя:
{food_description.strip()}
""".strip()
    )

    return "\n\n".join(prompt_parts)


def _build_product_parse_prompt(product_description: str) -> str:
    return f"""
Ты извлекаешь описание личного продукта пользователя в структурированный JSON.

Нужно сохранить КБЖУ ровно для той порции или единицы, которую указал пользователь.
Если пользователь написал "на 100 мл", serving должен быть "100 мл".
Если пользователь написал "1 порция 30 г", serving должен быть "1 порция 30 г".

Правила:
- name: понятное название продукта на русском.
- serving: порция или единица, к которой относятся КБЖУ.
- calories, proteins, fats, carbs: только числа, округли до целого при необходимости.
- aliases: короткие варианты, по которым пользователь может назвать продукт.
- notes: бренд, вкус, жирность, упаковка или пустая строка.
- Не пересчитывай КБЖУ на другую порцию.

Описание продукта от пользователя:
{product_description.strip()}
""".strip()


def _format_user_products_context(user_products: list[ProductRow] | None) -> str:
    if not user_products:
        return ""

    product_lines = []

    for index, product in enumerate(user_products, start=1):
        product_lines.append(f"{index}. ID {product['id']}\n{product_to_document(product)}")

    return f"""
Личные продукты пользователя, найденные по его базе:
{chr(10).join(product_lines)}

Если описание пользователя совпадает с личным продуктом, используй эти КБЖУ как более точный источник, чем общие знания.
Если количество отличается от serving, аккуратно пересчитай пропорционально.
Если личный продукт явно не подходит, игнорируй его.
""".strip()


_NUTRITION_RESPONSE_FORMAT = {
    "format": {
        "type": "json_schema",
        "name": "nutrition_estimate",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "dish_name": {
                    "type": "string",
                    "description": "Название блюда на русском языке.",
                },
                "calories": {
                    "type": "integer",
                    "description": "Оценка калорийности всего блюда.",
                },
                "proteins": {
                    "type": "integer",
                    "description": "Оценка белков в граммах для всего блюда.",
                },
                "fats": {
                    "type": "integer",
                    "description": "Оценка жиров в граммах для всего блюда.",
                },
                "carbs": {
                    "type": "integer",
                    "description": "Оценка углеводов в граммах для всего блюда.",
                },
                "description": {
                    "type": "string",
                    "description": "Краткое объяснение оценки КБЖУ.",
                },
                "confidence": {
                    "type": "string",
                    "enum": ["low", "medium", "high"],
                    "description": "Уверенность в оценке.",
                },
            },
            "required": [
                "dish_name",
                "calories",
                "proteins",
                "fats",
                "carbs",
                "description",
                "confidence",
            ],
        },
    }
}


_PRODUCT_RESPONSE_FORMAT = {
    "format": {
        "type": "json_schema",
        "name": "user_product",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Название продукта на русском языке.",
                },
                "serving": {
                    "type": "string",
                    "description": "Порция или единица, к которой относятся КБЖУ.",
                },
                "calories": {
                    "type": "integer",
                    "description": "Калории на указанную порцию.",
                },
                "proteins": {
                    "type": "integer",
                    "description": "Белки в граммах на указанную порцию.",
                },
                "fats": {
                    "type": "integer",
                    "description": "Жиры в граммах на указанную порцию.",
                },
                "carbs": {
                    "type": "integer",
                    "description": "Углеводы в граммах на указанную порцию.",
                },
                "aliases": {
                    "type": "string",
                    "description": "Короткие варианты названия через запятую.",
                },
                "notes": {
                    "type": "string",
                    "description": "Бренд, вкус, жирность или другие детали.",
                },
            },
            "required": [
                "name",
                "serving",
                "calories",
                "proteins",
                "fats",
                "carbs",
                "aliases",
                "notes",
            ],
        },
    }
}


_PHOTO_NUTRITION_ESTIMATE_PROMPT = """
Ты анализируешь фото блюда и оцениваешь КБЖУ.

Твоя задача:
1. Определи, что примерно изображено на фото.
2. Оцени калории, белки, жиры и углеводы для всего блюда на фото.
3. Верни структурированный JSON по заданной схеме.

Правила:
- calories, proteins, fats и carbs - только целые числа.
- proteins, fats и carbs указывай в граммах.
- Если блюдо видно плохо, все равно дай примерную оценку.
- Если пользователь указал вес, состав, способ приготовления или упаковочные данные, учитывай их как более точный источник, чем визуальную оценку.
- Не пиши диапазоны, выбери одно наиболее вероятное значение.
- confidence может быть только: low, medium или high.
""".strip()


_TEXT_NUTRITION_ESTIMATE_PROMPT = """
Ты оцениваешь КБЖУ еды по текстовому описанию пользователя.

Твоя задача:
1. Определи блюдо или набор продуктов из текста.
2. Оцени калории, белки, жиры и углеводы для описанной порции.
3. Верни структурированный JSON по заданной схеме.

Правила:
- calories, proteins, fats и carbs - только целые числа.
- proteins, fats и carbs указывай в граммах.
- Если пользователь указал вес, состав, способ приготовления или упаковочные данные, учитывай их как главный источник.
- Если данных мало, все равно дай примерную оценку по типичной порции.
- Не пиши диапазоны, выбери одно наиболее вероятное значение.
- confidence может быть только: low, medium или high.
""".strip()
