"""Фильтры очереди и операции со сметой."""
import re
from datetime import date
from decimal import Decimal

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Select, Static

from .presentation import money

ORDERING = {
    "-priority": "Сначала срочные", "priority": "Сначала обычные",
    "-created_at": "Сначала новые", "created_at": "Сначала старые",
    "number": "Номер по возрастанию", "-number": "Номер по убыванию",
    "status": "По коду статуса", "-status": "По коду статуса (обр.)",
    "material": "Материал А-Я", "-material": "Материал Я-А",
    "workshop": "Цех А-Я", "-workshop": "Цех Я-А",
}


class Filters(ModalScreen):
    BINDINGS = [("escape", "dismiss", "Назад")]

    def __init__(self, choices, values):
        super().__init__()
        self.choices = choices
        self.values = values

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static("Очередь заказов", classes="section")
            with VerticalScroll(classes="fields"):
                options = {
                    "priority": [("Любой приоритет", ""), ("Обычный", "0"), ("Высокий", "1")],
                    "ordering": [(label, key) for key, label in ORDERING.items()],
                }
                for key, title in [("material", "Все материалы"), ("workshop", "Все цеха")]:
                    options[key] = [(title, "")] + [(Text(x["name"]), x["id"]) for x in self.choices[key]]
                for key, title in [("priority", "Приоритет"), ("material", "Материал"),
                                   ("workshop", "Цех"), ("ordering", "Сортировка")]:
                    with Horizontal(classes="field"):
                        yield Static(title)
                        values = options[key]
                        value = self.values.get(key, values[0][1])
                        if not any(v == value for _, v in values):
                            value = ""
                        yield Select(values, id=key, value=value, allow_blank=False)
                with Horizontal(classes="field"):
                    yield Static("Дата заказа")
                    yield Input(self.values.get("date_from", ""), placeholder="С ГГГГ-ММ-ДД", id="date_from")
                    yield Input(self.values.get("date_to", ""), placeholder="По ГГГГ-ММ-ДД", id="date_to")
            with Horizontal(classes="actions"):
                yield Button("Назад", id="back")
                yield Button("Сбросить", id="reset")
                yield Button("Применить", id="apply", variant="primary")

    @on(Button.Pressed)
    def submit(self, event):
        if event.button.id == "back":
            self.dismiss()
            return
        if event.button.id == "reset":
            self.dismiss({})
            return
        values = {widget.id: widget.value for widget in self.query(Select) if widget.value != ""}
        for widget in self.query(Input):
            if widget.value.strip():
                try:
                    values[widget.id] = date.fromisoformat(widget.value.strip()).isoformat()
                except ValueError:
                    widget.focus()
                    self.notify("Введите дату в формате ГГГГ-ММ-ДД.", severity="warning")
                    return
        if values.get("date_from", "") > values.get("date_to", "9999-12-31"):
            self.notify("Дата начала позже даты окончания.", severity="warning")
            return
        self.dismiss(values)


def can_price(order):
    if order.get("quote"):
        return order["status"] in ("MANUAL_REVIEW", "CHECKED", "CLARIFICATION")
    return order["status"] == "MANUAL_REVIEW" and bool(order.get("model"))


class Price(ModalScreen):
    BINDINGS = [("escape", "dismiss", "Назад")]

    def __init__(self, order):
        super().__init__()
        self.order = order

    def compose(self) -> ComposeResult:
        quote = self.order.get("quote")
        with Vertical(classes="dialog"):
            title = "Корректировка сметы" if quote else "Ручная смета"
            yield Static(f"{self.order['number']}    {title}", markup=False, classes="section")
            with VerticalScroll(classes="fields"):
                if quote:
                    yield Static(f"Итого {money(quote['total'])}. Новая поправка заменит прежнюю. Для скидки введите минус.")
                    fields = [("adjustment", "Поправка, руб.", str(quote["adjustment"]))]
                else:
                    fields = [("amount", "Сумма, руб.", ""), ("print_hours", "Печать, ч", ""),
                              ("estimated_days", "Срок, дней", "")]
                for key, title, initial in fields + [("reason", "Причина", "")]:
                    with Horizontal(classes="field"):
                        yield Static(title)
                        yield Input(initial, id=key, max_length=2000 if key == "reason" else 16)
            with Horizontal(classes="actions"):
                yield Button("Назад", id="back")
                yield Button("Сохранить", id="save", variant="primary")

    @on(Button.Pressed, "#back")
    def cancel(self):
        self.dismiss()

    @on(Button.Pressed, "#save")
    def save(self):
        values = {}
        for widget in self.query(Input):
            value = widget.value.strip()
            if widget.id == "reason":
                if not value:
                    self.notify("Укажите причину.", severity="warning")
                    widget.focus()
                    return
                values["reason"] = value
                continue
            try:
                if not re.fullmatch(r"[+-]?\d+([.,]\d{1,2})?", value):
                    raise ValueError
                number = Decimal(value.replace(",", "."))
                if abs(number) > 9999999999:
                    raise ValueError
                if widget.id == "estimated_days" and (number != int(number) or not 1 <= number <= 36500):
                    raise ValueError
                if widget.id == "print_hours" and not 0 < number < 1000000:
                    raise ValueError
                if widget.id == "amount" and number < 0:
                    raise ValueError
            except ValueError:
                self.notify("Проверьте число. Срок укажите в целых днях, время печати должно быть больше нуля.",
                            severity="warning")
                widget.focus()
                return
            values[widget.id] = int(number) if widget.id == "estimated_days" else format(number, "f")
        if "amount" in values:
            values["model_version"] = self.order["model"]["version"]
        self.dismiss(values)
