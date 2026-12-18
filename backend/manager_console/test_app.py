"""Регрессии интерфейса через виртуальный терминал Textual."""
import asyncio

from textual.widgets import Button, DataTable, Input, Select

from .api import ApiError, SessionExpired
from .app import Chat, Confirm, Detail, Load, Login, ManagerConsole, PrinterPicker, Queue
from .demo import DemoOrders
from .forms import Price
from .preview import ModelView


def test_search_filter_and_empty_result():
    async def scenario():
        app = ManagerConsole(DemoOrders())
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            table = app.screen.query_one(DataTable)
            # Некоторые шрифты Windows заменяют значок возврата каретки знаком вопроса.
            assert str(app.screen.query_one("#open", Button).label) == "Открыть (Enter)"
            assert table.row_count == 7
            app.screen.query_one(Select).value = "PRINTING"
            await pilot.pause()
            assert table.row_count == 1
            await pilot.press("f2", "4", "2", "enter")
            assert table.row_count == 1
            await pilot.press("f2", "9", "enter")
            assert table.row_count == 0
            assert app.screen.query_one("#open").disabled
            await pilot.press("escape")
            assert table.row_count == 7

    asyncio.run(scenario())


def test_confirm_changes_and_terminal_state():
    async def scenario():
        app = ManagerConsole(DemoOrders())
        async with app.run_test() as pilot:
            await pilot.press("enter", "f4", "escape")
            assert isinstance(app.screen, Detail)
            assert app.screen.order["priority"] == 1
            await pilot.press("f4", "tab", "enter")
            assert app.screen.order["priority"] == 0
            for status in ("READY", "COMPLETED"):
                await pilot.press("f3", "down", "enter", "tab", "enter")
                assert isinstance(app.screen, Confirm)
                await pilot.press("tab", "enter")
                assert app.screen.order["status"] == status
            assert app.screen.query_one("#priority", Button).disabled
            assert app.screen.query_one(Select).disabled
            await pilot.press("escape", "enter")
            assert app.screen.order["number"] == "3DP-1042"
            assert len(app.screen.order["events"]) == 3

    asyncio.run(scenario())


def test_filters_load_and_reset():
    async def scenario():
        app = ManagerConsole(DemoOrders())
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("f3")
            app.screen.query_one("#material", Select).value = "PETG"
            app.screen.query_one("#priority", Select).value = "0"
            app.screen.query_one("#ordering", Select).value = "number"
            app.screen.query_one("#date_from", Input).value = "2000-01-01"
            await pilot.click("#apply")
            assert app.screen.query_one(DataTable).row_count == 1
            await pilot.press("enter")
            assert app.screen.order["number"] == "3DP-1037"
            await pilot.press("escape", "escape", "f6")
            assert isinstance(app.screen, Load)
            await pilot.press("escape")
            assert app.screen.query_one(DataTable).row_count == 7

    asyncio.run(scenario())


def test_review_price_chat_and_model():
    async def scenario():
        app = ManagerConsole(DemoOrders())
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("down", "enter", "f8")
            assert isinstance(app.screen, Price)
            for key, value in [("amount", "1500"), ("estimated_days", "3"), ("print_hours", "2,5")]:
                app.screen.query_one("#" + key, Input).value = value
            await pilot.click("#save")
            assert isinstance(app.screen, Price)
            await pilot.press(*"Смета")
            await pilot.click("#save")
            assert app.screen.order["quote"]["print_hours"] == 2.5
            await pilot.press("f8")
            app.screen.query_one("#adjustment", Input).value = "-50"
            app.screen.query_one("#reason", Input).value = "Скидка"
            await pilot.click("#save")
            assert app.screen.order["total"] == 1450
            await pilot.press("f7", *"Тест", "enter")
            assert isinstance(app.screen, Chat)
            assert app.screen.messages[-1]["text"] == "Тест"
            await pilot.press("escape", "f9", "right", "plus")
            assert isinstance(app.screen, ModelView)
            assert app.screen.yaw > 0.6 and app.screen.zoom > 1.1
            await pilot.press("escape")
            assert isinstance(app.screen, Detail)
            app.api.role = "MANAGER"
            await pilot.press("f5", "f8")
            assert isinstance(app.screen, Detail)
            assert not app.screen.query_one("#price").display

    asyncio.run(scenario())


def test_assign_and_reassign_before_printing():
    async def scenario():
        app = ManagerConsole(DemoOrders())
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("f2", *"1037", "enter", "enter")
            await pilot.press("f3", "down", "enter", "tab", "enter")
            assert isinstance(app.screen, PrinterPicker)
            assert not app.screen.query_one("#printer-reason").display
            await pilot.click("#assign")
            assert app.screen.order["status"] == "DISTRIBUTED"
            assert app.screen.order["assignment"]["printer"] == "FDM-01"
            await pilot.press("f6")
            app.screen.query_one("#printer", Select).value = "FDM-04"
            await pilot.pause()
            await pilot.click("#assign")
            assert isinstance(app.screen, PrinterPicker)
            await pilot.press(*"Срочно")
            await pilot.click("#assign")
            assert app.screen.order["assignment"]["printer"] == "FDM-04"
            assert app.screen.order["events"][-1]["reason"] == "Срочно"
            await pilot.press("f3", "down", "enter", "tab", "enter", "tab", "enter", "f6")
            assert app.screen.order["status"] == "PRINTING"

    asyncio.run(scenario())


def test_require_reason():
    async def scenario():
        app = ManagerConsole(DemoOrders())
        async with app.run_test() as pilot:
            await pilot.press("down", "enter")
            app.screen.query_one(Select).value = "CLARIFICATION"
            await pilot.pause()
            await pilot.click("#change")
            await pilot.click("#confirm-button")
            assert isinstance(app.screen, Confirm)
            await pilot.press(*"Размер?")
            await pilot.click("#confirm-button")
            assert app.screen.order["events"][0]["reason"] == "Размер?"

    asyncio.run(scenario())


def test_login_and_expired_session():
    class Server:
        origin = "http://localhost:8000"

        def login(self, email, password):
            if password != "valid":
                raise ApiError("Пароль не подходит")
            return email

        def orders(self, *args):
            return DemoOrders().orders(*args)

        def detail(self, uid):
            raise SessionExpired("Войдите снова.")

    async def scenario():
        app = ManagerConsole(Server())
        async with app.run_test() as pilot:
            app.screen.query_one("#email", Input).value = "user@example.com"
            await pilot.press("enter", "x", "enter")
            assert app.screen.query_one("#password", Input).value == ""
            app.screen.query_one("#password", Input).value = "valid"
            await pilot.press("enter")
            assert isinstance(app.screen, Queue)
            await pilot.press("enter")
            assert isinstance(app.screen, Login)
            assert not app.account

    asyncio.run(scenario())
