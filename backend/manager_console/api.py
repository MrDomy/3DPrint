"""Небольшой клиент Django REST API. Сессия хранится только в памяти."""
import json
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from http.cookies import SimpleCookie
from urllib.parse import urlencode, urlsplit


class ApiError(Exception):
    pass


class SessionExpired(ApiError):
    pass


class OrdersAPI:
    def __init__(self, server):
        url = urlsplit(server)
        if (url.scheme not in ("http", "https") or not url.hostname or url.username is not None
                or url.query or url.fragment or url.path not in ("", "/")):
            raise ValueError("Укажите адрес сервера без пути, например http://127.0.0.1:8000")
        if url.scheme == "http" and url.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("Для удалённого сервера требуется HTTPS.")
        self.origin = f"{url.scheme}://{url.netloc}"
        self.host, self.port = url.hostname, url.port
        self.connection = HTTPSConnection if url.scheme == "https" else HTTPConnection
        self.cookies = {}

    def _request(self, path, data=None):
        # Только один заданный сервер. Не пересылаем cookies по редиректам.
        headers = {"Accept": "application/json", "Origin": self.origin}
        if self.cookies:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        if data is not None:
            headers["Content-Type"] = "application/json"
            headers["X-CSRFToken"] = self.cookies.get("csrftoken", "")
        conn = self.connection(self.host, self.port, timeout=8)
        try:
            conn.request("GET" if data is None else "POST", "/api/" + path,
                         None if data is None else json.dumps(data), headers)
            response = conn.getresponse()
            raw = response.read()
            for name, value in response.getheaders():
                if name.lower() == "set-cookie":
                    for key, morsel in SimpleCookie(value).items():
                        if key in ("sessionid", "csrftoken"):
                            self.cookies[key] = morsel.value
        except (OSError, HTTPException) as exc:
            raise ApiError(f"Нет связи с {self.origin}. Проверьте сервер и обновите данные.") from exc
        finally:
            conn.close()

        if response.status in (401, 403) and not path.startswith("auth/"):
            self.cookies.clear()
            raise SessionExpired("Сеанс истёк или доступ закрыт. Войдите снова.")
        try:
            result = json.loads(raw)
        except (ValueError, UnicodeError) as exc:
            raise ApiError(f"Сервер вернул некорректный ответ (HTTP {response.status}).") from exc
        if not isinstance(result, dict):
            raise ApiError("Неожиданный формат ответа сервера.")
        if response.status != 200:
            message = result.get("detail") or result.get("message")
            if not message and response.status == 400 and path == "auth/login":
                message = "Проверьте адрес почты и пароль."
            raise ApiError(message or f"Ошибка запроса (HTTP {response.status}).")
        return result

    def login(self, email, password):
        self.cookies.clear()
        self._request("auth/csrf")
        user = self._request("auth/login", {"email": email, "password": password})
        if user.get("role") not in ("MANAGER", "ADMIN"):
            self.logout()
            raise ApiError("Вход доступен только менеджеру или администратору.")
        if not self.cookies.get("sessionid") or not self.cookies.get("csrftoken"):
            raise ApiError("Сервер не установил cookies сеанса.")
        return user["email"]

    def logout(self):
        try:
            if self.cookies.get("sessionid"):
                self._request("auth/logout", {})
        finally:
            self.cookies.clear()

    def orders(self, query, status, page):
        params = urlencode({"q": query, "status": status, "page": page, "ordering": "-priority"})
        return self._request(f"orders?{params}")

    def detail(self, order_id):
        return self._request(f"orders/{order_id}")

    def priority(self, order_id, value):
        return self._request(f"orders/{order_id}/priority", {"priority": value})

    def transition(self, order_id, target, reason):
        # «Уточнить» заодно добавляет вопрос менеджера в переписку с клиентом.
        if target in ("CLARIFICATION", "REJECTED"):
            action = "clarify" if target == "CLARIFICATION" else "reject"
            return self._request(f"orders/{order_id}/decision", {"action": action, "reason": reason})
        if target == "CANCELLED":
            return self._request(f"orders/{order_id}/cancel", {"reason": reason})
        return self._request(f"orders/{order_id}/status", {"status": target, "reason": reason})
