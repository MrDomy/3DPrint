"""Полный стенд. Запускать явно и только с одноразовыми тестовыми данными."""

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import allure
import pytest
from playwright.sync_api import expect

from samples import FILES, file

pytestmark = [pytest.mark.gateway, allure.feature("Gateway · тестовый стенд")]


@pytest.fixture(scope="session")
def config():
    cfg = json.loads(Path(os.environ["PRINT_QA_CONFIG"]).read_text())
    url = urlsplit(cfg["url"])
    assert url.scheme in ("http", "https") and url.hostname
    assert cfg["disposable"] is True, "Нужен изолированный тестовый стенд"
    assert len(set(cfg["orders"].values())) == len(cfg["orders"])
    return cfg


class Portal:
    def __init__(self, ctx):
        self.ctx = ctx
        self.request = ctx.request
        self.call("auth/csrf")

    def call(self, path, method="GET", expected=(200,), **kwargs):
        csrf = next(
            (c["value"] for c in self.ctx.cookies() if c["name"] == "csrftoken"), ""
        )
        with allure.step(f"{method} /api/{path}"):
            res = self.request.fetch(
                "/api/" + path,
                method=method,
                max_redirects=0,
                headers={"X-CSRFToken": csrf},
                **kwargs,
            )
            assert res.status in expected, (
                f"{method} {path}: HTTP {res.status}, ожидалось {expected}"
            )
            if "json" in res.headers.get("content-type", ""):
                return res.json()
            return res.body()

    def post(self, path, data=None, expected=(200, 201)):
        return self.call(path, "POST", expected, data=data or {})

    def update(self, path, **changes):
        version = self.call(path)["version"]
        return self.call(path, "PATCH", data={"version": version, **changes})


@pytest.fixture
def portal(browser, config):
    contexts = []

    def open_as(role=None):
        ctx = browser.new_context(
            base_url=config["url"], viewport={"width": 1366, "height": 768}
        )
        contexts.append(ctx)
        user = Portal(ctx)
        if role:
            user.post("auth/login", config["users"][role])
            assert user.call("auth/me")["role"] == (
                "CLIENT" if role == "second" else role.upper()
            )
        return user

    yield open_as
    for ctx in contexts:
        ctx.close()


@pytest.fixture
def client(portal):
    return portal("client")


@pytest.fixture
def manager(portal):
    return portal("manager")


@pytest.fixture
def order(config):
    return lambda key: "orders/" + str(config["orders"][key])


def transition(user, path, status):
    current = user.call(path)
    assert current["status"] == status
    changes = [e for e in current["events"] if e["type"] == "STATUS_CHANGED"]
    assert changes and changes[-1]["to_status"] == status
    assert datetime.fromisoformat(changes[-1]["created_at"])
    return current


@pytest.fixture(autouse=True)
def payment_mode(request, config):
    expected = "disabled" if request.node.get_closest_marker("auto_payment") else "stub"
    assert config["payment_mode"] == expected, f"Нужен режим оплаты {expected}"


