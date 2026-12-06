"""GigaChat REST: OAuth с кэшем, проверкой TLS и ограниченным повтором после 401."""

import json
import math
import os
import ssl
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit
from uuid import uuid4

import httpx


class GigaChatError(RuntimeError):
    def __init__(self, code, retryable=False):
        self.code, self.retryable = code, retryable
        super().__init__(code)


@dataclass(frozen=True)
class GigaChatConfig:
    credentials: str = field(default="", repr=False)
    scope: str = "GIGACHAT_API_PERS"
    base_url: str = "https://api.giga.chat/v1"
    auth_url: str = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
    ca_bundle: str = ""
    verify_ssl: bool = True

    def __post_init__(self):
        for value in (self.base_url, self.auth_url):
            parts = urlsplit(value)
            if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password
                    or parts.query or parts.fragment or any(c.isspace() for c in value)):
                raise ValueError("GigaChat требует базовый HTTPS URL без реквизитов и query")
        if self.scope not in {"GIGACHAT_API_PERS", "GIGACHAT_API_B2B", "GIGACHAT_API_CORP"}:
            raise ValueError("Некорректный GIGACHAT_SCOPE")
        if not self.credentials.isascii() or any(c.isspace() for c in self.credentials):
            raise ValueError("GIGACHAT_CREDENTIALS: ключ авторизации без Basic и пробелов")

    @classmethod
    def from_env(cls):
        verify_ssl = os.getenv("GIGACHAT_VERIFY_SSL", "true").lower()
        if verify_ssl not in {"true", "false"}:
            raise ValueError("GIGACHAT_VERIFY_SSL должен быть true или false")
        return cls(
            credentials=os.getenv("GIGACHAT_CREDENTIALS", ""),
            scope=os.getenv("GIGACHAT_SCOPE") or "GIGACHAT_API_PERS",
            base_url=os.getenv("GIGACHAT_BASE_URL") or "https://api.giga.chat/v1",
            auth_url=os.getenv("GIGACHAT_AUTH_URL")
            or "https://ngw.devices.sberbank.ru:9443/api/v2/oauth",
            ca_bundle=os.getenv("GIGACHAT_CA_BUNDLE", ""),
            verify_ssl=verify_ssl == "true",
        )


class GigaChatClient:
    def __init__(self, config, timeout=120, transport=None):
        self.config, self.timeout, self.transport = config, timeout, transport
        self._token, self._expires = "", 0.0
        self._lock = threading.Lock()
        self._tls = ssl.create_default_context() if config.verify_ssl else False
        if config.ca_bundle and config.verify_ssl:
            self._tls.load_verify_locations(cafile=config.ca_bundle)

    @staticmethod
    def _json(client, method, url, *, limit=1_000_000, **kwargs):
        with client.stream(method, url, **kwargs) as response:
            if response.status_code != 200:
                return response.status_code, None
            data = bytearray()
            for chunk in response.iter_bytes():
                data.extend(chunk)
                if len(data) > limit:
                    raise GigaChatError("gigachat_response_too_large")
            try:
                return 200, json.loads(data)
            except ValueError:
                raise GigaChatError("gigachat_invalid_response") from None

    def _access_token(self, client, rejected=None):
        with self._lock:
            if self._token and self._token != rejected and time.time() < self._expires - 60:
                return self._token
            if not self.config.credentials:
                raise GigaChatError("gigachat_credentials_missing")
            status, value = self._json(
                client, "POST", self.config.auth_url, limit=64_000,
                headers={"Authorization": "Basic " + self.config.credentials,
                         "RqUID": str(uuid4()), "Accept": "application/json"},
                data={"scope": self.config.scope},
            )
            if status != 200:
                raise GigaChatError(f"gigachat_auth_http_{status}",
                                   status in {429, 500, 502, 503, 504})
            try:
                token, expires = value["access_token"], float(value["expires_at"])
                # API использует Unix milliseconds; допускаем seconds для совместимости.
                if expires > 100_000_000_000:
                    expires /= 1000
                if (not isinstance(token, str) or not token or not token.isascii()
                        or any(c.isspace() for c in token) or not math.isfinite(expires)
                        or expires <= time.time()):
                    raise ValueError
            except (TypeError, KeyError, ValueError, OverflowError):
                raise GigaChatError("gigachat_invalid_token_response") from None
            self._token, self._expires = token, expires
            return token

    def request(self, path, payload=None, *, limit=1_000_000):
        # Маршруты задаёт приложение, ключ авторизации уходит только на OAuth endpoint.
        if path not in {"/models", "/chat/completions"}:
            raise ValueError("Неизвестный маршрут GigaChat")
        try:
            with httpx.Client(timeout=self.timeout, verify=self._tls, trust_env=False,
                              follow_redirects=False, transport=self.transport) as client:
                token = self._access_token(client)
                for attempt in range(2):
                    status, value = self._json(
                        client, "GET" if payload is None else "POST",
                        self.config.base_url.rstrip("/") + path, limit=limit,
                        headers={"Authorization": "Bearer " + token},
                        **({"json": payload} if payload is not None else {}),
                    )
                    if status == 401 and attempt == 0:
                        token = self._access_token(client, rejected=token)
                        continue
                    if status != 200:
                        raise GigaChatError(f"gigachat_http_{status}",
                                           status in {429, 500, 502, 503, 504})
                    return value
        except httpx.HTTPError:
            raise GigaChatError("gigachat_unavailable", retryable=True) from None
