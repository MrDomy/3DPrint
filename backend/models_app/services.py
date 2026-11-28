import logging
from pathlib import Path
from uuid import UUID

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError
from django.conf import settings
from django.core.files.base import ContentFile
from django.db import DatabaseError, transaction
from django.db.models import Max

from validation.api import ValidationContext, ValidationFinding, validate_file
from validation.services import analyze_mesh_bytes

from .contracts import ModelValidationOutcome
from .models import ModelVersion, PrintModel, ValidationResultRecord


logger = logging.getLogger(__name__)


def _ensure_current_version(model: PrintModel) -> ModelVersion:
    current = model.versions.filter(is_current=True).first()
    if current is not None:
        return current
    return ModelVersion.objects.create(
        print_model=model,
        version=1,
        file=model.file.name,
        file_name=model.original_name,
        format=model.format,
        size_bytes=model.size,
        storage_key=model.file.name,
        is_current=True,
    )


def validate_stored_model(
    model_id: UUID,
    owner_id: UUID,
    technology: str | None = None,
    assembly_selected: bool = False,
) -> ModelValidationOutcome | None:
    model = PrintModel.objects.filter(pk=model_id, owner_id=owner_id).first()
    if model is None:
        logger.warning(
            "Skipping validation for missing model %s owned by %s",
            model_id,
            owner_id,
        )
        return None

    current_version = _ensure_current_version(model)
    model.status = PrintModel.Status.VALIDATING
    model.save(update_fields=("status", "updated_at"))
    try:
        with model.file.open("rb") as model_file:
            context = (
                ValidationContext(
                    technology=technology,
                    assembly_selected=assembly_selected,
                )
                if technology is not None or assembly_selected
                else None
            )
            result = validate_file(
                model_file,
                model.original_name,
                context=context,
            )
    except FileNotFoundError:
        return _save_storage_error(
            model,
            current_version,
            "Исходный файл не найден в хранилище.",
        )
    except ClientError as error:
        error_code = error.response.get("Error", {}).get("Code")
        if error_code not in {"NoSuchKey", "NotFound", "404"}:
            logger.exception("Could not read stored model %s", model_id)
            return _save_storage_error(
                model,
                current_version,
                "Хранилище временно недоступно; проверку можно повторить.",
                retryable=True,
            )
        return _save_storage_error(
            model,
            current_version,
            "Исходный файл не найден в хранилище.",
        )
    except (BotoCoreError, OSError):
        logger.exception("Could not read stored model %s", model_id)
        return _save_storage_error(
            model,
            current_version,
            "Хранилище временно недоступно; проверку можно повторить.",
            retryable=True,
        )

    findings = [
        {
            "code": finding.code,
            "severity": finding.severity,
            "message": finding.message,
        }
        for finding in result.findings
    ]
    dimensions = (
        list(result.dimensions_mm)
        if result.dimensions_mm is not None
        else None
    )
    model.status = (
        PrintModel.Status.VALIDATED
        if result.valid
        else PrintModel.Status.REJECTED
    )
    model.validation_errors = [finding["message"] for finding in findings]
    model.validation_result = {
        "state": "completed",
        "valid": result.valid,
        "verdict": result.verdict,
        "findings": findings,
        "dimensions_mm": dimensions,
        "volume_cm3": result.volume_cm3,
        "needs_support": result.needs_support,
        "support_factor": result.support_factor,
    }
    if dimensions is None:
        model.width_mm = None
        model.height_mm = None
        model.depth_mm = None
    else:
        model.width_mm, model.height_mm, model.depth_mm = dimensions
    model.volume_cm3 = result.volume_cm3
    model.save(
        update_fields=(
            "status",
            "validation_errors",
            "validation_result",
            "width_mm",
            "height_mm",
            "depth_mm",
            "volume_cm3",
            "updated_at",
        )
    )

    current_version.bbox_x = model.width_mm
    current_version.bbox_y = model.height_mm
    current_version.bbox_z = model.depth_mm
    current_version.volume_cm3 = result.volume_cm3
    current_version.save(
        update_fields=("bbox_x", "bbox_y", "bbox_z", "volume_cm3", "updated_at")
    )
    ValidationResultRecord.objects.create(
        model_version=current_version,
        verdict=result.verdict,
        issues=findings,
        needs_support=result.needs_support,
    )

    return ModelValidationOutcome(
        valid=result.valid,
        status=model.status,
        dimensions_mm=result.dimensions_mm,
        errors=tuple(model.validation_errors),
        volume_cm3=result.volume_cm3,
        verdict=result.verdict,
    )


