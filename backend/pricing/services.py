"""Публичный интерфейс расчёта стоимости и сроков (спец. 6.3).

Берёт параметры тарифов из catalog.services и при наличии модуля scheduling
учитывает время ожидания очереди W.
"""
import math
from decimal import Decimal, InvalidOperation

from django.db import transaction

from catalog import services as catalog_services
from orders.exceptions import DomainError
from orders.models import Status

from .formulas import compute_quote
from .models import Quote


RECALCULABLE = {Status.DRAFT, Status.NEW, Status.CHECKED, Status.CLARIFICATION, Status.MANUAL_REVIEW}
MAX_PAYABLE_TOTAL = 9_999_999_999  # Payment.amount stores ten digits before the decimal point.


def lock_for_pricing(order):
    status = type(order).objects.select_for_update().values_list('status', flat=True).get(pk=order.pk)
    if status not in RECALCULABLE:
        raise DomainError('В этом статусе смета зафиксирована.', 'quote_locked', 409)


class QuoteError(DomainError):
    def __init__(self, message, code='no_quote', status=400):
        super().__init__(message, code=code, status=status)


def get_tariff_params() -> dict:
    return catalog_services.get_tariff_params()


def get_active_tariff():
    return catalog_services.get_active_tariff_version()


def current_quote(order):
    if hasattr(order, '_prefetched_objects_cache') and 'quotes' in order._prefetched_objects_cache:
        for q in order._prefetched_objects_cache['quotes']:
            if q.is_current:
                return q
        return None
    return Quote.objects.filter(order=order, is_current=True).first()


def invalidate(order):
    """Сбросить текущую смету заказа (например, при изменении параметров до расчёта)."""
    Quote.objects.filter(order=order, is_current=True).update(is_current=False)


def _parse_decimal(val) -> Decimal:
    try:
        d = Decimal(str(val))
        if d.is_finite() and abs(d) <= Decimal('9999999999.99'):
            return d.quantize(Decimal('0.01'))
    except (InvalidOperation, TypeError, ValueError):
        pass
    raise DomainError('Некорректное числовое значение корректировки.', 'validation', 400)


def _check_payable_total(total):
    if total > MAX_PAYABLE_TOTAL:
        raise QuoteError('Стоимость заказа превышает допустимую сумму оплаты.', 'price_limit')


def _extract_geometry(mv):
    if mv is None:
        return None, [0, 0, 0]
    if isinstance(mv, dict):
        vol = mv.get('volume_cm3')
        bbox = mv.get('bbox') or [mv.get('bbox_x') or 0, mv.get('bbox_y') or 0, mv.get('bbox_z') or 0]
        return vol, bbox
    return getattr(mv, 'volume_cm3', None), [
        getattr(mv, 'bbox_x', 0) or 0,
        getattr(mv, 'bbox_y', 0) or 0,
        getattr(mv, 'bbox_z', 0) or 0,
    ]


def _queue_wait_hours(*, technology, material, color, bbox) -> float:
    try:
        from scheduling import services as scheduling_services
    except ImportError:
        return 0.0
    fn = getattr(scheduling_services, 'queue_wait_hours', None)
    if not callable(fn):
        return 0.0
    return float(fn(technology=technology, material=material, color=color, bbox=bbox))


