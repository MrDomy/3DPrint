"""Проверка настоящего HTTP-клиента на временном сервере Django с CSRF."""
import asyncio

import pytest
from django.core.management import call_command
from textual.widgets import DataTable, Input

from catalog.models import Color, Material, Technology
from messaging.models import Message
from models_app.models import ModelVersion, PrintModel
from orders.models import Order, Status
from orders import services
from users.models import User

from .api import ApiError, OrdersAPI, SessionExpired
from .app import Detail, ManagerConsole, Queue
from .presentation import load_text, messages_text, order_description
from .preview import load_surface, project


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


def test_admin_distributes_paid_metal_order(service):
    api, order = service
    call_command("loaddata", "initial_catalog", verbosity=0)
    User.objects.create_superuser("admin@example.com", "test-pass")
    order.status = Status.MANUAL_REVIEW
    order.technology = Technology.objects.get(code="DMLS")
    order.material = Material.objects.get(name="Нержавеющая сталь 316L")
    order.color = Color.objects.get(name="металлик")
    order.save()
    model = PrintModel.objects.create(owner=order.client, original_name="cube.stl", format="stl", size=684)
    ModelVersion.objects.create(
        order=order, print_model=model, version=1, file_name="cube.stl", format="stl",
        size_bytes=684, bbox_x=20, bbox_y=20, bbox_z=20,
    )
    api.login("admin@example.com", "test-pass")
    assert api.role == "ADMIN"
    values = {"amount": "9628", "print_hours": "2", "estimated_days": 1,
              "model_version": 1, "reason": "Расчёт технолога"}
    assert api.price(order.pk, values)["total"] == 9628
    adjusted = api.price(order.pk, {"adjustment": "-100", "reason": "Скидка"})
    assert adjusted["total"] == 9528
    assert "Скидка" in order_description(adjusted).plain
    assert api.transition(order.pk, "CHECKED", "")["status"] == "CHECKED"
    assert api.transition(order.pk, "AWAITING_PAYMENT", "")["status"] == "AWAITING_PAYMENT"
    services.pay(order, order.client)
    assert [t["to"] for t in api.detail(order.pk)["available_transitions"]] == ["CANCELLED"]
    printers = api.recommendation(order.pk)["top"]
    assert [p["printer"] for p in printers] == ["DMLS-01"]
    assigned = api.assign(order.pk, printers[0]["printer_id"], "")
    assert assigned["status"] == "DISTRIBUTED"
    assert assigned["assignment"]["printer"] == "DMLS-01"
    choices = api.choices()
    assert any(m["id"] == str(order.material_id) for m in choices["material"])
    workshop = next(w for w in choices["workshop"] if w["name"] == assigned["assignment"]["workshop"])
    filters = {"material": str(order.material_id), "workshop": workshop["id"], "ordering": "-workshop"}
    assert api.orders("", "DISTRIBUTED", 1, filters)["count"] == 1
    assert "DMLS-01" in load_text(api.load()).plain
    assert len(assigned["events"]) > 5
    assert "Расчёт технолога" in order_description(assigned).plain
    assert api.transition(order.pk, "PRINTING", "")["status"] == "PRINTING"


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
    services.post_message(order, order.client, "Диаметр 12 мм")
    assert "Диаметр 12 мм" in messages_text(api.messages(order.pk)).plain
    assert api.send(order.pk, "Принято")["text"] == "Принято"


def test_chat_model_upload_and_preview(service, tmp_path, settings):
    import trimesh

    settings.STORAGES = {**settings.STORAGES, "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage", "OPTIONS": {"location": tmp_path},
    }}
    api, order = service
    order.status = Status.MANUAL_REVIEW
    order.save()
    api.login("manager@example.com", "test-pass")
    path = tmp_path / "деталь.stl"
    path.write_bytes(trimesh.creation.box(extents=(12, 25, 8)).export(file_type="stl"))
    message = api.send(order.pk, "Новая модель", str(path))
    assert message["model_version"] == 1
    assert api.messages(order.pk)[0]["text"] == "Новая модель"
    assert api.detail(order.pk)["model"]["file_name"] == path.name
    surface = load_surface(api.model(order.pk, 1), "STL")
    frame = project(surface, 60, 20, 0, 0, 1)
    assert frame.strip() and frame != project(surface, 60, 20, 1, 0, 1)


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