class TestGateway:
    pytestmark = pytest.mark.api

    @allure.testcase("TC-001")
    def test_registration(self, portal):
        guest = portal()
        data = {
            "email": f"qa-{uuid4().hex}@example.org",
            "full_name": "Иван Тестов",
            "password": "Demo!" + uuid4().hex,
            "client_type": "INDIVIDUAL",
            "consent": True,
        }
        guest.post("auth/register", data)
        user = guest.call("auth/me")
        assert user["role"] == "CLIENT" and user["email"] == data["email"]

    @allure.testcase("TC-002")
    def test_no_consent(self, portal):
        guest = portal()
        data = {
            "email": f"qa-{uuid4().hex}@example.org",
            "full_name": "Иван Тестов",
            "password": "Demo!" + uuid4().hex,
            "client_type": "INDIVIDUAL",
            "consent": False,
        }
        error = guest.post("auth/register", data, (400,))
        assert "соглас" in str(error).lower() or "consent" in str(error).lower()
        guest.post("auth/register", dict(data, consent=True))

    @allure.testcase("TC-003")
    def test_duplicate(self, portal, config):
        data = {
            "email": config["users"]["client"]["email"],
            "full_name": "Иван Тестов",
            "password": "Demo!" + uuid4().hex,
            "client_type": "INDIVIDUAL",
            "consent": True,
        }
        error = portal().post("auth/register", data, (400, 409))
        assert error

    @allure.testcase("TC-005")
    def test_login(self, client):
        assert isinstance(client.call("orders")["results"], list)

    @allure.testcase("TC-010")
    @pytest.mark.parametrize("role", ["client", "manager", "admin"])
    def test_roles(self, portal, role, order):
        actor = portal(role)
        path = order("checked") + "/recommendation"
        actor.call(path, expected=(403, 404) if role == "client" else (200,))
        res = actor.request.get("/admin/", max_redirects=0)
        assert res.status in ((200,) if role == "admin" else (302, 403))

    @allure.testcase("TC-021")
    def test_pickup(self, client, config, order):
        path = order("pickup")
        expected = config["pickup"]
        client.update(
            path, delivery_method=expected["method"], pickup_point=expected["point"]
        )
        saved = client.call(path)
        assert saved["pickup_point"]["id"] == expected["point"]
        check_delivery(saved, expected)

    @allure.testcase("TC-022")
    def test_courier(self, client, config, order):
        path = order("courier")
        expected = config["courier"]
        address = "Тестовая улица, д. 1"
        client.update(
            path,
            delivery_method=expected["method"],
            delivery_address=address,
            pickup_point=None,
        )
        saved = client.call(path)
        assert saved["delivery_address"] == address and not saved["pickup_point"]
        check_delivery(saved, expected)

    @allure.testcase("TC-024")
    def test_draft(self, client):
        path = create_draft(client)
        client.update(path, quantity=3)
        oid = client.call(path)["id"]
        assert any(o["id"] == oid for o in client.call("orders")["results"])
        draft = client.call(path)
        assert draft["status"] == "DRAFT" and draft["quantity"] == 3
        assert draft["model"]["file_name"] == "part.stl"

    @allure.testcase("TC-025")
    def test_confirm(self, client, order):
        path = order("confirm")
        draft = client.call(path)
        assert draft["status"] == "DRAFT" and draft["quote"]["total"]
        client.post(path + "/confirm")
        result = client.call(path)
        assert result["number"] and result["status"] in (
            "NEW",
            "CHECKED",
            "MANUAL_REVIEW",
        )
        for key in ("id", "quantity", "delivery_method", "model"):
            assert result[key] == draft[key]
        assert result["quote"]["total"] == draft["quote"]["total"]

    @allure.testcase("TC-026")
    def test_remove(self, client, manager):
        path = create_draft(client)
        oid = client.call(path)["id"]
        client.post(path + "/cancel")
        assert not any(
            o["id"] == oid for o in client.call("orders?status=DRAFT")["results"]
        )
        assert not any(
            o["id"] == oid for o in manager.call("orders?status=NEW")["results"]
        )

    @allure.testcase("TC-027")
    def test_cancel(self, client, order):
        path = order("cancel")
        assert client.call(path)["status"] == "AWAITING_PAYMENT"
        client.post(path + "/cancel")
        data = transition(client, path, "CANCELLED")
        assert all(e.get("to_status") != "PAID" for e in data["events"])

    @allure.testcase("TC-028")
    def test_payment(self, client, order):
        path = order("pay")
        before = client.call(path)
        assert before["status"] == "AWAITING_PAYMENT"
        client.post(path + "/pay")
        assert (
            transition(client, path, "PAID")["quote"]["total"]
            == before["quote"]["total"]
        )

    @allure.testcase("TC-029")
    def test_repeat_payment(self, client, order):
        path = order("repeat_payment")
        assert client.call(path)["status"] == "AWAITING_PAYMENT"
        client.post(path + "/pay")
        paid = transition(client, path, "PAID")
        client.post(path + "/pay", expected=(200, 400, 409, 422))
        result = transition(client, path, "PAID")
        assert result["quote"]["total"] == paid["quote"]["total"]
        assert sum(e.get("to_status") == "PAID" for e in result["events"]) == 1

    @allure.testcase("TC-030")
    @pytest.mark.auto_payment
    def test_auto_payment(self, manager, order):
        path = order("automatic")
        assert manager.call(path)["status"] == "CHECKED"
        manager.post(path + "/decision", {"action": "approve"})
        transition(manager, path, "PAID")

    @allure.testcase("TC-031")
    def test_history(self, client, order):
        path = order("history")
        data = client.call(path)
        events = transition(client, path, data["status"])["events"]
        assert events == data["events"]
        times = [datetime.fromisoformat(e["created_at"]) for e in events]
        assert times == sorted(times)

    @allure.testcase("TC-032")
    def test_notification(self, client, manager, order, config, playwright):
        path = order("notification")
        before = client.call(path)
        old = {n["id"] for n in client.call("notifications")["results"]}
        inbox = Inbox(playwright, config, config["users"]["client"]["email"])
        start = time.monotonic()
        manager.post(
            path + "/decision", {"action": "clarify", "reason": "Уточните материал"}
        )
        transition(client, path, "CLARIFICATION")
        while time.monotonic() - start < 300:
            items = client.call("notifications")["results"]
            if any(n["id"] not in old and n["order_id"] == before["id"] for n in items):
                break
            time.sleep(2)
        else:
            pytest.fail("Нет внутреннего уведомления за 5 минут")
        inbox.wait(re.escape(str(before["number"])), start + 300)

    @allure.testcase("TC-033")
    def test_chat(self, client, manager, order):
        path = order("chat") + "/messages"
        for author, reader, text in [
            (manager, client, "Какой цвет?"),
            (client, manager, "Белый"),
        ]:
            message = text + " " + uuid4().hex[:8]
            author.post(path, {"text": message})
            for actor in (reader, author):
                found = [m for m in actor.call(path) if m["text"] == message]
                assert len(found) == 1 and found[0]["author"]["full_name"]
                assert datetime.fromisoformat(found[0]["created_at"])

    @allure.testcase("TC-034")
    def test_revision(self, client, manager, order):
        path = order("revision")
        old = client.call(path)
        assert old["status"] == "CLARIFICATION"
        version = old["model"]["version"]
        client.call(
            path + "/messages",
            "POST",
            (200, 201),
            multipart={
                "text": "Исправленная версия",
                "file": file("revision.stl", FILES["stl"]),
            },
        )
        new = manager.call(path)
        assert new["id"] == old["id"] and new["model"]["version"] == version + 1
        assert manager.call(f"{path}/model/{version}/download")
        assert new["events"][: len(old["events"])] == old["events"]

    @allure.testcase("TC-035")
    def test_repeat(self, client, order):
        path = order("history")
        old = client.call(path)
        copy = client.post(path + "/repeat")
        assert copy["id"] != old["id"] and copy["status"] == "DRAFT"
        for key in ("quantity", "material", "technology"):
            assert copy[key] == old[key]
        client.update(f"orders/{copy['id']}", quantity=old["quantity"] + 1)
        assert client.call(path)["quantity"] == old["quantity"]

    @allure.testcase("TC-036")
    def test_privacy(self, client, portal, order):
        path = order("private")
        other = portal("second")
        version = other.call(path)["model"]["version"]
        for url in (path, f"{path}/model/{version}/download", path + "/messages"):
            client.call(url, expected=(403, 404))

    @allure.testcase("TC-037")
    def test_relogin(self, client, portal):
        path = create_draft(client)
        client.update(path, quantity=4)
        before = client.call(path)
        client.post("auth/logout", expected=(200, 204))
        client.call(path, expected=(401, 403))
        after = portal("client").call(path)
        assert after["quantity"] == 4 and after["model"] == before["model"]
        assert after["status"] == "DRAFT"

    @allure.testcase("TC-038")
    def test_transition(self, manager, order):
        path = order("transitions")
        before = manager.call(path)
        assert before["status"] == "CHECKED"
        manager.post(path + "/status", {"status": "COMPLETED"}, (400, 409, 422))
        assert manager.call(path)["events"] == before["events"]
        manager.post(path + "/decision", {"action": "approve"})
        result = transition(manager, path, "AWAITING_PAYMENT")
        assert result["events"][: len(before["events"])] == before["events"]

    @allure.testcase("TC-039")
    @pytest.mark.parametrize(
        "action,status",
        [("clarify", "CLARIFICATION"), ("reject", "REJECTED"), ("approve", "CHECKED")],
    )
    def test_decision(self, manager, order, action, status):
        path = order(action)
        data = manager.call(path)
        assert (
            data["status"] == "MANUAL_REVIEW" and data["model"] and data["validation"]
        )
        if action != "approve":
            manager.post(path + "/decision", {"action": action}, (400, 422))
            assert manager.call(path)["events"] == data["events"]
        reason = "Решение по тестовой модели"
        manager.post(path + "/decision", {"action": action, "reason": reason})
        result = transition(manager, path, status)
        if action != "approve":
            assert any(e.get("reason") == reason for e in result["events"])


