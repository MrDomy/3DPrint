"""Регрессии интерфейса через виртуальный терминал Textual."""
import asyncio

from textual.widgets import Button, DataTable, Input, Select

from .api import ApiError, SessionExpired
from .app import Confirm, Detail, Login, ManagerConsole, Queue
from .demo import DemoOrders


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
            assert table.row_count == 2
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
