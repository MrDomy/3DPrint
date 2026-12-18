"""Небольшая учебная очередь в памяти. Не обращается к сети и рабочей БД."""
from copy import deepcopy
from datetime import datetime, timedelta
from decimal import Decimal
from math import ceil
from pathlib import Path

from .api import ApiError, read_attachment


STATUSES = {
    "NEW": "Новый", "MANUAL_REVIEW": "Ручная проверка", "CHECKED": "Проверен",
    "CLARIFICATION": "Требуется уточнение", "AWAITING_PAYMENT": "Ожидает оплаты",
    "PAID": "Оплачен", "DISTRIBUTED": "Распределён", "PRINTING": "В печати",
    "POST_PROCESSING": "Постобработка", "READY": "Готов к выдаче",
    "COMPLETED": "Выполнен", "CANCELLED": "Отменён", "REJECTED": "Отклонён",
}

NEXT = {
    "PAID": ["CANCELLED"], "DISTRIBUTED": ["PRINTING", "CANCELLED"],
    "PRINTING": ["READY"], "POST_PROCESSING": ["READY"], "READY": ["COMPLETED"],
    "MANUAL_REVIEW": ["CLARIFICATION", "REJECTED", "CANCELLED"],
    "CHECKED": ["AWAITING_PAYMENT", "CLARIFICATION", "REJECTED", "CANCELLED"],
    "CLARIFICATION": ["REJECTED", "CANCELLED"], "AWAITING_PAYMENT": ["CANCELLED"],
}
SHOP = "Основной цех"
PRINTERS = {"FDM-01": 0, "FDM-02": 2, "FDM-XL": 5, "FDM-04": 8, "FDM-03": 10}
SAMPLES = [
    ("1042", "Анна Миронова", "PRINTING", "PLA", 4, 1680, "holder.stl", "FDM-02"),
    ("1041", "Илья Котов", "MANUAL_REVIEW", "PETG", 2, None, "cover.3mf", None),
    ("1040", "Мария Белова", "DISTRIBUTED", "ABS", 1, 950, "case.stl", "FDM-01"),
    ("1039", "Павел Лебедев", "READY", "PLA", 6, 2250, "wheel.stl", "FDM-03"),
    ("1038", "Вера Фомина", "POST_PROCESSING", "PLA", 2, 1200, "stand.obj", "FDM-02"),
    ("1037", "Олег Волков", "PAID", "PETG", 8, 3920, "bracket.stl", None),
    ("1036", "Инна Крылова", "COMPLETED", "ABS", 1, 720, "panel.stl", "FDM-01"),
]


def demo_quote(total, hours, days):
    return {"total": ceil(total), "manual_amount": float(total), "adjustment": 0,
            "print_hours": float(hours), "estimated_days": days}


def window(hours, duration):
    start = datetime.now() + timedelta(hours=hours)
    return {"planned_start": start.isoformat(), "planned_end": (start + timedelta(hours=duration)).isoformat()}


