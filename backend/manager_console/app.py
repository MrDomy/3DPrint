"""Экраны консоли менеджера. Решения о доступных переходах принимает сервер."""
import asyncio

from rich.text import Text
from textual import on
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.theme import Theme
from textual.widgets import Button, DataTable, Footer, Input, Label, Select, Static

from .api import ApiError, SessionExpired
from .demo import DemoOrders, STATUSES

FINAL = {"CANCELLED", "REJECTED", "COMPLETED"}
PRIORITY = ["Обычный", "Высокий"]

# Светлая палитра из frontend/src/index.css для Textual и текста Rich.
MUTED = "#786c66"
ACCENT_DARK = "#9f4d3e"
PRINT_THEME = Theme(
    name="3dprint-light",
    dark=False,
    background="#fff8f2",
    foreground="#332b28",
    surface="#fffcf8",
    panel="#f8e9e3",
    primary="#b8614e",
    accent=ACCENT_DARK,
    variables={
        "print-muted": MUTED,
        "print-border": "#e7b5a7",
        "print-on-accent": "#fffaf7",
    },
)


def money(total):
    return "-" if total is None else f"{total:,} руб.".replace(",", " ")


def field(order, key, subkey="name"):
    return (order.get(key) or {}).get(subkey) or "-"


def heading(title, account):
    with Horizontal(classes="bar"):
        yield Label("3DPrint", classes="brand")
        yield Label(title, classes="title", markup=False)
        yield Label(account, markup=False, classes="account")


class ManagerScreen(Screen):
    async def request(self, method, *args):
        try:
            return await asyncio.to_thread(method, *args)
        except SessionExpired as exc:
            self.app.account = ""
            if isinstance(self, Detail):
                self.app.pop_screen()
            self.app.switch_screen(Login())
            self.app.notify(str(exc), severity="warning")
        except ApiError as exc:
            self.notify(str(exc), severity="error", timeout=6)
        return None


class Login(ManagerScreen):
    def compose(self) -> ComposeResult:
        with Vertical(id="login"):
            yield Label("3DPrint   /   Вход для сотрудников", classes="section")
            yield Static(self.app.api.origin, markup=False, classes="muted")
            yield Input(placeholder="Электронная почта", id="email")
            yield Input(placeholder="Пароль", password=True, id="password")
            yield Button("Войти", id="login-button", variant="primary")
        yield Footer()

    @on(Input.Submitted, "#email")
    def focus_password(self):
        self.query_one("#password").focus()

    @on(Input.Submitted, "#password")
    @on(Button.Pressed, "#login-button")
    async def login(self):
        email = self.query_one("#email", Input).value.strip()
        password = self.query_one("#password", Input)
        if not email or not password.value:
            self.notify("Введите почту и пароль.", severity="warning")
            return
        value, password.value = password.value, ""
        account = await self.request(self.app.api.login, email, value)
        if account:
            self.app.account = account
            self.app.switch_screen(Queue())
        else:
            password.focus()


