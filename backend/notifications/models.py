from django.conf import settings
from django.db import models

from common.models import BaseModel


class Notification(BaseModel):
    """Уведомление пользователю: INAPP и EMAIL (спецификация 5.3.3)."""

    class Channel(models.TextChoices):
        EMAIL = 'EMAIL', 'Email'
        INAPP = 'INAPP', 'В приложении'

    class DeliveryStatus(models.TextChoices):
        PENDING = 'PENDING', 'Ожидает отправки'
        SENDING = 'SENDING', 'Отправляется'
        RETRY = 'RETRY', 'Ожидает повторной отправки'
        DELIVERED = 'DELIVERED', 'Доставлено'
        FAILED = 'FAILED', 'Не доставлено'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='notifications',
    )
    order = models.ForeignKey(
        'orders.Order', null=True, blank=True, on_delete=models.CASCADE, related_name='+',
    )
    channel = models.CharField(max_length=8, choices=Channel.choices)
    text = models.TextField()
    delivery_status = models.CharField(
        max_length=16,
        choices=DeliveryStatus.choices,
        default=DeliveryStatus.PENDING,
    )
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    is_read = models.BooleanField(default=False)

    class Meta:
        db_table = 'notification'
        indexes = [models.Index(fields=['user', 'is_read'])]
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.channel} -> {self.user_id} ({self.delivery_status})'