def check_delivery(saved, expected):
    assert saved["delivery_method"]["id"] == expected["method"]
    assert float(saved["quote"]["cost_delivery"]) == expected["price"]
    assert saved["quote"]["estimated_days"] == expected["days"]


def create_draft(client):
    data = client.call(
        "orders", "POST", (200, 201), multipart={"file": file("part.stl", FILES["stl"])}
    )
    path = f"orders/{data['id']}"
    for _ in range(40):
        if client.call(path)["ready"]:
            return path
        time.sleep(1)
    pytest.fail("Черновик не готов за 40 с")


class Inbox:
    """Выделенный Mailpit. Читаем только новые письма тестового адресата."""

    def __init__(self, playwright, config, email):
        self.api = playwright.request.new_context(base_url=config["mailpit"])
        self.email = email
        self.old = set(self.ids())

    def ids(self):
        result = self.api.get("/api/v1/search", params={"query": "to:" + self.email})
        assert result.status == 200
        return [m["ID"] for m in result.json()["messages"]]

    def wait(self, pattern, deadline):
        try:
            while time.monotonic() < deadline:
                for mid in set(self.ids()) - self.old:
                    data = self.api.get("/api/v1/message/" + mid).json()
                    match = re.search(
                        pattern,
                        " ".join(
                            data.get(k) or "" for k in ("Subject", "Text", "HTML")
                        ),
                    )
                    if match and time.monotonic() <= deadline:
                        return match.groups()
                time.sleep(2)
            pytest.fail("Письмо не получено в отведённый срок")
        finally:
            self.api.dispose()


