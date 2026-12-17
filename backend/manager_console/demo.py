"""Небольшая учебная очередь в памяти. Не обращается к сети и рабочей БД."""
from copy import deepcopy
from datetime import datetime

from .api import ApiError


STATUSES = {
    "NEW": "Новый", "MANUAL_REVIEW": "Ручная проверка", "CHECKED": "Проверен",
    "CLARIFICATION": "Требуется уточнение", "AWAITING_PAYMENT": "Ожидает оплаты",
    "PAID": "Оплачен", "DISTRIBUTED": "Распределён", "PRINTING": "В печати",
    "POST_PROCESSING": "Постобработка", "READY": "Готов к выдаче",
    "COMPLETED": "Выполнен", "CANCELLED": "Отменён", "REJECTED": "Отклонён",
}

# Демо показывает производство без дополнительных операций и один запрос уточнения.
NEXT = {
    "DISTRIBUTED": ["PRINTING"], "PRINTING": ["READY"], "POST_PROCESSING": ["READY"],
    "READY": ["COMPLETED"], "MANUAL_REVIEW": ["CLARIFICATION", "REJECTED"],
}
SAMPLES = [
    ("1042", "Анна Миронова", "PRINTING", "PLA", 4, 1680, "holder.stl", "FDM-02"),
    ("1041", "Илья Котов", "MANUAL_REVIEW", "PETG", 2, None, "cover.3mf", None),
    ("1040", "Мария Белова", "DISTRIBUTED", "ABS", 1, 950, "case.stl", "FDM-01"),
    ("1039", "Павел Лебедев", "READY", "PLA", 6, 2250, "wheel.stl", "FDM-03"),
    ("1038", "Вера Фомина", "POST_PROCESSING", "PLA", 2, 1200, "stand.obj", "FDM-02"),
    ("1037", "Олег Волков", "PRINTING", "PETG", 8, 3920, "bracket.stl", "FDM-04"),
    ("1036", "Инна Крылова", "COMPLETED", "ABS", 1, 720, "panel.stl", "FDM-01"),
]


class DemoOrders:
    def __init__(self):
        self.rows = {}
        for number, name, status, material, qty, total, filename, printer in SAMPLES:
            self.rows[number] = {
                "id": number, "number": f"3DP-{number}", "status": status,
                "priority": int(number in ("1042", "1041")), "quantity": qty, "total": total,
                "client": {"full_name": name, "email": f"client{number}@example.com"},
                "material": {"name": material}, "technology": {"code": "FDM"},
                "model": {"file_name": filename}, "delivery_method": {"name": "Самовывоз"},
                "assignment": {"printer": printer} if printer else None,
                "events": [], "comment": "Печатать комплектом." if qty > 1 else "",
            }

    def orders(self, query, status, page):
        rows = [self.detail(row["id"]) for row in self.rows.values()
                if (not status or row["status"] == status)
                and query.casefold() in " ".join([row["number"], *row["client"].values()]).casefold()]
        rows.sort(key=lambda row: -row["priority"])
        return {"results": rows, "count": len(rows), "page": 1, "page_size": 20}

    def detail(self, order_id):
        row = deepcopy(self.rows[order_id])
        row["status_label"] = STATUSES[row["status"]]
        row["available_transitions"] = [
            {"to": code, "label": STATUSES[code], "reason_required": code in ("CLARIFICATION", "REJECTED")}
            for code in NEXT.get(row["status"], [])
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

    def transition(self, order_id, target, reason):
        if target not in NEXT.get(self.rows[order_id]["status"], []):
            raise ApiError("Переход недоступен в демонстрационном режиме.")
        return self._change(order_id, "STATUS_CHANGED", reason, status=target)