class DemoOrders:
    role = "ADMIN"

    def __init__(self):
        self.rows = {}
        self.chat = {}
        self.uploads = {}
        for number, name, status, material, qty, total, filename, printer in SAMPLES:
            self.chat[number] = []
            created = datetime.now() - timedelta(days=1042 - int(number))
            self.rows[number] = {
                "created_at": created.isoformat(),
                "quality_profile": {"name": "Стандартное"}, "color": {"name": "Белый"},
                "post_processing": [{"name": "Шлифовка"}] if number == "1038" else [],
                "quote": demo_quote(total, qty, 2) if total else None,
                "validation": {"verdict": "OK", "issues": [], "needs_support": False},
                "id": number, "number": f"3DP-{number}", "status": status,
                "priority": int(number in ("1042", "1041")), "quantity": qty, "total": total,
                "client": {"full_name": name, "email": f"client{number}@example.com"},
                "material": {"name": material}, "technology": {"code": "FDM"},
                "model": {"file_name": filename, "version": 1, "format": filename.split(".")[-1],
                          "bbox": [50, 30, 20]}, "delivery_method": {"name": "Самовывоз"},
                "assignment": {"printer": printer, "printer_id": printer, "workshop": SHOP,
                               **window(0, qty)} if printer else None,
                "events": [], "comment": "Печатать комплектом." if qty > 1 else "",
            }

        self.rows["1041"]["validation"] = {
            "verdict": "WARNING", "needs_support": True,
            "issues": [{"code": "W-03", "message": "Для нависающих частей нужны поддержки."}],
        }

    def choices(self):
        materials = sorted({row["material"]["name"] for row in self.rows.values()})
        return {"material": [{"id": name, "name": name} for name in materials],
                "workshop": [{"id": SHOP, "name": SHOP}]}

    def orders(self, query, status, page, filters=None):
        filters = filters or {}
        rows = []
        for uid in self.rows:
            row = self.detail(uid)
            if status and row["status"] != status:
                continue
            if query.casefold() not in " ".join([row["number"], *row["client"].values()]).casefold():
                continue
            if filters.get("priority") and str(row["priority"]) != filters["priority"]:
                continue
            if filters.get("material") and row["material"]["name"] != filters["material"]:
                continue
            if filters.get("workshop") and row["workshop_name"] != filters["workshop"]:
                continue
            day = row["created_at"][:10]
            if not (filters.get("date_from") or "") <= day <= (filters.get("date_to") or "9999-12-31"):
                continue
            rows.append(row)
        sort = filters.get("ordering", "-priority")
        key = sort.lstrip("-")
        if key == "material":
            rows.sort(key=lambda row: row["material"]["name"], reverse=sort.startswith("-"))
        elif key == "workshop":
            rows.sort(key=lambda row: not row["workshop_name"])
        else:
            rows.sort(key=lambda row: row[key], reverse=sort.startswith("-"))
        return {"results": rows, "count": len(rows), "page": 1, "page_size": 20}

    def detail(self, order_id):
        row = deepcopy(self.rows[order_id])
        row["status_label"] = STATUSES[row["status"]]
        row["workshop_name"] = (row["assignment"] or {}).get("workshop")
        targets = NEXT.get(row["status"], [])
        if row["status"] == "MANUAL_REVIEW" and row["quote"]:
            targets = ["CHECKED", *targets]
        row["available_transitions"] = [
            {"to": code, "label": STATUSES[code], "reason_required": code in ("CLARIFICATION", "REJECTED", "CANCELLED")}
            for code in targets
        ]
        return row

    def _change(self, order_id, event_type, reason="", **changes):
        row = self.rows[order_id]
        row["events"].append({
            "type": event_type, "from_status": row["status"], "to_status": changes.get("status"),
            "actor": "Менеджер", "created_at": datetime.now().isoformat(), "reason": reason,
        })
        row.update(changes)
        return self.detail(order_id)

    def priority(self, order_id, value):
        return self._change(order_id, "PRIORITY_CHANGED", priority=value)

    def load(self):
        printers = []
        for name, hours in PRINTERS.items():
            planned = hours + sum(
                row["quote"]["print_hours"] for row in self.rows.values()
                if row["status"] in ("DISTRIBUTED", "PRINTING") and row["assignment"]["printer"] == name
            )
            printers.append({"workshop_id": SHOP, "printer_name": name, "planned_hours": planned,
                             "idle_hours": 140 - planned, "load_percent": round(planned / 1.4, 1)})
        average = sum(p["load_percent"] for p in printers) / len(printers)
        return {"horizon_days": 7, "capacity_hours": 140, "printers": printers,
                "workshops": [{"workshop_id": SHOP, "workshop_name": SHOP, "load_percent": round(average, 1)}]}

    def messages(self, order_id):
        return deepcopy(self.chat[order_id])

    def send(self, order_id, text, path=""):
        row = self.rows[order_id]
        version = None
        if path:
            if row["status"] not in ("MANUAL_REVIEW", "CLARIFICATION"):
                raise ApiError("В этом статусе нельзя прикрепить модель.")
            name, data = read_attachment(path)
            version = row["model"]["version"] + 1
            self.uploads[order_id, version] = data
            row.update(model={"file_name": name, "version": version, "format": Path(name).suffix[1:]},
                       quote=None, total=None, validation=None)
        message = {"author": {"full_name": "Менеджер"}, "created_at": datetime.now().isoformat(),
                   "text": text, "model_version": version}
        self.chat[order_id].append(message)
        self._change(order_id, "MESSAGE")
        return message

    def model(self, order_id, version):
        if (order_id, version) in self.uploads:
            return self.uploads[order_id, version]
        try:
            import trimesh
        except ImportError as exc:
            raise ApiError("Установите зависимости из backend/manager_console/requirements.txt.") from exc
        base = trimesh.creation.box([50, 30, 5])
        wall = trimesh.creation.box([8, 30, 15]).apply_translation([-21, 0, 10])
        mesh = trimesh.util.concatenate([base, wall])
        kind = self.rows[order_id]["model"]["format"]
        data = mesh.export(file_type=kind)
        return data.encode() if isinstance(data, str) else data

    def price(self, order_id, values):
        row = self.rows[order_id]
        if not values["reason"].strip():
            raise ApiError("Укажите причину.")
        if "amount" in values:
            if row["quote"] or row["status"] != "MANUAL_REVIEW" or row["model"]["version"] != values["model_version"]:
                raise ApiError("Обновите карточку заказа.")
            quote = demo_quote(Decimal(values["amount"]), values["print_hours"], values["estimated_days"])
            event = "MANUAL_QUOTE_SET"
        else:
            if not row["quote"] or row["status"] not in ("MANUAL_REVIEW", "CHECKED", "CLARIFICATION"):
                raise ApiError("Корректировка недоступна.")
            adjustment = Decimal(values["adjustment"])
            total = Decimal(str(row["quote"]["manual_amount"])) + adjustment
            if not 0 <= total <= 9999999999:
                raise ApiError("Проверьте итоговую сумму.")
            quote = dict(row["quote"], total=ceil(total), adjustment=float(adjustment))
            event = "PRICE_ADJUSTED"
        return self._change(order_id, event, values["reason"], quote=quote, total=quote["total"])

    def recommendation(self, order_id):
        if self.rows[order_id]["status"] not in ("PAID", "DISTRIBUTED"):
            raise ApiError("Назначить принтер можно до начала печати оплаченного заказа.")
        duration = self.rows[order_id]["quote"]["print_hours"]
        printers = [
            {"printer_id": name, "printer": name, "workshop": SHOP, "queue_hours": hours,
             "score": hours + duration, **window(hours, duration)}
            for name, hours in PRINTERS.items() if name != "FDM-03"
        ]
        return {"top": printers[:3], "others": printers[3:],
                "excluded": [{"printer": "FDM-03", "reasons": ["SIZE"]}]}

    def assign(self, order_id, printer_id, reason):
        choices = self.recommendation(order_id)
        if printer_id not in {p["printer_id"] for p in choices["top"] + choices["others"]}:
            raise ApiError("Этот принтер недоступен.")
        if printer_id in {p["printer_id"] for p in choices["others"]} and not reason.strip():
            raise ApiError("Укажите причину выбора принтера.")
        assignment = next(p for p in choices["top"] + choices["others"] if p["printer_id"] == printer_id)
        return self._change(order_id, "ASSIGNED", reason, status="DISTRIBUTED", assignment=assignment)

    def transition(self, order_id, target, reason):
        transitions = self.detail(order_id)["available_transitions"]
        option = next((item for item in transitions if item["to"] == target), None)
        if not option:
            raise ApiError("Переход недоступен в демонстрационном режиме.")
        if option["reason_required"] and not reason.strip():
            raise ApiError("Укажите причину.")
        if target == "CLARIFICATION":
            self.chat[order_id].append({"author": {"full_name": "Менеджер"}, "text": reason,
                                        "created_at": datetime.now().isoformat(), "model_version": None})
        if target == "CANCELLED":
            self.rows[order_id]["assignment"] = None
        return self._change(order_id, "STATUS_CHANGED", reason, status=target)