def _save_storage_error(
    model: PrintModel,
    current_version: ModelVersion,
    message: str,
    *,
    retryable: bool = False,
) -> ModelValidationOutcome:
    finding = ValidationFinding(
        code=None if retryable else "E-02",
        severity="error",
        message=message,
    )
    issues = [
        {
            "code": finding.code,
            "severity": finding.severity,
            "message": finding.message,
        }
    ]
    model.status = (
        PrintModel.Status.UPLOADED if retryable else PrintModel.Status.REJECTED
    )
    model.validation_errors = [message]
    model.validation_result = {
        "state": "storage_error",
        "valid": None if retryable else False,
        "verdict": None if retryable else "ERROR",
        "findings": issues,
        "dimensions_mm": None,
        "volume_cm3": None,
        "needs_support": False,
        "support_factor": 0.0,
    }
    model.width_mm = None
    model.height_mm = None
    model.depth_mm = None
    model.volume_cm3 = None
    model.save(
        update_fields=(
            "status",
            "validation_errors",
            "validation_result",
            "width_mm",
            "height_mm",
            "depth_mm",
            "volume_cm3",
            "updated_at",
        )
    )
    if not retryable:
        ValidationResultRecord.objects.create(
            model_version=current_version,
            verdict=ValidationResultRecord.Verdict.ERROR,
            issues=issues,
            needs_support=False,
        )
    return ModelValidationOutcome(
        valid=None if retryable else False,
        status=model.status,
        dimensions_mm=None,
        errors=(message,),
        verdict=None if retryable else "ERROR",
    )


def _hydrate_version_metrics(mv: ModelVersion | None) -> ModelVersion | None:
    if mv is None:
        return None
    vr = getattr(mv.print_model, "validation_result", None) or {}
    version_metrics = (vr.get("version_metrics") or {}).get(str(mv.version))
    if isinstance(version_metrics, dict):
        mv.body_count = version_metrics.get("body_count", 1)
        mv.analysis = version_metrics.get("analysis", {})
    else:
        mv.body_count = getattr(mv, "body_count", 1)
        mv.analysis = getattr(mv, "analysis", {})
    return mv