@transaction.atomic
def calculate(
    order, mv=None, *, volume_cm3=None, bbox=None,
    needs_support=False, adjustment=None, queue_wait_h=None,
):
    """Считает и сохраняет Quote. Бросает QuoteError, если не хватает параметров."""
    lock_for_pricing(order)
    if not (order.technology and order.material and order.quality_profile and order.delivery_method):
        raise QuoteError('Заполнены не все параметры заказа.')

    mv_vol, mv_bbox = _extract_geometry(mv)
    vol = mv_vol if volume_cm3 is None else volume_cm3
    box = mv_bbox if bbox is None else bbox
    if not vol or float(vol) <= 0:
        raise QuoteError('Объём модели не определён.')

    tariff = get_active_tariff()
    params = get_tariff_params()
    prev = Quote.objects.select_for_update().filter(order=order, is_current=True).first()
    adj_dec = _parse_decimal(adjustment) if adjustment is not None else (
        prev.adjustment if prev else Decimal('0.00')
    )
    pps = list(order.post_processings.all())
    wait = (
        float(queue_wait_h) if queue_wait_h is not None
        else _queue_wait_hours(technology=order.technology, material=order.material, color=order.color, bbox=box)
    )

    tech, q, mat, dm = order.technology, order.quality_profile, order.material, order.delivery_method
    c_min = params.get('min_cost', params.get('min_order_cost', 300))
    printer_h = params.get('printer_hours_per_day', 20)
    post_h = params.get('postprocessing_hours_per_day', params.get('post_hours_per_day', 8))
    if float(q.flow_cm3_h) <= 0 or float(printer_h) <= 0 or float(post_h) <= 0:
        raise QuoteError('Некорректные параметры тарифа (нулевая скорость печати или норма часов).')

    r = compute_quote(
        volume_cm3=vol, quantity=order.quantity, needs_support=needs_support,
        density=mat.density, price_per_gram=mat.price_per_gram, fill_factor=tech.fill_factor,
        support_factor=tech.support_factor, flow_cm3_h=q.flow_cm3_h, hourly_rate=tech.hourly_rate,
        setup_cost=tech.setup_cost, price_factor=q.price_factor,
        post_prices=[p.price for p in pps], post_hours=[p.hours for p in pps],
        delivery_price=dm.price, delivery_days=dm.days, adjustment=adj_dec, queue_wait_h=wait,
        c_min=c_min, printer_hours_per_day=printer_h, post_hours_per_day=post_h,
    )
    if r.base_total + adj_dec < 0:
        raise DomainError('Итоговая стоимость заказа не может быть отрицательной.', 'validation', 400)
    _check_payable_total(r.total)

    Quote.objects.filter(order=order, is_current=True).update(is_current=False)
    return Quote.objects.create(
        order=order, tariff_version=tariff,
        model_version_num=getattr(mv, 'version', None),
        tariff_details={
            'setup': float(tech.setup_cost),
            'quality_factor': float(q.price_factor),
            'quality_cost': round(r.cost_base - (r.cost_material + r.cost_machine + float(tech.setup_cost)), 2),
            'minimum_surcharge': round(max(0, float(c_min) - r.cost_base - r.cost_post), 2),
        },
        cost_material=round(r.cost_material, 2), cost_machine=round(r.cost_machine, 2),
        cost_post=round(r.cost_post, 2), cost_delivery=round(r.cost_delivery, 2),
        adjustment=adj_dec, base_total=r.base_total, total=r.total,
        print_hours=round(r.print_hours, 6), mass_g=round(r.mass_g, 6),
        estimated_days=r.estimated_days, is_current=True,
    )


@transaction.atomic
def create_manual_quote(order, model_version, *, amount, print_hours, estimated_days):
    """Сохранить полную цену и оценку срока для конкретной версии модели."""
    lock_for_pricing(order)
    total = math.ceil(amount)
    _check_payable_total(total)
    invalidate(order)
    return Quote.objects.create(
        order=order, model_version_num=model_version.version,
        cost_material=0, cost_machine=0, base_total=amount,
        total=total, print_hours=print_hours,
        mass_g=0, estimated_days=estimated_days, is_manual=True,
    )


@transaction.atomic
def apply_adjustment(order, adjustment):
    """Корректировка цены администратором с проверкой неотрицательного итога и блокировкой."""
    adj_dec = _parse_decimal(adjustment)
    lock_for_pricing(order)
    q = Quote.objects.select_for_update().filter(order=order, is_current=True).first()
    if not q:
        raise QuoteError('Расчёт отсутствует.', 'no_quote', 409)
    base = q.base_total if q.base_total is not None else (Decimal(q.total) - q.adjustment)
    adjusted = base + adj_dec
    if adjusted < 0:
        raise DomainError('Итоговая стоимость заказа не может быть отрицательной.', 'validation', 400)
    total = math.ceil(adjusted)
    _check_payable_total(total)
    invalidate(order)
    return Quote.objects.create(
        order=order, tariff_version=q.tariff_version,
        model_version_num=q.model_version_num, tariff_details=q.tariff_details,
        cost_material=q.cost_material, cost_machine=q.cost_machine,
        cost_post=q.cost_post, cost_delivery=q.cost_delivery,
        adjustment=adj_dec, base_total=base, total=total,
        print_hours=q.print_hours, mass_g=q.mass_g,
        estimated_days=q.estimated_days, is_manual=q.is_manual, is_current=True,
    )
