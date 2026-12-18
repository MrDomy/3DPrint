"""Экраны консоли менеджера. Решения о доступных переходах принимает сервер."""
import asyncio

from rich.text import Text
from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.theme import Theme
from textual.widgets import Button, DataTable, Footer, Input, Label, Select, Static

from .api import ApiError, SessionExpired
from .demo import DemoOrders, STATUSES
from .forms import Filters, ORDERING, Price, can_price
from .presentation import (
    ACCENT_DARK, MUTED, field, load_text, messages_text, money, order_description, schedule,
)
from .preview import ModelView, load_surface

FINAL = {"CANCELLED", "REJECTED", "COMPLETED"}
PRIORITY = ["Обычный", "Высокий"]

# Светлая палитра из frontend/src/index.css для Textual и текста Rich.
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
            while isinstance(self.app.screen, (Detail, Chat, Load)):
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
        ("f2", "search", "Поиск"), ("f3", "filters", "Фильтры"),
        ("f5", "refresh", "Обновить"), ("f6", "load", "Загрузка"), ("escape", "reset", "Сбросить"),
    ]

    def __init__(self):
        super().__init__()
        self.page = 1
        self.selected = None
        self.filters = ("", "")
        self.extra = {}
        self.filter_labels = []
        self.refresh_id = 0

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

    async def on_mount(self):
        table = self.query_one(DataTable)
        table.add_columns("Заказ", "Статус", "Приоритет", "Клиент", "Материал", "Сумма", "Цех", "Дата")
        table.focus()
        await self.action_refresh()

    async def order_closed(self, result):
        if self.app.account:
            await self.action_refresh()

    def action_search(self):
        self.query_one("#query").focus()

    async def action_filters(self):
        choices = await self.request(self.app.api.choices)
        if choices is None:
            return

        async def apply(values):
            if values is not None:
                self.extra = values
                self.filter_labels = []
                if "priority" in values:
                    self.filter_labels.append(PRIORITY[int(values["priority"])])
                for key in ("material", "workshop"):
                    self.filter_labels.extend(x["name"] for x in choices[key] if x["id"] == values.get(key))
                if "date_from" in values or "date_to" in values:
                    self.filter_labels.append(f"{values.get('date_from', '...')} - {values.get('date_to', '...')}")
                await self.find()

        self.app.push_screen(Filters(choices, self.extra), apply)

    def action_load(self):
        self.app.push_screen(Load())

    async def action_reset(self):
        self.extra = {}
        self.filter_labels = []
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
        self.refresh_id += 1
        request_id = self.refresh_id
        table = self.query_one(DataTable)
        summary = self.query_one("#summary", Static)
        summary.update("Загружаем заказы...")
        for button in self.query(Button):
            button.disabled = button.id != "find"
        table.clear()
        page = await self.request(self.app.api.orders, *self.filters, self.page, self.extra)
        if request_id != self.refresh_id:
            return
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
                Text(field(row, "material")), Text(money(row["total"]), justify="right"),
                Text(row.get("workshop_name") or "-"), Text(row["created_at"][:10]), key=row["id"],
            )
        count, size = page["count"], page["page_size"]
        pages = max(1, (count + size - 1) // size)
        ordering = ORDERING[self.extra.get("ordering", "-priority")]
        suffix = "    " + " / ".join(self.filter_labels)
        summary.update(f"Заказов: {count}    {ordering}{suffix}" if count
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
                self.app.push_screen(Detail(order), self.order_closed)


class Load(ManagerScreen):
    BINDINGS = [("escape", "back", "К очереди"), ("f5", "refresh", "Обновить")]

    def compose(self) -> ComposeResult:
        yield from heading("Загрузка оборудования", self.app.account)
        with VerticalScroll():
            yield Static("Загрузка...", id="load-plan")
        yield Footer()

    async def on_mount(self):
        await self.action_refresh()

    async def action_refresh(self):
        data = await self.request(self.app.api.load)
        if data is not None:
            self.query_one("#load-plan", Static).update(load_text(data))

    def action_back(self):
        self.app.pop_screen()


class Chat(ManagerScreen):
    BINDINGS = [("escape", "back", "К заказу"), ("f5", "refresh", "Обновить")]

    def __init__(self, order):
        super().__init__()
        self.order = order
        self.messages = None

    def compose(self) -> ComposeResult:
        yield from heading(f"Переписка   /   {self.order['number']}", self.app.account)
        with VerticalScroll(id="thread"):
            yield Static("Загружаем переписку...", id="messages")
        if self.order["status"] in ("MANUAL_REVIEW", "CLARIFICATION"):
            yield Input(placeholder="Путь к исправленной модели (необязательно)", id="attachment")
        with Horizontal(classes="actions"):
            yield Input(placeholder="Сообщение клиенту", id="message")
            yield Button("Отправить", id="send", variant="primary")
        yield Footer()

    async def on_mount(self):
        self.query_one("#message").focus()
        self.set_interval(15, self.action_refresh)
        await self.action_refresh()

    async def action_refresh(self):
        if self.app.screen is not self:
            return
        messages = await self.request(self.app.api.messages, self.order["id"])
        if messages is not None and messages != self.messages:
            thread = self.query_one("#thread", VerticalScroll)
            follow = self.messages is None or thread.is_vertical_scroll_end
            self.messages = messages
            self.query_one("#messages", Static).update(messages_text(messages))
            if follow:
                thread.scroll_end(animate=False)
            else:
                self.notify("В переписке появились новые сообщения.")

    @on(Input.Submitted, "#message")
    @on(Button.Pressed, "#send")
    async def send(self):
        message = self.query_one("#message", Input)
        attachment = next(iter(self.query("#attachment")), None)
        path = attachment.value.strip().strip('"') if attachment else ""
        text = message.value.strip()
        if not text and not path:
            self.notify("Введите текст или выберите файл.", severity="warning")
            return
        sent = await self.request(self.app.api.send, self.order["id"], text, path)
        if sent:
            message.value = ""
            if attachment:
                attachment.value = ""
            self.messages = None
            await self.action_refresh()
            message.focus()

    def action_back(self):
        self.dismiss()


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


class PrinterPicker(ModalScreen):
    BINDINGS = [("escape", "dismiss", "Назад")]

    def __init__(self, order, recommendation):
        super().__init__()
        self.order = order
        self.printers = recommendation["top"] + recommendation["others"]
        self.manual = {p["printer_id"] for p in recommendation["others"]}
        self.excluded = recommendation.get("excluded", [])
        self.error_code = recommendation.get("error_code")

    def compose(self) -> ComposeResult:
        with Vertical(id="printer-picker"):
            yield Static(f"{self.order['number']}    Выбор принтера", markup=False, classes="section")
            if self.printers:
                options = []
                for printer in self.printers:
                    pid = printer["printer_id"]
                    label = f"{printer['printer']}  /  {printer['workshop']}  /  очередь {printer['queue_hours']:g} ч"
                    if pid in self.manual:
                        label += "  /  вручную"
                    options.append((Text(label), pid))
                current = (self.order.get("assignment") or {}).get("printer_id")
                selected = current if any(pid == current for _, pid in options) else options[0][1]
                yield Select(options, value=selected, allow_blank=False, id="printer")
                yield Static("", id="printer-info", classes="muted", markup=False)
                yield Input(placeholder="Причина выбора принтера", id="printer-reason")
            else:
                yield Static(f"{self.error_code or 'E-06'}   Нет подходящих принтеров.", classes="section")
            if self.excluded:
                yield Static("Исключённые принтеры", classes="muted")
                reasons = {
                    "NOT_ACTIVE": "принтер не в работе", "TECHNOLOGY": "другая технология",
                    "MATERIAL": "не подходит материал", "COLOR": "недоступен цвет",
                    "SIZE": "модель не помещается", "SPECIALIZATION": "другая специализация",
                    "WORKSHOP": "не подходит цех",
                }
                with VerticalScroll(id="excluded", classes="compact" if self.printers else ""):
                    for printer in self.excluded:
                        why = ", ".join(reasons.get(code, code) for code in printer["reasons"])
                        yield Static(f"{printer['printer']}: {why}", markup=False)
            with Horizontal(classes="actions"):
                yield Button("Назад", id="back")
                if self.printers:
                    yield Button("Назначить", id="assign", variant="primary")

    @on(Select.Changed, "#printer")
    def printer_changed(self, event):
        manual = event.value in self.manual
        self.query_one("#printer-reason").display = manual
        info = "Вне тройки рекомендаций. Укажите причину выбора." if manual else "Рекомендованный принтер."
        if self.order["status"] == "PAID":
            info += " Заказ перейдёт в статус «Распределён»."
        selected = next((p for p in self.printers if p["printer_id"] == event.value), None)
        if selected:
            window = f"Score {selected['score']:g}   /   {schedule(selected)}"
            self.query_one("#printer-info", Static).update(f"{window}\n{info}")

    @on(Button.Pressed, "#back")
    def cancel(self):
        self.dismiss()

    @on(Button.Pressed, "#assign")
    def assign(self):
        pid = self.query_one("#printer", Select).value
        reason = self.query_one("#printer-reason", Input)
        if pid in self.manual and not reason.value.strip():
            self.notify("Укажите причину выбора принтера.", severity="warning")
            reason.focus()
            return
        self.dismiss((pid, reason.value.strip() if pid in self.manual else ""))


class Detail(ManagerScreen):
    BINDINGS = [
        ("escape", "back", "К очереди"), ("f3", "status", "Статус"),
        ("f4", "priority", "Приоритет"), ("f5", "refresh", "Обновить"),
        ("f6", "printer", "Принтер"),
        Binding("f7", "chat", show=False), Binding("f8", "price", show=False),
        Binding("f9", "model", show=False),
    ]

    def __init__(self, order):
        super().__init__()
        self.order = order

    def compose(self) -> ComposeResult:
        yield from heading(f"Заказ {self.order['number']}", self.app.account)
        with Horizontal(id="detail-tools"):
            yield Static("", id="state", markup=False)
            yield Button("F7 Чат", id="chat")
            yield Button("F8 Смета", id="price")
            yield Button("F9 3D", id="model")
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
        self.query_one(VerticalScroll).focus()

    def show_order(self, order):
        self.order = order
        self.query_one("#state", Static).update(
            f"{order['status_label']}  /  Приоритет: {PRIORITY[order['priority']].lower()}"
        )
        self.query_one("#description", Static).update(order_description(order))
        self.query_one("#priority").disabled = order["status"] in FINAL
        self.query_one("#price").display = self.check_action("price", ())
        self.query_one("#model").display = self.check_action("model", ())
        labels = {"CHECKED": "Одобрить заказ", "AWAITING_PAYMENT": "Одобрить и отправить на оплату"}
        options = [(labels.get(item["to"], item["label"]), item["to"]) for item in order["available_transitions"]
                   if item["to"] != "DISTRIBUTED"]
        if order["status"] == "PAID":
            options.insert(0, ("Распределить на принтер", "ASSIGN"))
        self.refresh_bindings()
        select = self.query_one(Select)
        select.set_options(options)
        select.disabled = not options
        select.prompt = "Новый статус" if options else "Нет переходов"
        if order["status"] == "PAID":
            select.prompt = "Выбрать принтер (F6)"
        self.query_one("#change").disabled = True

    @on(Select.Changed)
    def target_changed(self, event):
        self.query_one("#change").disabled = event.value is Select.BLANK

    @on(Button.Pressed, "#close")
    def action_back(self):
        self.dismiss()

    async def action_refresh(self):
        order = await self.request(self.app.api.detail, self.order["id"])
        if order:
            self.show_order(order)

    def action_status(self):
        select = self.query_one(Select)
        if not select.disabled:
            select.focus()
            select.action_show_overlay()

    def check_action(self, action, parameters):
        if action == "model":
            return bool(self.order.get("model"))
        if action == "price":
            return getattr(self.app.api, "role", None) == "ADMIN" and can_price(self.order)
        if action == "printer":
            return self.order["status"] in ("PAID", "DISTRIBUTED")
        return super().check_action(action, parameters)

    @on(Button.Pressed, "#chat")
    def action_chat(self):
        self.app.push_screen(Chat(self.order), self.chat_closed)

    async def chat_closed(self, result):
        if self.app.account:
            await self.action_refresh()

    @on(Button.Pressed, "#model")
    async def action_model(self):
        model = self.order["model"]
        self.notify("Загружаем модель...", timeout=1)
        data = await self.request(self.app.api.model, self.order["id"], model["version"])
        if data is not None:
            surface = await self.request(load_surface, data, model["format"])
            if surface is not None:
                self.app.push_screen(ModelView(model, surface))

    @on(Button.Pressed, "#price")
    def action_price(self):
        async def apply(values):
            if values is not None:
                updated = await self.request(self.app.api.price, self.order["id"], values)
                if updated:
                    self.show_order(updated)
                elif self.app.account:
                    await self.action_refresh()

        self.app.push_screen(Price(self.order), apply)

    async def action_printer(self):
        order_id = self.order["id"]
        recommendation = await self.request(self.app.api.recommendation, order_id)
        if recommendation is None:
            return

        async def apply(choice):
            if choice is None:
                return
            updated = await self.request(self.app.api.assign, order_id, *choice)
            if updated:
                self.show_order(updated)
            elif self.app.account:
                await self.action_refresh()

        self.app.push_screen(PrinterPicker(self.order, recommendation), apply)

    @on(Button.Pressed, "#priority")
    def action_priority(self):
        if self.order["status"] not in FINAL:
            priority = 1 - self.order["priority"]
            self.confirm(f"Установить {PRIORITY[priority].lower()} приоритет?", priority=priority)

    @on(Button.Pressed, "#change")
    async def change(self):
        target = self.query_one(Select).value
        if target == "ASSIGN":
            await self.action_printer()
            return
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
