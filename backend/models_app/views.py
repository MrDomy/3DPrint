from django.http import FileResponse
from drf_spectacular.utils import extend_schema
from rest_framework import generics, permissions, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import APIException
from rest_framework.response import Response

from .models import ModelVersion, PrintModel
from .serializers import (
    ModelVersionSerializer,
    ModelVersionUploadSerializer,
    PrintModelSerializer,
)


def _is_staff_role(user) -> bool:
    return (
        getattr(user, "role", "").upper() in {"MANAGER", "ADMIN"}
        or user.is_staff
        or user.is_superuser
    )


class PrintModelListCreateView(generics.ListCreateAPIView):
    serializer_class = PrintModelSerializer
    permission_classes = (permissions.IsAuthenticated,)

    def get_queryset(self):
        return PrintModel.objects.filter(owner=self.request.user)


class ModelInActiveOrderError(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "Нельзя удалить 3D-модель, привязанную к оформленному заказу."
    default_code = "model_in_active_order"


class PrintModelDetailView(generics.RetrieveDestroyAPIView):
    serializer_class = PrintModelSerializer
    permission_classes = (permissions.IsAuthenticated,)

    def get_queryset(self):
        return PrintModel.objects.filter(owner=self.request.user)

    def perform_destroy(self, instance):
        if instance.versions.filter(order__isnull=False).exclude(order__status="DRAFT").exists():
            raise ModelInActiveOrderError()
        super().perform_destroy(instance)


class ModelInOrderVersionError(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "Нельзя изменять 3D-модель, привязанную к заказу."
    default_code = "model_in_order"


class PrintModelVersionListCreateView(generics.ListCreateAPIView):
    serializer_class = ModelVersionSerializer
    permission_classes = (permissions.IsAuthenticated,)

    def _get_model(self):
        qs = PrintModel.objects.filter(pk=self.kwargs["pk"])
        if not _is_staff_role(self.request.user):
            qs = qs.filter(owner_id=self.request.user.pk)
        return qs.first()

    def get_queryset(self):
        model = self._get_model()
        if model is None:
            return ModelVersion.objects.none()
        return model.versions.prefetch_related("validation_results").all()

    def create(self, request, *args, **kwargs):
        model = PrintModel.objects.filter(
            pk=self.kwargs["pk"],
            owner_id=request.user.pk,
        ).first()
        if model is None:
            return Response({"detail": "Модель не найдена."}, status=status.HTTP_404_NOT_FOUND)
        if model.versions.filter(order__isnull=False).exists():
            raise ModelInOrderVersionError()
        serializer = ModelVersionUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        version = serializer.create_for_model(model, request.user.pk)
        return Response(
            ModelVersionSerializer(version).data,
            status=status.HTTP_201_CREATED,
        )


@extend_schema(responses={(200, "application/octet-stream"): bytes})
@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def download_model(request, pk):
    qs = PrintModel.objects.filter(pk=pk)
    if not _is_staff_role(request.user):
        qs = qs.filter(owner_id=request.user.pk)
    model = qs.first()
    if model is None:
        return Response({"detail": "Модель не найдена."}, status=404)
    try:
        model_file = model.file.open("rb")
    except OSError:
        return Response({"detail": "Файл модели не найден в хранилище."}, status=404)
    response = FileResponse(model_file, as_attachment=True, filename=model.original_name)
    response["Content-Length"] = model.size
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    return response


@extend_schema(responses={(200, "application/octet-stream"): bytes})
@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def download_model_version(request, pk, version: int):
    qs = PrintModel.objects.filter(pk=pk)
    if not _is_staff_role(request.user):
        qs = qs.filter(owner_id=request.user.pk)
    model = qs.first()
    if model is None:
        return Response({"detail": "Модель не найдена."}, status=404)
    version_obj = model.versions.filter(version=version).first()
    if version_obj is None:
        return Response({"detail": "Версия модели не найдена."}, status=404)
    try:
        version_file = version_obj.file.open("rb")
    except OSError:
        return Response({"detail": "Файл версии модели не найден в хранилище."}, status=404)
    response = FileResponse(
        version_file,
        as_attachment=True,
        filename=version_obj.file_name,
    )
    response["Content-Length"] = version_obj.size_bytes
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    return response