@transaction.atomic
def add_version(order, file_name: str, data: bytes) -> ModelVersion:
    """Создать новую версию 3D-модели для заказа через models_app + validation."""
    metrics = analyze_mesh_bytes(file_name, data)
    ext = Path(file_name or "model.stl").suffix.lower().lstrip(".")
    fmt = ext if ext in {"stl", "obj", "3mf"} else "stl"
    safe_name = Path(file_name or f"model.{fmt}").name[:255]
    bbox = metrics["bbox"]

    existing = (
        ModelVersion.objects.select_for_update()
        .filter(order=order)
        .select_related("print_model")
        .order_by("-version")
        .first()
    )
    if existing is not None:
        pm = PrintModel.objects.select_for_update().get(pk=existing.print_model_id)
        last_ver = (
            ModelVersion.objects.filter(print_model=pm)
            .aggregate(max_ver=Max("version"))
            .get("max_ver")
            or 0
        )
        next_ver = last_ver + 1
        ModelVersion.objects.filter(print_model=pm, is_current=True).update(is_current=False)
        ModelVersion.objects.filter(order=order, is_current=True).update(is_current=False)
    else:
        next_ver = 1
        pm = PrintModel(
            owner=order.client,
            draft_id=str(order.pk),
            original_name=safe_name,
            format=fmt,
            size=len(data),
        )

    mv = ModelVersion(
        print_model=pm,
        order=order,
        version=next_ver,
        file_name=safe_name,
        format=fmt,
        size_bytes=len(data),
        bbox_x=bbox[0],
        bbox_y=bbox[1],
        bbox_z=bbox[2],
        volume_cm3=metrics["volume_cm3"],
        is_current=True,
    )
    mv.file.save(safe_name, ContentFile(data), save=False)
    mv.storage_key = mv.file.name

    pm.file = mv.file.name
    pm.original_name = safe_name
    pm.format = fmt
    pm.size = len(data)
    pm.width_mm = bbox[0]
    pm.height_mm = bbox[1]
    pm.depth_mm = bbox[2]
    pm.volume_cm3 = metrics["volume_cm3"]
    vr_meta = dict(pm.validation_result or {})
    ver_map = dict(vr_meta.get("version_metrics") or {})
    ver_map[str(next_ver)] = {
        "body_count": metrics["body_count"],
        "analysis": metrics["analysis"],
    }
    vr_meta["version_metrics"] = ver_map
    pm.validation_result = vr_meta
    try:
        pm.save()
        mv.save()
    except DatabaseError:
        mv.file.delete(save=False)
        raise
    mv.body_count = metrics["body_count"]
    mv.analysis = metrics["analysis"]
    return mv


def current_version(order) -> ModelVersion | None:
    mv = (
        ModelVersion.objects.select_related("print_model")
        .filter(order=order, is_current=True)
        .first()
    )
    if mv is None:
        mv = (
            ModelVersion.objects.select_related("print_model")
            .filter(order=order)
            .order_by("-version", "-created_at")
            .first()
        )
    return _hydrate_version_metrics(mv)


def get_version(order, version_num: int) -> ModelVersion | None:
    mv = (
        ModelVersion.objects.select_related("print_model")
        .filter(order=order, version=int(version_num))
        .first()
    )
    return _hydrate_version_metrics(mv)


@transaction.atomic
def clone_current(src_order, dst_order) -> ModelVersion | None:
    mv = current_version(src_order)
    if mv is None:
        return None
    data = read_bytes(mv)
    return add_version(dst_order, mv.file_name, data)


def file_info(mv: ModelVersion) -> dict:
    presigned_url = None
    public_endpoint = getattr(settings, "MINIO_PUBLIC_ENDPOINT", "")
    if (
        getattr(settings, "USE_S3_STORAGE", False)
        and public_endpoint
        and getattr(mv, "storage_key", "")
    ):
        try:
            options = settings.STORAGES.get("default", {}).get("OPTIONS", {})
            s3_client = boto3.client(
                "s3",
                endpoint_url=public_endpoint,
                aws_access_key_id=options.get("access_key"),
                aws_secret_access_key=options.get("secret_key"),
                region_name=options.get("region_name", "us-east-1"),
                config=BotoConfig(
                    signature_version="s3v4",
                    s3={"addressing_style": "path"},
                ),
            )
            presigned_url = s3_client.generate_presigned_url(
                "get_object",
                Params={
                    "Bucket": options.get("bucket_name", "3dprint-models"),
                    "Key": mv.storage_key,
                },
                ExpiresIn=int(options.get("querystring_expire", 300)),
            )
        except Exception:
            presigned_url = None
    return {
        "url": presigned_url,
        "download_url": (
            f"/api/orders/{mv.order_id}/model/{mv.version}/download"
            if mv.order_id
            else f"/api/models/{mv.print_model_id}/versions/{mv.version}/file/"
        ),
        "file_name": mv.file_name,
        "format": (mv.format or "").upper(),
        "size_bytes": mv.size_bytes,
    }


def read_bytes(mv: ModelVersion) -> bytes:
    with mv.file.open("rb") as fh:
        return fh.read()