@pytest.mark.api
@allure.testcase("TC-008")
def test_password_reset(portal, playwright, config):
    guest = portal()
    email = "reset-" + uuid4().hex + "@" + config["mail_domain"]
    old = "Temp!" + uuid4().hex
    guest.post(
        "auth/register",
        {
            "full_name": "Тест Сброс",
            "email": email,
            "password": old,
            "client_type": "INDIVIDUAL",
            "consent": True,
        },
    )
    guest.post("auth/logout", expected=(200, 204))
    inbox = Inbox(playwright, config, email)
    guest.post("auth/password-reset", {"email": email})
    uid, token = inbox.wait(
        r"/reset-password/([\w-]+)/([\w-]+)", time.monotonic() + 300
    )
    new = "Next!" + uuid4().hex
    guest.post(
        "auth/password-reset/confirm", {"uid": uid, "token": token, "password": new}
    )
    guest.post("auth/login", {"email": email, "password": old}, (400, 401))
    guest.post("auth/login", {"email": email, "password": new})
    assert guest.call("auth/me")["email"] == email


@pytest.mark.ui
@allure.testcase("TC-005")
def test_login_form(portal, config):
    page = portal().ctx.new_page()
    page.goto("/login")
    user = config["users"]["client"]
    page.locator("input[type=email]").fill(user["email"])
    page.locator("input[type=password]").fill(user["password"])
    page.get_by_role("button", name="Войти").click()
    expect(page).to_have_url(re.compile("/orders/?$"))
    expect(page.get_by_role("link", name="Мои заказы")).to_be_visible()


def preview(client, ext):
    page = client.ctx.new_page()
    page.goto("/orders/new")
    with page.expect_response(
        lambda r: r.request.method == "POST" and urlsplit(r.url).path == "/api/orders"
    ) as created:
        page.locator("input[type=file]").set_input_files(
            file("part." + ext, FILES[ext])
        )
    assert created.value.status in (200, 201)
    expect(page.locator("canvas").first).to_be_visible(timeout=40000)
    saved = client.call("orders/" + str(created.value.json()["id"]))
    assert saved["model"]["file_name"] == "part." + ext


@pytest.mark.ui
@allure.testcase("TC-011")
def test_stl_viewer(client):
    preview(client, "stl")


@pytest.mark.ui
@allure.testcase("TC-012")
@pytest.mark.parametrize("ext", ["3mf", "obj"])
def test_viewer(client, ext):
    preview(client, ext)


@pytest.mark.ui
@allure.testcase("TC-017")
def test_upload_hint(client):
    page = client.ctx.new_page()
    page.goto("/orders/new")
    expect(
        page.get_by_text(re.compile("единицы измерения.*миллиметры"))
    ).to_be_visible()


@pytest.mark.api
@allure.testcase("TC-018")
def test_parameters(client, order, config):
    path = order("compatible")
    params = config["compatible"]
    client.update(path, **params)
    saved = client.call(path)
    for k, v in params.items():
        assert saved[k]["id"] == v


@pytest.mark.api
@allure.testcase("TC-019")
def test_incompatible(client, order, config):
    path = order("incompatible")
    before = client.call(path)
    client.call(
        path,
        "PATCH",
        (400, 422),
        data={"version": before["version"], **config["incompatible"]},
    )
    after = client.call(path)
    assert after["status"] == "DRAFT" and after["material"] == before["material"]


@pytest.mark.api
@allure.testcase("TC-020")
def test_finishing(client, order, config):
    assert len(config["finishing"]) >= 3
    path = order("finishing")
    for row in config["finishing"]:
        client.update(path, post_processing=row["ids"])
        saved = client.call(path)
        assert sorted(op["id"] for op in saved["post_processing"]) == sorted(row["ids"])
        assert float(saved["quote"]["total"]) == row["total"]
        assert saved["quote"]["estimated_days"] == row["days"]


@pytest.mark.api
@allure.testcase("TC-023")
def test_tariff(client, order, config):
    assert len({r["quantity"] for r in config["tariff"]}) >= 2
    path = order("tariff")
    for row in config["tariff"]:
        client.update(path, quantity=row["quantity"])
        saved = client.call(path)
        assert saved["quantity"] == row["quantity"]
        assert float(saved["quote"]["total"]) == row["total"]
        assert saved["quote"]["estimated_days"] == row["days"]
