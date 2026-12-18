"""Небольшой клиент Django REST API. Сессия хранится только в памяти."""
import json
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from http.cookies import SimpleCookie
from pathlib import Path
from secrets import token_hex
from urllib.parse import urlencode, urlsplit

MAX_FILE = 50 * 1024 * 1024


class ApiError(Exception):
    pass


class SessionExpired(ApiError):
    pass


def read_attachment(path):
    file = Path(path)
    if file.suffix.lower() not in (".stl", ".obj", ".3mf"):
        raise ApiError("Выберите файл STL, OBJ или 3MF.")
    try:
        if not file.is_file():
            raise ApiError("Файл модели не найден.")
        with file.open("rb") as stream:
            content = stream.read(MAX_FILE + 1)
    except (OSError, ValueError) as exc:
        raise ApiError("Не удалось открыть файл модели.") from exc
    if not content or len(content) > MAX_FILE:
        raise ApiError("Файл пуст или превышает 50 МБ.")
    return file.name, content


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
        self.role = None

    def _request(self, path, data=None, *, download=False, content_type="application/json"):
        # Только один заданный сервер. Не пересылаем cookies по редиректам.
        headers = {"Accept": "application/json", "Origin": self.origin}
        if self.cookies:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        if data is not None:
            headers["Content-Type"] = content_type
            headers["X-CSRFToken"] = self.cookies.get("csrftoken", "")
        body = data if isinstance(data, bytes) or data is None else json.dumps(data)
        conn = self.connection(self.host, self.port, timeout=30 if download or isinstance(body, bytes) else 12)
        try:
            conn.request("GET" if data is None else "POST", "/api/" + path, body, headers)
            response = conn.getresponse()
            raw = response.read(MAX_FILE + 1) if download else response.read()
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
            self.role = None
            raise SessionExpired("Сеанс истёк или доступ закрыт. Войдите снова.")
        if download and response.status == 200:
            if len(raw) > MAX_FILE:
                raise ApiError("Размер модели превышает 50 МБ.")
            return raw
        try:
            result = json.loads(raw)
        except (ValueError, UnicodeError) as exc:
            raise ApiError(f"Сервер вернул некорректный ответ (HTTP {response.status}).") from exc
        if response.status == 200 and isinstance(result, list):
            return result
        if not isinstance(result, dict):
            raise ApiError("Неожиданный формат ответа сервера.")
        if response.status not in (200, 201):
            message = result.get("detail") or result.get("message")
            if not message and response.status == 400 and path == "auth/login":
                message = "Проверьте адрес почты и пароль."
            if not message and response.status == 400:
                message = " ".join(str(v[0]) for v in result.values() if isinstance(v, list) and v)
            raise ApiError(message or f"Ошибка запроса (HTTP {response.status}).")
        return result

    def login(self, email, password):
        self.role = None
        self.cookies.clear()
        self._request("auth/csrf")
        user = self._request("auth/login", {"email": email, "password": password})
        if user.get("role") not in ("MANAGER", "ADMIN"):
            self.logout()
            raise ApiError("Вход доступен только менеджеру или администратору.")
        if not self.cookies.get("sessionid") or not self.cookies.get("csrftoken"):
            raise ApiError("Сервер не установил cookies сеанса.")
        self.role = user["role"]
        return user["email"]

    def logout(self):
        try:
            if self.cookies.get("sessionid"):
                self._request("auth/logout", {})
        finally:
            self.cookies.clear()
            self.role = None

    def orders(self, query, status, page, filters=None):
        params = urlencode({"q": query, "status": status, "page": page, "ordering": "-priority", **(filters or {})})
        return self._request(f"orders?{params}")

    def _catalog(self, path):
        items = []
        page = 1
        while True:
            result = self._request(f"{path}?page={page}")
            if isinstance(result, list):
                return items + result
            items.extend(result["results"])
            if not result.get("next"):
                return items
            page += 1

    def choices(self):
        return {"material": self._catalog("catalog/materials/"), "workshop": self._catalog("workshops/")}

    def load(self):
        return self._request("load")

    def model(self, order_id, version):
        return self._request(f"orders/{order_id}/model/{version}/download", download=True)

    def messages(self, order_id):
        return self._request(f"orders/{order_id}/messages")

    def send(self, order_id, text, path=""):
        endpoint = f"orders/{order_id}/messages"
        if not path:
            return self._request(endpoint, {"text": text})
        name, raw = read_attachment(path)
        name = name.replace('"', '_').replace("\r", "_").replace("\n", "_").replace("\\", "_")
        boundary = token_hex(24)
        body = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="text"\r\n\r\n{text}\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
            'Content-Type: application/octet-stream\r\n\r\n'
        ).encode() + raw + f"\r\n--{boundary}--\r\n".encode()
        return self._request(endpoint, body, content_type=f"multipart/form-data; boundary={boundary}")

    def price(self, order_id, values):
        endpoint = "adjustment" if "adjustment" in values else "manual-quote"
        return self._request(f"orders/{order_id}/{endpoint}", values)

    def detail(self, order_id):
        return self._request(f"orders/{order_id}")

    def priority(self, order_id, value):
        return self._request(f"orders/{order_id}/priority", {"priority": value})

    def recommendation(self, order_id):
        return self._request(f"orders/{order_id}/recommendation")

    def assign(self, order_id, printer_id, reason):
        return self._request(f"orders/{order_id}/assignment", {"printer_id": printer_id, "reason": reason})

    def transition(self, order_id, target, reason):
        # Для одобрения отправляем точный статус, чтобы повтор не подтвердил следующий этап.
        # «Уточнить» заодно добавляет вопрос менеджера в переписку с клиентом.
        if target in ("CLARIFICATION", "REJECTED"):
            action = "clarify" if target == "CLARIFICATION" else "reject"
            return self._request(f"orders/{order_id}/decision", {"action": action, "reason": reason})
        if target == "CANCELLED":
            return self._request(f"orders/{order_id}/cancel", {"reason": reason})
        return self._request(f"orders/{order_id}/status", {"status": target, "reason": reason})