class Queue(ManagerScreen):
    BINDINGS = [
        ("f2", "search", "Поиск"), ("f5", "refresh", "Обновить"),
        ("escape", "reset", "Сбросить"),
    ]

    def __init__(self):
        super().__init__()
        self.page = 1
        self.selected = None
        self.filters = ("", "")

    def compose(self) -> ComposeResult:
        yield from heading("Очередь заказов", self.app.account)
        with Horizontal(classes="toolbar"):
            yield Input(placeholder="Номер, имя или почта", id="query")
            yield Select([("Все статусы", "")] + [(v, k) for k, v in STATUSES.items()],
                         value="", allow_blank=False, id="status")
            yield Button("Найти", id="find", variant="primary")
        yield Static("", id="summary", classes="muted", markup=False)
        yield DataTable(id="orders", cursor_type="row", zebra_stripes=True)
        with Horizontal(classes="actions"):
            yield Button("Открыть (Enter)", id="open", variant="primary")
            yield Static("", id="pages")
            yield Button("Назад", id="prev")
            yield Button("Далее", id="next")
        yield Footer()

    def on_mount(self):
        table = self.query_one(DataTable)
        table.add_columns("Заказ", "Статус", "Приоритет", "Клиент", "Материал", "Сумма")
        table.focus()

    async def on_screen_resume(self):
        if self.app.account:
            await self.action_refresh()

    def action_search(self):
        self.query_one("#query").focus()

    async def action_reset(self):
        self.query_one(Input).value = ""
        self.query_one(Select).value = ""
        await self.find()

    @on(Input.Submitted, "#query")
    @on(Button.Pressed, "#find")
    async def find(self):
        self.filters = self.query_one(Input).value.strip(), self.query_one(Select).value
        self.page, self.selected = 1, None
        await self.action_refresh()

    @on(Select.Changed, "#status")
    async def filter_status(self, event):
        if event.value != self.filters[1]:
            await self.find()

    @on(Button.Pressed, "#prev")
    @on(Button.Pressed, "#next")
    async def change_page(self, event):
        self.page += 1 if event.button.id == "next" else -1
        self.selected = None
        await self.action_refresh()

    async def action_refresh(self):
        table = self.query_one(DataTable)
        summary = self.query_one("#summary", Static)
        summary.update("Загружаем заказы...")
        for button in self.query(Button):
            button.disabled = button.id != "find"
        table.clear()
        page = await self.request(self.app.api.orders, *self.filters, self.page)
        if page is None:
            summary.update("Не удалось получить очередь. Нажмите F5 для повтора.")
            return
        if not page["results"] and self.page > 1:
            self.page = 1
            await self.action_refresh()
            return
        cursor = 0
        for i, row in enumerate(page["results"]):
            urgent = row["priority"]
            if row["id"] == self.selected:
                cursor = i
            table.add_row(
                Text(row["number"], style="bold"),
                Text(row["status_label"], style=ACCENT_DARK if row["status"] == "READY" else ""),
                Text(PRIORITY[urgent], style=f"bold {ACCENT_DARK}" if urgent else ""),
                Text(row["client"]["full_name"], overflow="ellipsis", no_wrap=True),
                Text(field(row, "material")), Text(money(row["total"]), justify="right"), key=row["id"],
            )
        count, size = page["count"], page["page_size"]
        pages = max(1, (count + size - 1) // size)
        summary.update(f"Заказов: {count}    Сначала высокий приоритет" if count
                       else "Заказы не найдены. Измените фильтры или нажмите Esc.")
        self.query_one("#pages", Static).update(f"Страница {self.page} из {pages}")
        self.query_one("#prev").disabled = self.page <= 1
        self.query_one("#next").disabled = self.page >= pages
        self.query_one("#open").disabled = not table.row_count
        table.move_cursor(row=cursor)
        table.focus()

    @on(DataTable.RowSelected)
    @on(Button.Pressed, "#open")
    async def open_order(self):
        table = self.query_one(DataTable)
        if table.row_count:
            self.selected = table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value
            order = await self.request(self.app.api.detail, self.selected)
            if order:
                self.app.push_screen(Detail(order))


class Confirm(ModalScreen):
    BINDINGS = [("escape", "dismiss", "Назад")]

    def __init__(self, title, reason_required):
        super().__init__()
        self.title_text = title
        self.reason_required = reason_required

    def compose(self) -> ComposeResult:
        with Vertical(id="confirm"):
            yield Static(self.title_text, markup=False, classes="section")
            if self.reason_required:
                yield Input(placeholder="Причина или вопрос клиенту", id="reason")
            with Horizontal(classes="actions"):
                yield Button("Назад", id="back")
                yield Button("Подтвердить", id="confirm-button", variant="primary")

    @on(Button.Pressed, "#back")
    def cancel(self):
        self.dismiss()

    @on(Button.Pressed, "#confirm-button")
    def accept(self):
        reason = self.query_one(Input).value.strip() if self.reason_required else ""
        if self.reason_required and not reason:
            self.notify("Укажите причину или задайте вопрос.", severity="warning")
            self.query_one(Input).focus()
            return
        self.dismiss(reason)


def order_description(order):
    client = order["client"]
    material = field(order, "material")
    technology = field(order, "technology", "code")
    lines = [
        ("Клиент", f"{client['full_name']}   {client['email']}"),
        ("Модель", field(order, "model", "file_name")),
        ("Печать", f"{technology}   /   {material}   /   {order['quantity']} шт."),
        ("Принтер", field(order, "assignment", "printer")),
        ("Получение", field(order, "delivery_method")),
        ("Сумма", money(order["total"])),
        ("Комментарий", order.get("comment") or "-"),
    ]
    body = Text()
    for label, value in lines:
        body.append(f"{label:<14}", style=MUTED).append(str(value) + "\n")
    body.append("\nПоследние события\n", style=f"bold {ACCENT_DARK}")
    if not order["events"]:
        body.append("Изменений пока нет.", style=MUTED)
    for event in reversed(order["events"][-5:]):
        target = event.get("to_status")
        action = STATUSES.get(target) or {
            "PRIORITY_CHANGED": "Изменение приоритета", "CREATED": "Создание",
            "MESSAGE": "Сообщение", "ASSIGNED": "Назначение принтера",
            "MANUAL_QUOTE_SET": "Расчёт вручную", "REPEATED": "Повтор заказа",
        }.get(event["type"], event["type"])
        body.append(event["created_at"][:16].replace("T", " ") + "  ", style=MUTED)
        body.append(f"{action}  /  {event['actor']}\n")
        if event.get("reason"):
            body.append(f"  {event['reason']}\n")
    return body


class Detail(ManagerScreen):
    BINDINGS = [
        ("escape", "back", "К очереди"), ("f3", "status", "Статус"),
        ("f4", "priority", "Приоритет"), ("f5", "refresh", "Обновить"),
    ]

    def __init__(self, order):
        super().__init__()
        self.order = order

    def compose(self) -> ComposeResult:
        yield from heading(f"Заказ {self.order['number']}", self.app.account)
        yield Static("", classes="section", id="state", markup=False)
        with VerticalScroll():
            yield Static("", id="description")
        with Horizontal(classes="actions"):
            yield Button("Назад", id="close")
            yield Button("Приоритет", id="priority")
            yield Select([], prompt="Новый статус", id="target")
            yield Button("Изменить", id="change", variant="primary", disabled=True)
        yield Footer()

    def on_mount(self):
        self.show_order(self.order)

    def show_order(self, order):
        self.order = order
        self.query_one("#state", Static).update(
            f"{order['status_label']}     /     Приоритет: {PRIORITY[order['priority']].lower()}"
        )
        self.query_one("#description", Static).update(order_description(order))
        self.query_one("#priority").disabled = order["status"] in FINAL
        options = [(item["label"], item["to"]) for item in order["available_transitions"]]
        select = self.query_one(Select)
        select.set_options(options)
        select.disabled = not options
        select.prompt = "Новый статус" if options else "Нет переходов"
        self.query_one("#change").disabled = True

    @on(Select.Changed)
    def target_changed(self, event):
        self.query_one("#change").disabled = event.value is Select.BLANK

    @on(Button.Pressed, "#close")
    def action_back(self):
        self.app.pop_screen()

    async def action_refresh(self):
        order = await self.request(self.app.api.detail, self.order["id"])
        if order:
            self.show_order(order)

    def action_status(self):
        select = self.query_one(Select)
        if not select.disabled:
            select.focus()
            select.action_show_overlay()

    @on(Button.Pressed, "#priority")
    def action_priority(self):
        if self.order["status"] not in FINAL:
            priority = 1 - self.order["priority"]
            self.confirm(f"Установить {PRIORITY[priority].lower()} приоритет?", priority=priority)

    @on(Button.Pressed, "#change")
    def change(self):
        target = self.query_one(Select).value
        for item in self.order["available_transitions"]:
            if item["to"] == target:
                self.confirm(f"Перевести заказ в «{item['label']}»?", target=target,
                             reason_required=item["reason_required"])
                break

    def confirm(self, question, *, target=None, priority=None, reason_required=False):
        async def apply(reason):
            if reason is None:
                return
            api = self.app.api
            if target is None:
                updated = await self.request(api.priority, self.order["id"], priority)
            else:
                updated = await self.request(api.transition, self.order["id"], target, reason)
            if updated:
                self.show_order(updated)
            elif self.app.account:
                await self.action_refresh()

        self.app.push_screen(Confirm(f"{self.order['number']}    {question}", reason_required), apply)


class ManagerConsole(App):
    CSS_PATH = "console.tcss"
    BINDINGS = [("f10", "quit", "Выйти")]
    ENABLE_COMMAND_PALETTE = False

    def __init__(self, api):
        super().__init__()
        self.register_theme(PRINT_THEME)
        self.theme = PRINT_THEME.name
        self.api = api
        self.account = "ДЕМО" if isinstance(api, DemoOrders) else ""

    def on_mount(self):
        self.push_screen(Queue() if self.account else Login())
