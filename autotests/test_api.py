from pathlib import Path
from uuid import uuid4

import allure
import pytest

pytestmark = [pytest.mark.account, allure.feature("API сайта")]


def post(api, path, **kwargs):
    # После входа Django меняет CSRF-токен. Берём актуальный из cookies.
    cookies = api.storage_state()["cookies"]
    token = next(c["value"] for c in cookies if c["name"] == "csrftoken")
    return api.post(path, headers={"X-CSRFToken": token}, **kwargs)


@pytest.fixture(scope="module")
def client(playwright, base_url):
    credentials = {
        "email": f"qa-{uuid4().hex}@example.org",
        "password": "Print!" + uuid4().hex,
    }
    api = playwright.request.new_context(base_url=base_url, timeout=120000)
    try:
        assert api.get("/api/auth/csrf").ok
        response = post(
            api,
            "/api/auth/register",
            data={
                **credentials,
                "full_name": "Иван Тестов",
                "client_type": "INDIVIDUAL",
                "consent": True,
            },
        )
        assert response.status == 201
        assert response.json()["email"] == credentials["email"]
        assert response.json()["role"] == "CLIENT"
    finally:
        api.dispose()
    return credentials


@pytest.fixture
def api(playwright, base_url, client):
    # Каждый тест входит в новой сессии, без cookies регистрации.
    session = playwright.request.new_context(
        base_url=base_url,
        timeout=120000,
        extra_http_headers={"Origin": base_url, "Referer": base_url + "/orders/new"},
    )
    try:
        assert session.get("/api/auth/csrf").ok
        assert post(session, "/api/auth/login", data=client).status == 200
        assert session.get("/api/auth/csrf").ok
        yield session
    finally:
        session.dispose()


@allure.testcase("TC-001")
@allure.testcase("TC-005")
@allure.title("API — регистрация клиента и вход в новой сессии")
def test_register_and_login(api, client):
    profile = api.get("/api/auth/me")
    assert profile.status == 200
    assert profile.json()["email"] == client["email"]
    assert profile.json()["role"] == "CLIENT"
    assert "password" not in profile.json()


@allure.testcase("TC-024")
@allure.title("API — создание и повторное открытие черновика с кубом STL")
def test_create_order(api):
    cube = Path(__file__).parent / "files" / "cube.stl"
    response = post(api, "/api/orders", multipart={"file": cube})
    assert response.status == 201, (response.status, response.text()[:300])
    order_id = response.json()["id"]

    saved = api.get(f"/api/orders/{order_id}")
    assert saved.status == 200
    order = saved.json()
    assert order["id"] == order_id
    assert order["status"] == "DRAFT"
    assert order["model"]["file_name"] == cube.name
    assert order["model"]["size_bytes"] == cube.stat().st_size
