"""Текст карточки, журнала, переписки и плана производства."""
from datetime import datetime

from rich.text import Text

from .demo import STATUSES

MUTED = "#786c66"
ACCENT_DARK = "#9f4d3e"
HEAD = f"bold {ACCENT_DARK}"


def money(total):
    if total is None:
        return "-"
    return f"{total:,.2f}".removesuffix(".00").replace(",", " ").replace(".", ",") + " руб."


def field(order, key, subkey="name"):
    return (order.get(key) or {}).get(subkey) or "-"


def stamp(value):
    return datetime.fromisoformat(value).astimezone().strftime("%d.%m.%Y %H:%M") if value else "-"


def schedule(printer):
    return f"{stamp(printer.get('planned_start'))} - {stamp(printer.get('planned_end'))}"


def order_description(order):
    body = Text()

    def line(label, value):
        body.append(f"{label:<17}", style=MUTED).append(str(value) + "\n")

    client = order.get("client_details") or order["client"]
    model = order.get("model") or {}
    check = order.get("validation")
    quote = order.get("quote")
    line("Клиент", "   ".join(filter(None, (client["full_name"], client["email"], client.get("phone")))))
    if model:
        line("Модель", f"{model['file_name']}   /   версия {model['version']}   /   F9 для 3D")
    if check:
        verdict = {"ERROR": "Ошибка", "WARNING": "Предупреждение", "OK": "Проверка пройдена"}
        body.append(f"{'Автопроверка':<17}", style=MUTED)
        body.append(verdict.get(check["verdict"], check["verdict"]) + "\n", style=HEAD)
        for issue in check["issues"]:
            body.append(f"  {issue['code']}  ", style=HEAD).append(issue["message"] + "\n")
        if check.get("needs_support"):
            line("Поддержки", "Требуются")
    elif model:
        line("Автопроверка", "Результата пока нет. Обновите карточку клавишей F5.")
    if not quote and order["status"] == "MANUAL_REVIEW":
        body.append("Для одобрения нужна смета. Её может задать администратор (F8).\n", style=HEAD)
    line("Печать", f"{field(order, 'technology', 'code')}   /   {field(order, 'material')}   /   {order['quantity']} шт.")
    line("Качество и цвет", f"{field(order, 'quality_profile')}   /   {field(order, 'color')}")
    line("Постобработка", ", ".join(p["name"] for p in order.get("post_processing", [])) or "Нет")
    assignment = order.get("assignment")
    if assignment:
        line("Принтер", f"{assignment['printer']}   /   {assignment.get('workshop', '-')}")
        line("План печати", schedule(assignment))
    elif order["status"] == "PAID":
        line("Принтер", "Нажмите F6 для распределения заказа")
    destination = order.get("delivery_address") or (order.get("pickup_point") or {}).get("name", "")
    line("Получение", f"{field(order, 'delivery_method')}   {destination}")
    if order.get("desired_date"):
        line("Желаемая дата", order["desired_date"])
    if order.get("planned_date"):
        line("Плановая дата", order["planned_date"])
    line("Комментарий", order.get("comment") or "-")
    line("Итого", money(order["total"]))

    dimensions = model.get("bbox")
    if dimensions and all(v is not None for v in dimensions):
        line("Размеры", " x ".join(f"{n:g}" for n in dimensions) + " мм")
    if model.get("volume_cm3") is not None:
        line("Объём", f"{model['volume_cm3']:g} см3")
    if quote:
        body.append("\nСмета и срок\n", style=HEAD)
        tariff = quote.get("tariff_details") or {}
        for key, label in [
            ("manual_amount", "Ручная смета"), ("cost_material", "Материал"), ("cost_machine", "Печать"),
            ("setup", "Подготовка"), ("quality_cost", "Качество"), ("legacy_tariff_cost", "Тариф"),
            ("cost_post", "Постобработка"), ("minimum_surcharge", "До минимума"),
            ("cost_delivery", "Доставка"), ("adjustment", "Корректировка"), ("rounding", "Округление")
        ]:
            value = quote.get(key, tariff.get(key))
            if value or (key == "manual_amount" and value is not None):
                line(label, money(value))
        line("Время печати", f"{quote['print_hours']:.2f} ч")
        if quote.get("mass_g"):
            line("Масса", f"{quote['mass_g']:.2f} г")
        line("Срок", f"{quote['estimated_days']} дн.")
    body.append("\nИстория заказа\n", style=HEAD)
    if not order["events"]:
        body.append("Изменений пока нет.", style=MUTED)
    labels = {
        "PRIORITY_CHANGED": "Изменение приоритета", "CREATED": "Создание",
        "MESSAGE": "Сообщение (F7)", "ASSIGNED": "Назначение принтера",
        "MANUAL_QUOTE_SET": "Расчёт вручную", "REPEATED": "Повтор заказа",
        "PRICE_ADJUSTED": "Корректировка стоимости",
    }
    for event in reversed(order["events"]):
        action = STATUSES.get(event.get("to_status")) or labels.get(event["type"], event["type"])
        body.append(stamp(event["created_at"]) + "  ", style=MUTED)
        body.append(f"{action}  /  {event['actor']}\n")
        if event.get("reason"):
            body.append(f"  {event['reason']}\n")
    return body


def messages_text(messages):
    result = Text()
    for message in messages:
        result.append(stamp(message["created_at"]) + "   ", style=MUTED)
        result.append(message["author"]["full_name"], style=HEAD)
        if message["model_version"]:
            result.append(f"    Модель v{message['model_version']}", style=MUTED)
        result.append("\n" + message["text"] + "\n\n")
    return result if messages else Text("В этом заказе ещё нет сообщений.", style=MUTED)


def load_text(data):
    result = Text()
    result.append(f"План на {data['horizon_days']} сут.   /   {data['capacity_hours']:g} ч на принтер\n", style=HEAD)
    if not data["workshops"]:
        result.append("Нет активных принтеров.")
    for shop in data["workshops"]:
        printers = [p for p in data["printers"] if p["workshop_id"] == shop["workshop_id"]]
        idle = sum(p["idle_hours"] for p in printers)
        result.append(f"\n{shop['workshop_name']}   /   {shop['load_percent']:g}%   /   простой {idle:g} ч\n", style=HEAD)
        result.append(f"{'Принтер':<23}{'Загрузка':>12}{'План, ч':>13}{'Простой, ч':>15}\n", style=MUTED)
        for p in printers:
            result.append(f"{p['printer_name']:<23}{p['load_percent']:>11g}%"
                          f"{p['planned_hours']:>13g}{p['idle_hours']:>15g}\n")
    return result
