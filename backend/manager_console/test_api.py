"""Проверка настоящего HTTP-клиента на временном сервере Django с CSRF."""
import asyncio

import pytest
from textual.widgets import DataTable, Input

from messaging.models import Message
from orders.models import Order, Status
from users.models import User

from .api import ApiError, OrdersAPI, SessionExpired
from .app import Detail, ManagerConsole, Queue


@pytest.fixture
def service(live_server):
    User.objects.create_user("manager@example.com", "test-pass", role="MANAGER")
    client = User.objects.create_user("anna@example.com", "test-pass", first_name="Анна")
    order = Order.objects.create(client=client, number="3DP-0042", status=Status.PRINTING)
    api = OrdersAPI(live_server.url)
    yield api, order
    api.logout()


def test_queue_and_production(service):
    api, order = service
    Order.objects.create(client=order.client, number="3DP-0043", status=Status.DRAFT)
    assert api.login("manager@example.com", "test-pass") == "manager@example.com"
    result = api.orders("Анна", "", 1)
    assert result["count"] == 1
    assert api.orders("0042", "READY", 1)["count"] == 0
    uid = result["results"][0]["id"]
    assert api.detail(uid)["available_transitions"][0]["to"] == "READY"
    assert api.priority(uid, 1)["priority"] == 1
    assert api.transition(uid, "READY", "")["status"] == "READY"
    done = api.transition(uid, "COMPLETED", "")
    assert done["available_transitions"] == []
    order.refresh_from_db()
    assert order.status == Status.COMPLETED
    assert order.events.count() == 3
    with pytest.raises(ApiError, match="приоритет"):
        api.priority(uid, 0)
    api.logout()
    with pytest.raises(SessionExpired):
        api.detail(uid)


def test_clarification_reaches_client(service):
    api, order = service
    order.status = Status.MANUAL_REVIEW
    order.save()
    api.login("manager@example.com", "test-pass")
    with pytest.raises(ApiError, match="причин"):
        api.transition(order.pk, "CLARIFICATION", "")
    question = "Какой диаметр отверстия?"
    changed = api.transition(order.pk, "CLARIFICATION", question)
    assert changed["status"] == "CLARIFICATION"
    assert Message.objects.get(order=order).text == question
    assert changed["events"][-1]["reason"] == question


def test_roles_and_wrong_password(service):
    api, _ = service
    with pytest.raises(ApiError, match="пароль"):
        api.login("manager@example.com", "wrong")
    with pytest.raises(ApiError, match="менеджеру"):
        api.login("anna@example.com", "test-pass")
    assert not api.cookies
    User.objects.create_superuser("admin@example.com", "test-pass")
    assert api.login("admin@example.com", "test-pass") == "admin@example.com"
    assert api.orders("", "", 1)["count"] == 1


def test_disallow_remote_http():
    with pytest.raises(ValueError, match="HTTPS"):
        OrdersAPI("http://example.com")


def test_terminal_against_django(service):
    api, order = service
    Order.objects.bulk_create([
        Order(client=order.client, number=f"EXTRA-{i}", status=Status.NEW) for i in range(20)
    ])

    async def wait_for(condition):
        # Переключение экрана и сетевой запрос завершаются в разное время.
        async with asyncio.timeout(15):
            while not condition():
                await asyncio.sleep(0.05)

    async def scenario():
        app = ManagerConsole(api)
        async with app.run_test() as pilot:
            app.screen.query_one("#email", Input).value = "manager@example.com"
            app.screen.query_one("#password", Input).value = "test-pass"
            await pilot.click("#login-button")
            await wait_for(lambda: isinstance(app.screen, Queue) and app.screen.query(DataTable)
                           and app.screen.query_one(DataTable).row_count == 20)
            await pilot.click("#next")
            await wait_for(lambda: app.screen.query_one(DataTable).row_count == 1)
            await pilot.press("enter")
            await wait_for(lambda: isinstance(app.screen, Detail) and app.screen.is_mounted)
            await pilot.press("f3", "down", "enter", "tab", "enter", "tab", "enter")
            await wait_for(lambda: isinstance(app.screen, Detail) and app.screen.order["status"] == "READY")

    asyncio.run(scenario())
    order.refresh_from_db()
    assert order.status == Status.READY
