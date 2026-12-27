"""Векторизация через локальный Ollama без SDK и платного API."""

import json
from array import array
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

_FLOAT32_MIN_NORMAL = 2.0**-126
_FLOAT32_MAX = (2.0 - 2.0**-23) * 2.0**127


class Embedder(Protocol):
    model: str
    dimensions: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


def validate_vectors(vectors: list, count: int, dimensions: int) -> None:
    if not isinstance(vectors, list) or len(vectors) != count:
        raise ValueError("Количество векторов не совпадает с количеством текстов")
    for vector in vectors:
        if not isinstance(vector, (list, tuple)) or len(vector) != dimensions:
            raise ValueError("Неверная размерность вектора")
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in vector):
            raise ValueError("Некорректные значения вектора")
        try:
            stored = array("f", vector)
        except OverflowError as exc:
            raise ValueError("Значения вектора выходят за диапазон float32") from exc
        # pgvector вычисляет сумму квадратов в float32. Даже конечные координаты
        # могут дать ноль или бесконечность и сделать косинус неопределённым.
        squared_norm = sum(value * value for value in stored)
        if not _FLOAT32_MIN_NORMAL <= squared_norm <= _FLOAT32_MAX:
            raise ValueError("Некорректная норма вектора для косинусного поиска в float32")


class OllamaEmbedder:
    def __init__(
        self, base_url: str = "http://localhost:11434", model: str = "bge-m3",
        dimensions: int = 1024, timeout: float = 120,
    ):
        if not model.strip() or not 1 <= dimensions <= 16000 or timeout <= 0:
            raise ValueError("Некорректные настройки модели эмбеддингов")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.dimensions = dimensions
        self.timeout = timeout

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        request = Request(
            f"{self.base_url}/api/embed",
            data=json.dumps({"model": self.model, "input": texts, "truncate": False}).encode(),
            headers={"Content-Type": "application/json"}, method="POST",
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                payload = json.load(response)
        except HTTPError as exc:
            raise RuntimeError(
                f"Ollama вернул HTTP {exc.code}. Проверьте наличие модели и размер чанков."
            ) from exc
        except (URLError, TimeoutError) as exc:
            raise RuntimeError(
                "Ollama недоступен: проверьте URL, запуск сервиса и timeout"
            ) from exc
        if not isinstance(payload, dict) or "embeddings" not in payload:
            raise ValueError("Ответ Ollama не содержит embeddings")
        vectors = payload["embeddings"]
        validate_vectors(vectors, len(texts), self.dimensions)
        return vectors
