from typing import Any

import httpx

from give_me_calories.database import ProductRepository, ProductRow


class ProductSearch:
    def __init__(
        self,
        qdrant_url: str,
        ollama_base_url: str,
        embedding_model: str,
        collection_name: str,
    ) -> None:
        self._qdrant_url = qdrant_url.rstrip("/")
        self._ollama_base_url = ollama_base_url.rstrip("/")
        self._embedding_model = embedding_model
        self._collection_name = collection_name
        self._collection_ready = False

    async def index_product(self, user_id: int, product: ProductRow) -> None:
        vector = await self._embed(product_to_document(product))
        await self._ensure_collection(len(vector))

        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.put(
                f"{self._qdrant_url}/collections/{self._collection_name}/points",
                params={"wait": "true"},
                json={
                    "points": [
                        {
                            "id": product["id"],
                            "vector": vector,
                            "payload": {
                                "user_id": user_id,
                                "product_id": product["id"],
                                "name": product["name"],
                            },
                        }
                    ]
                },
            )
            response.raise_for_status()

    async def delete_product(self, product_id: int) -> None:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(
                f"{self._qdrant_url}/collections/{self._collection_name}/points/delete",
                params={"wait": "true"},
                json={"points": [product_id]},
            )
            if response.status_code == 404:
                return
            response.raise_for_status()

    async def search_products(
        self,
        products: ProductRepository,
        user_id: int,
        query: str,
        limit: int = 5,
    ) -> list[ProductRow]:
        keyword_products = await products.search_products_keyword(user_id, query, limit=limit)

        try:
            vector_products = await self._search_products_vector(
                products=products,
                user_id=user_id,
                query=query,
                limit=limit,
            )
        except Exception:
            vector_products = []

        return _merge_products(vector_products, keyword_products, limit=limit)

    async def _search_products_vector(
        self,
        products: ProductRepository,
        user_id: int,
        query: str,
        limit: int,
    ) -> list[ProductRow]:
        vector = await self._embed(query)
        await self._ensure_collection(len(vector))

        payload_filter = {
            "must": [
                {
                    "key": "user_id",
                    "match": {"value": user_id},
                }
            ]
        }

        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(
                f"{self._qdrant_url}/collections/{self._collection_name}/points/query",
                json={
                    "query": vector,
                    "filter": payload_filter,
                    "limit": limit,
                    "with_payload": True,
                },
            )

            if response.status_code == 404:
                return []

            if response.status_code in {400, 405}:
                response = await client.post(
                    f"{self._qdrant_url}/collections/{self._collection_name}/points/search",
                    json={
                        "vector": vector,
                        "filter": payload_filter,
                        "limit": limit,
                        "with_payload": True,
                    },
                )

            response.raise_for_status()
            product_ids = _extract_product_ids(response.json())

        return await products.get_products_by_ids(user_id, product_ids)

    async def _embed(self, text: str) -> list[float]:
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                f"{self._ollama_base_url}/api/embed",
                json={
                    "model": self._embedding_model,
                    "input": text,
                },
            )

            if response.status_code == 404:
                response = await client.post(
                    f"{self._ollama_base_url}/api/embeddings",
                    json={
                        "model": self._embedding_model,
                        "prompt": text,
                    },
                )

            response.raise_for_status()

        data = response.json()
        embeddings = data.get("embeddings")

        if isinstance(embeddings, list) and embeddings:
            return [float(value) for value in embeddings[0]]

        embedding = data.get("embedding")

        if isinstance(embedding, list):
            return [float(value) for value in embedding]

        raise RuntimeError("Ollama did not return an embedding")

    async def _ensure_collection(self, vector_size: int) -> None:
        if self._collection_ready:
            return

        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get(
                f"{self._qdrant_url}/collections/{self._collection_name}"
            )

            if response.status_code == 404:
                response = await client.put(
                    f"{self._qdrant_url}/collections/{self._collection_name}",
                    json={
                        "vectors": {
                            "size": vector_size,
                            "distance": "Cosine",
                        }
                    },
                )

            response.raise_for_status()

        self._collection_ready = True


def product_to_document(product: ProductRow) -> str:
    parts = [
        f"Название: {product['name']}",
        f"Порция: {product['serving']}",
        (
            "КБЖУ: "
            f"{product['calories']} ккал, "
            f"Б {product['proteins']} г, "
            f"Ж {product['fats']} г, "
            f"У {product['carbs']} г"
        ),
    ]

    if product["aliases"]:
        parts.append(f"Алиасы: {product['aliases']}")

    if product["notes"]:
        parts.append(f"Заметки: {product['notes']}")

    return "\n".join(parts)


def _merge_products(
    first: list[ProductRow],
    second: list[ProductRow],
    limit: int,
) -> list[ProductRow]:
    merged: list[ProductRow] = []
    seen: set[int] = set()

    for product in [*first, *second]:
        if product["id"] in seen:
            continue

        merged.append(product)
        seen.add(product["id"])

        if len(merged) >= limit:
            break

    return merged


def _extract_product_ids(data: dict[str, Any]) -> list[int]:
    result = data.get("result")

    if isinstance(result, dict):
        points = result.get("points", [])
    else:
        points = result

    if not isinstance(points, list):
        return []

    product_ids: list[int] = []

    for point in points:
        if not isinstance(point, dict):
            continue

        payload = point.get("payload")
        product_id = None

        if isinstance(payload, dict):
            product_id = payload.get("product_id")

        if product_id is None:
            product_id = point.get("id")

        try:
            product_ids.append(int(product_id))
        except (TypeError, ValueError):
            continue

    return product_ids
