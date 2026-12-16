import os
import struct
import zipfile
import zlib
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import BinaryIO

import numpy as np
import trimesh
from django.conf import settings
from lxml.etree import XMLSyntaxError

from .contracts import (
    ValidationContext,
    ValidationFinding,
    ValidationResult,
)
from .warnings import OVERHANG_WARNING, multibody_warning, thin_wall_warning


MAX_FILE_SIZE = 50 * 1024 * 1024
MAX_3MF_UNCOMPRESSED_SIZE = 500 * 1024 * 1024
MAX_3MF_ENTRIES = 2000
MAX_3MF_RATIO = 100
MAX_THICKNESS_SAMPLES = 2048
THICKNESS_RAY_BATCH_SIZE = 16
GEOMETRY_CHECKS_VERSION = 2
OVERHANG_THRESHOLD_DEGREES = 45.0
SUPPORTED_FORMATS = {
    ".stl": "stl",
    ".obj": "obj",
    ".3mf": "3mf",
}
MIN_WALL_THICKNESS_MM = {
    "FDM": 0.8,
    "SLA": 0.4,
    "DMLS": 0.6,
}
DEFAULT_PRINTER_BOUNDS_MM: dict[str, tuple[tuple[float, float, float], ...]] = {
    "FDM": ((220.0, 220.0, 250.0), (600.0, 600.0, 800.0)),
    "SLA": ((145.0, 145.0, 185.0), (200.0, 125.0, 210.0)),
    "DMLS": ((250.0, 250.0, 300.0),),
}
TECH_MATERIALS: dict[str, set[str]] = {
    "FDM": {"pla", "abs", "нейлон (pa12)", "нейлон", "nylon"},
    "SLA": {"стандартная смола", "высокопрочная смола", "resin"},
    "DMLS": {"нержавеющая сталь 316l", "сталь 316l"},
}
TECH_QUALITY_PROFILES: dict[str, set[str]] = {
    "FDM": {"черновое", "стандартное", "высокое"},
    "SLA": {"стандартное", "высокое"},
    "DMLS": {"стандартное"},
}
MATERIAL_COLORS: dict[str, set[str]] = {
    "pla": {"белый", "чёрный", "черный", "серый", "красный", "синий"},
    "abs": {"белый", "чёрный", "черный", "серый"},
    "нейлон (pa12)": {"белый", "чёрный", "черный"},
    "нейлон": {"белый", "чёрный", "черный"},
    "стандартная смола": {"серый", "прозрачный"},
    "высокопрочная смола": {"серый", "чёрный", "черный"},
    "нержавеющая сталь 316l": {"металлик"},
}
OBJ_RECORDS = {"v", "vt", "vn", "f", "o", "g", "mtllib", "usemtl", "s"}


def _finding(code: str, severity: str, message: str) -> ValidationFinding:
    return ValidationFinding(code=code, severity=severity, message=message)


def _result(
    findings: list[ValidationFinding],
    dimensions_mm: tuple[float, float, float] | None = None,
    *,
    needs_support: bool = False,
    volume_cm3: float | None = None,
) -> ValidationResult:
    return ValidationResult(
        valid=not any(finding.severity == "error" for finding in findings),
        findings=tuple(findings),
        dimensions_mm=dimensions_mm,
        needs_support=needs_support,
        support_factor=1.0 if needs_support else 0.0,
        volume_cm3=volume_cm3,
    )


def _detect_file_type(content: bytes) -> str | None:
    if zipfile.is_zipfile(BytesIO(content)):
        try:
            with zipfile.ZipFile(BytesIO(content)) as archive:
                if "3D/3dmodel.model" in archive.namelist():
                    return "3mf"
                return "zip"
        except (OSError, zipfile.BadZipFile):
            return "zip"

    stripped = content.lstrip()
    lowered = stripped.lower()
    if lowered.startswith(b"solid") and (
        b"facet" in lowered or b"vertex" in lowered
    ):
        return "stl"

    if len(content) >= 84:
        facet_count = struct.unpack_from("<I", content, 80)[0]
        expected_size = 84 + facet_count * 50
        if expected_size <= len(content) and (
            facet_count > 0 or len(content) == 84
        ):
            return "stl"

    if stripped.startswith(b"ply"):
        return "ply"

    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None

    for line in text.splitlines():
        fields = line.strip().split()
        if fields and fields[0] in OBJ_RECORDS:
            return "obj"
        if fields and not fields[0].startswith("#"):
            break
    return None


def _validate_3mf_archive(content: bytes) -> ValidationFinding | None:
    try:
        with zipfile.ZipFile(BytesIO(content)) as archive:
            members = archive.infolist()
            if not members or len(members) > MAX_3MF_ENTRIES:
                return _finding(
                    "E-02",
                    "error",
                    "Недопустимое количество файлов в архиве 3MF.",
                )
            expanded_size = 0
            compressed_size = 0
            for member in members:
                if getattr(member, "flag_bits", 0) & 0x1:
                    return _finding(
                        "E-02",
                        "error",
                        "Зашифрованные архивы 3MF не поддерживаются.",
                    )
                fsize = getattr(member, "file_size", 0) or 0
                csize = getattr(member, "compress_size", 0) or 0
                expanded_size += fsize
                compressed_size += csize
                if csize and fsize / csize > MAX_3MF_RATIO and fsize > 1024 * 1024:
                    return _finding(
                        "E-02",
                        "error",
                        "Подозрительная степень сжатия в архиве 3MF.",
                    )
            max_unpacked = int(
                getattr(settings, "MAX_3MF_UNPACKED_BYTES", MAX_3MF_UNCOMPRESSED_SIZE)
            )
            if expanded_size > max_unpacked:
                max_mib = max(1, round(max_unpacked / (1024 * 1024)))
                return _finding(
                    "E-02",
                    "error",
                    f"Объём распакованных данных 3MF превышает {max_mib} МиБ.",
                )
            if (
                expanded_size > 1024 * 1024
                and compressed_size == 0
            ) or (
                expanded_size > 1024 * 1024
                and expanded_size / compressed_size > MAX_3MF_RATIO
            ):
                return _finding(
                    "E-02",
                    "error",
                    "Подозрительная степень сжатия в архиве 3MF.",
                )
            if "3D/3dmodel.model" not in archive.namelist():
                return _finding(
                    "E-02",
                    "error",
                    "В архиве 3MF отсутствует 3D/3dmodel.model.",
                )
            corrupt_member = archive.testzip()
            if corrupt_member is not None:
                return _finding(
                    "E-02",
                    "error",
                    f"Архив 3MF повреждён: {corrupt_member}.",
                )
    except (
        OSError,
        RuntimeError,
        ValueError,
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        zlib.error,
    ):
        return _finding("E-02", "error", "Файл 3MF повреждён или не читается.")
    return None


def _load_mesh(
    content: bytes,
    file_type: str,
) -> trimesh.Trimesh | trimesh.points.PointCloud | None:
    loaded = trimesh.load(
        file_obj=BytesIO(content),
        file_type=file_type,
        force="scene",
        process=True,
    )
    if isinstance(loaded, trimesh.Scene):
        geometry = loaded.to_geometry()
        if isinstance(geometry, (trimesh.Trimesh, trimesh.points.PointCloud)):
            return geometry
        return None
    if isinstance(loaded, trimesh.Trimesh):
        return loaded
    if isinstance(loaded, trimesh.points.PointCloud):
        return loaded
    return None


def _scale_3mf_to_mm(mesh: trimesh.Trimesh) -> float | None:
    source_unit = mesh.metadata.get("units") or "millimeter"
    try:
        scale = trimesh.units.unit_conversion(str(source_unit), "millimeter")
    except (KeyError, TypeError, ValueError):
        return None
    if not np.isfinite(scale) or scale <= 0:
        return None
    mesh.apply_scale(scale)
    return float(scale)


def _count_bodies(mesh: trimesh.Trimesh) -> int:
    """Count face components like mesh.split(only_watertight=False) without copying meshes."""
    # One root per face, including isolated triangles. A full NetworkX graph
    # and the separate component meshes can take gigabytes on large files.
    parent = np.arange(len(mesh.faces))
    left, right = mesh.face_adjacency.T
    while len(left):
        # Join higher roots to lower ones, then compress all paths to their roots.
        np.minimum.at(parent, np.maximum(left, right), np.minimum(left, right))
        while not np.array_equal(parent, roots := parent[parent]):
            parent = roots
        left, right = parent[left], parent[right]
        separate = left != right
        left, right = left[separate], right[separate]
    return int(np.count_nonzero(parent == np.arange(len(parent))))


def _minimum_sampled_thickness(mesh: trimesh.Trimesh) -> float | None:
    if not mesh.is_watertight or len(mesh.faces) == 0:
        return None

    sample_count = min(len(mesh.faces), MAX_THICKNESS_SAMPLES)
    indices = np.linspace(
        0,
        len(mesh.faces) - 1,
        num=sample_count,
        dtype=np.int64,
    )
    # Trimesh materializes candidate triangles for all rays in a call.
    # Reduce each batch separately to release those arrays before the next one.
    minimum = None
    for start in range(0, sample_count, THICKNESS_RAY_BATCH_SIZE):
        batch = indices[start:start + THICKNESS_RAY_BATCH_SIZE]
        value = _minimum_batch_thickness(mesh, batch)
        if value is not None and (minimum is None or value < minimum):
            minimum = value
    return minimum


def _minimum_batch_thickness(mesh: trimesh.Trimesh, indices: np.ndarray) -> float | None:
    points = mesh.triangles_center[indices]
    normals = mesh.face_normals[indices]
    faces, rays, hits = mesh.ray.intersects_id(
        points, -normals, return_locations=True, multiple_hits=True,
    )
    distances = np.linalg.norm(hits - points[rays], axis=1)
    valid = (faces != indices[rays]) & np.isfinite(distances) & (distances > trimesh.constants.tol.planar)
    faces, rays, distances = faces[valid], rays[valid], distances[valid]
    if not len(rays):
        return None
    # Measure the first exit only. A cut through an adjacent bevel is not wall thickness.
    ordered = np.lexsort((distances, rays))
    ordered_rays = rays[ordered]
    first = ordered[np.r_[True, ordered_rays[1:] != ordered_rays[:-1]]]
    opposite = np.einsum("ij,ij->i", normals[rays[first]], mesh.face_normals[faces[first]])
    thickness = distances[first][opposite <= -0.5]
    return float(thickness.min()) if len(thickness) else None


def _has_supported_overhang(mesh: trimesh.Trimesh) -> bool:
    if len(mesh.faces) == 0:
        return False

    normals_z = mesh.face_normals[:, 2]
    face_centers_z = mesh.triangles_center[:, 2]
    minimum_z = float(mesh.bounds[0, 2])
    extents = np.asarray(mesh.extents, dtype=np.float64)
    contact_tolerance = max(1e-6, float(np.max(extents)) * 1e-6)
    above_build_plate = face_centers_z > minimum_z + contact_tolerance
    downward_faces = (normals_z < 0) & above_build_plate
    if not np.any(downward_faces):
        return False

    face_angle_from_bed = np.degrees(
        np.arccos(np.clip(-normals_z[downward_faces], 0.0, 1.0))
    )
    overhang_angle = 90.0 - face_angle_from_bed
    return bool(np.any(overhang_angle > OVERHANG_THRESHOLD_DEGREES))


def _fits_any_printer(
    dimensions_mm: tuple[float, float, float],
    printer_bounds: tuple[tuple[float, float, float], ...],
) -> bool:
    ordered_model = sorted(dimensions_mm)
    for bounds in printer_bounds:
        ordered_printer = sorted(bounds)
        if all(m <= p for m, p in zip(ordered_model, ordered_printer)):
            return True
    return False


def _catalog_printer_bounds(technology: str | None) -> tuple[tuple[float, float, float], ...] | None:
    if not technology:
        return None
    try:
        from catalog import services as catalog_services
        from catalog.models import Technology

        tech_obj = Technology.objects.filter(code__iexact=technology).first()
        if tech_obj is not None:
            specs = [
                p.dims_mm
                for p in catalog_services.get_printer_specs(include_inactive=True)
                if p.technology_id == str(tech_obj.pk)
            ]
            if specs:
                return tuple(specs)
    except Exception:
        pass
    return DEFAULT_PRINTER_BOUNDS_MM.get(technology)


def _catalog_min_wall_thickness(technology: str | None) -> float | None:
    if not technology:
        return None
    try:
        from catalog import services as catalog_services

        params = catalog_services.get_tariff_params()
        thin_map = params.get("thin_wall_mm")
        if isinstance(thin_map, dict) and technology in thin_map:
            return float(thin_map[technology])
    except Exception:
        pass
    return MIN_WALL_THICKNESS_MM.get(technology)


def _check_catalog_compatibility(
    context: ValidationContext,
    *,
    extension: str,
    body_count: int,
) -> list[ValidationFinding] | None:
    try:
        from catalog import services as catalog_services
        from catalog.models import (
            Color,
            Material,
            PostProcessing,
            QualityProfile,
            Technology,
        )
        from django.db.models import Q

        if not Technology.objects.exists():
            return None
        tech_obj = (
            Technology.objects.filter(code__iexact=context.technology).first()
            if context.technology
            else None
        )
        mat_obj = (
            Material.objects.filter(name__iexact=context.material.strip()).first()
            if context.material
            else None
        )
        qual_obj = (
            QualityProfile.objects.filter(
                technology=tech_obj,
                name__iexact=context.quality_profile.strip(),
            ).first()
            if tech_obj and context.quality_profile
            else (
                QualityProfile.objects.filter(
                    name__iexact=context.quality_profile.strip()
                ).first()
                if context.quality_profile
                else None
            )
        )
        col_obj = (
            Color.objects.filter(name__iexact=context.color.strip()).first()
            if context.color
            else None
        )
        if not (tech_obj and mat_obj and qual_obj and col_obj):
            return None
        pp_query = Q()
        has_pp_filter = False
        for opt in context.post_processing:
            cleaned = (opt or "").strip()
            if cleaned:
                pp_query |= Q(name__iexact=cleaned) | Q(code__iexact=cleaned)
                has_pp_filter = True
        pps = list(PostProcessing.objects.filter(pp_query)) if has_pp_filter else []
        if context.assembly_selected and not any(
            getattr(p, "requires_multibody_3mf", False) for p in pps
        ):
            assembly_pp = PostProcessing.objects.filter(
                requires_multibody_3mf=True,
                is_active=True,
            ).first()
            if assembly_pp is not None:
                pps.append(assembly_pp)
        issues = catalog_services.check_compatibility(
            technology=tech_obj,
            material=mat_obj,
            quality_profile=qual_obj,
            color=col_obj,
            post_processings=pps,
            model_format=extension.lstrip(".").upper(),
            body_count=body_count,
        )
        return [_finding("E-05", "error", issue.message) for issue in issues]
    except Exception:
        return None


def _check_compatibility_errors(
    context: ValidationContext,
    *,
    extension: str,
    body_count: int,
) -> list[ValidationFinding]:
    catalog_errors = _check_catalog_compatibility(
        context,
        extension=extension,
        body_count=body_count,
    )
    if catalog_errors is not None:
        return catalog_errors

    errors: list[ValidationFinding] = []
    tech = context.technology.upper() if context.technology else None
    material = context.material.strip().lower() if context.material else None
    color = context.color.strip().lower() if context.color else None
    quality = context.quality_profile.strip().lower() if context.quality_profile else None
    post_opts = {opt.strip().lower() for opt in context.post_processing if opt and opt.strip()}

    if tech and material and tech in TECH_MATERIALS and material not in TECH_MATERIALS[tech]:
        errors.append(
            _finding(
                "E-05",
                "error",
                f"Материал «{context.material}» несовместим с технологией {tech}.",
            )
        )
    if tech and quality and tech in TECH_QUALITY_PROFILES and quality not in TECH_QUALITY_PROFILES[tech]:
        errors.append(
            _finding(
                "E-05",
                "error",
                f"Профиль качества «{context.quality_profile}» недоступен для {tech}.",
            )
        )
    if material and color and material in MATERIAL_COLORS and color not in MATERIAL_COLORS[material]:
        errors.append(
            _finding(
                "E-05",
                "error",
                f"Цвет «{context.color}» недоступен для материала «{context.material}».",
            )
        )
    if "покраска" in post_opts or "painting" in post_opts:
        if tech == "DMLS" or color == "прозрачный":
            errors.append(
                _finding(
                    "E-05",
                    "error",
                    "Опция «Покраска» недоступна для DMLS и прозрачных материалов.",
                )
            )
    if context.assembly_selected and (extension != ".3mf" or body_count <= 1):
        errors.append(
            _finding(
                "E-05",
                "error",
                "Опция «Сборка» доступна только для файла 3MF с несколькими телами.",
            )
        )
    return errors


def validate_model_file(
    file: BinaryIO,
    extension: str | None = None,
    context: ValidationContext | None = None,
) -> ValidationResult:
    extension = (
        extension or os.path.splitext(getattr(file, "name", ""))[1]
    ).lower()
    if extension not in SUPPORTED_FORMATS:
        return _result([
            _finding(
                "E-01",
                "error",
                "Поддерживаются только файлы STL, OBJ и 3MF.",
            )
        ])

    reported_size = getattr(file, "size", None)
    if isinstance(reported_size, int) and reported_size > MAX_FILE_SIZE:
        return _result([
            _finding("E-01", "error", "Размер файла превышает 50 МиБ.")
        ])

    try:
        file.seek(0)
        content = file.read(MAX_FILE_SIZE + 1)
        file.seek(0)
    except (AttributeError, OSError, TypeError, ValueError):
        return _result([
            _finding("E-02", "error", "Файл не читается.")
        ])
    if not isinstance(content, bytes):
        return _result([
            _finding("E-02", "error", "Файл должен быть передан в бинарном виде.")
        ])
    if len(content) > MAX_FILE_SIZE:
        return _result([
            _finding("E-01", "error", "Размер файла превышает 50 МиБ.")
        ])
    if not content:
        return _result([
            _finding("E-02", "error", "Файл пуст.")
        ])

    detected_type = _detect_file_type(content)
    if detected_type == "zip" and extension == ".3mf":
        return _result([
            _finding("E-02", "error", "Архив 3MF не содержит модель.")
        ])
    if detected_type is None:
        return _result([
            _finding("E-02", "error", "Файл повреждён или не содержит модель.")
        ])
    if detected_type != SUPPORTED_FORMATS[extension]:
        return _result([
            _finding(
                "E-01",
                "error",
                "Сигнатура файла не соответствует расширению.",
            )
        ])

    if extension == ".3mf":
        archive_finding = _validate_3mf_archive(content)
        if archive_finding is not None:
            return _result([archive_finding])

    try:
        mesh = _load_mesh(content, extension[1:])
    except (
        IndexError,
        KeyError,
        OSError,
        RuntimeError,
        TypeError,
        ValueError,
        XMLSyntaxError,
        zipfile.BadZipFile,
        struct.error,
    ):
        return _result([
            _finding("E-02", "error", "Файл повреждён или не может быть разобран.")
        ])
    if mesh is None:
        return _result([
            _finding("E-02", "error", "Не удалось получить геометрию модели.")
        ])

    if extension == ".3mf" and _scale_3mf_to_mm(mesh) is None:
        return _result([
            _finding("E-02", "error", "В 3MF указана неизвестная единица измерения.")
        ])

    vertices = np.asarray(mesh.vertices, dtype=np.float64)
    if not np.isfinite(vertices).all():
        return _result([
            _finding("E-02", "error", "Координаты модели содержат NaN или Infinity.")
        ])
    if isinstance(mesh, trimesh.points.PointCloud):
        dimensions_mm = None
        if vertices.size:
            dimensions_mm = tuple(
                float(dimension) for dimension in np.ptp(vertices, axis=0)
            )
        return _result(
            [
                _finding(
                    "E-03",
                    "error",
                    "Модель вырождена: в файле нет ни одного тела.",
                )
            ],
            dimensions_mm,
        )

    findings: list[ValidationFinding] = []
    if len(mesh.faces) == 0:
        return _result([
            _finding(
                "E-03",
                "error",
                "Модель вырождена: в файле нет ни одного тела.",
            )
        ])

    if not mesh.is_watertight:
        findings.append(
            _finding(
                "W-01",
                "warning",
                "Сетка не замкнута; выполнена попытка заполнения отверстий в памяти.",
            )
        )
        trimesh.repair.fill_holes(mesh)
        trimesh.repair.fix_normals(mesh)

    extents = np.asarray(mesh.extents, dtype=np.float64)
    if not np.isfinite(extents).all():
        return _result([
            _finding("E-02", "error", "Габариты модели не удалось вычислить.")
        ])
    dimensions_mm = tuple(float(dimension) for dimension in extents)
    body_count = _count_bodies(mesh)
    volume = float(mesh.volume)
    if body_count == 0 or not np.isfinite(volume) or volume <= 0:
        findings.append(
            _finding(
                "E-03",
                "error",
                "Модель вырождена: объём должен быть положительным и присутствовать хотя бы один body.",
            )
        )
        return _result(findings, dimensions_mm)

    volume_cm3 = round(volume / 1000.0, 4)

    technology = context.technology.upper() if context and context.technology else None

    if context is not None:
        if context.available_printers_count == 0:
            findings.append(
                _finding(
                    "E-06",
                    "error",
                    "Нет ни одного активного принтера, прошедшего жёсткий фильтр распределения.",
                )
            )
        bounds_list = context.printer_bounds_mm or _catalog_printer_bounds(technology)
        if bounds_list is not None and not _fits_any_printer(dimensions_mm, bounds_list):
            findings.append(
                _finding(
                    "E-04",
                    "error",
                    "Габариты модели (с учётом поворота) не помещаются ни в один активный принтер выбранной технологии.",
                )
            )
        findings.extend(
            _check_compatibility_errors(
                context,
                extension=extension,
                body_count=body_count,
            )
        )

    if body_count > 1 and not (context and context.assembly_selected):
        findings.append(
            _finding(
                "W-04",
                "warning",
                multibody_warning(body_count, extension),
            )
        )

    if min(dimensions_mm) < 1 or max(dimensions_mm) > 1000:
        findings.append(
            _finding(
                "W-05",
                "warning",
                "Возможна ошибка единиц измерения: габарит меньше 1 мм или больше 1000 мм.",
            )
        )

    thickness_threshold = _catalog_min_wall_thickness(technology)
    if thickness_threshold is not None:
        minimum_thickness = _minimum_sampled_thickness(mesh)
        if minimum_thickness is not None and minimum_thickness < thickness_threshold:
            findings.append(
                _finding(
                    "W-02",
                    "warning",
                    thin_wall_warning(minimum_thickness, thickness_threshold, technology),
                )
            )

    needs_support = _has_supported_overhang(mesh)
    if needs_support:
        findings.append(
            _finding(
                "W-03",
                "warning",
                OVERHANG_WARNING,
            )
        )

    return _result(
        findings,
        dimensions_mm,
        needs_support=needs_support,
        volume_cm3=volume_cm3,
    )


def _load_and_validate_mesh(ext: str, data: bytes):
    from orders.exceptions import DomainError

    try:
        mesh = _load_mesh(data, ext[1:])
    except (
        IndexError,
        KeyError,
        OSError,
        RuntimeError,
        TypeError,
        ValueError,
        XMLSyntaxError,
        zipfile.BadZipFile,
        struct.error,
    ):
        raise DomainError("E-02: Файл повреждён или не может быть разобран.", "E-02")
    if mesh is None or isinstance(mesh, trimesh.points.PointCloud) or len(mesh.faces) == 0:
        raise DomainError("E-02: Модель не содержит полигональной сетки.", "E-02")
    if ext == ".3mf" and _scale_3mf_to_mm(mesh) is None:
        raise DomainError("E-02: В 3MF указана неизвестная единица измерения.", "E-02")
    vertices = np.asarray(mesh.vertices, dtype=np.float64)
    if not np.isfinite(vertices).all():
        raise DomainError("E-02: Координаты модели содержат NaN или Infinity.", "E-02")
    return mesh


def check_upload(file_name: str, data: bytes, *, parse_mesh: bool = True) -> str:
    """Быстрая проверка формата, сигнатуры и целостности файла при загрузке."""
    from orders.exceptions import DomainError

    ext = Path(file_name or "").suffix.lower()
    if ext not in SUPPORTED_FORMATS:
        raise DomainError("E-01: Допустимы только файлы STL, OBJ и 3MF.", "E-01")
    max_bytes = getattr(settings, "MAX_UPLOAD_BYTES", MAX_FILE_SIZE)
    if len(data) > max_bytes:
        raise DomainError("E-01: Размер файла превышает 50 МБ.", "E-01")
    if not data:
        raise DomainError("E-02: Файл пуст или повреждён.", "E-02")

    detected_type = _detect_file_type(data)
    if detected_type == "zip" and ext == ".3mf":
        raise DomainError("E-02: Архив 3MF не содержит модель.", "E-02")
    if detected_type is None:
        raise DomainError("E-02: Файл повреждён или не содержит модель.", "E-02")
    if detected_type != SUPPORTED_FORMATS[ext]:
        raise DomainError(
            "E-01: Содержимое файла не соответствует формату STL, OBJ или 3MF.",
            "E-01",
        )
    if ext == ".3mf":
        archive_finding = _validate_3mf_archive(data)
        if archive_finding is not None:
            raise DomainError(f"E-02: {archive_finding.message}", "E-02")

    if parse_mesh:
        _load_and_validate_mesh(ext, data)

    return SUPPORTED_FORMATS[ext].upper()


def analyze_mesh_bytes(file_name: str, data: bytes) -> dict:
    """Разбирает геометрию 3D-модели за один проход и возвращает метрики."""
    ext = Path(file_name or "").suffix.lower()
    check_upload(file_name, data, parse_mesh=False)
    mesh = _load_and_validate_mesh(ext, data)

    watertight = bool(mesh.is_watertight)
    repaired = False
    if not watertight:
        try:
            trimesh.repair.fill_holes(mesh)
            trimesh.repair.fix_normals(mesh)
            repaired = bool(mesh.is_watertight)
        except Exception:
            pass

    extents = np.asarray(mesh.extents, dtype=np.float64)
    bbox = [round(float(x), 2) for x in extents]
    body_count = max(_count_bodies(mesh), 1)
    vol_mm3 = abs(float(mesh.volume)) if len(mesh.faces) > 0 else 0.0
    volume_cm3 = round(vol_mm3 / 1000.0, 4) if np.isfinite(vol_mm3) and vol_mm3 > 0 else 0.0

    min_thickness = _minimum_sampled_thickness(mesh)

    needs_support = _has_supported_overhang(mesh)
    return {
        "bbox": bbox,
        "volume_cm3": volume_cm3,
        "body_count": int(body_count),
        "analysis": {
            "checks_version": GEOMETRY_CHECKS_VERSION,
            "watertight": watertight,
            "repaired": repaired,
            "min_thickness_mm": round(min_thickness, 4) if min_thickness is not None else None,
            "needs_support": needs_support,
        },
    }


def _fits_printer(printer_dims, bbox) -> bool:
    dims_sorted = sorted(float(x) for x in printer_dims)
    b_sorted = sorted(float(x) for x in bbox)
    return all(b_sorted[i] <= dims_sorted[i] + 1e-9 for i in range(3))


def validate(order, mv):
    """Валидация модели заказа с использованием catalog.services и сохранением ValidationResultRecord."""
    from catalog import services as catalog_services
    from models_app.models import PrintModel, ValidationResultRecord

    params = catalog_services.get_tariff_params()
    issues: list[dict[str, str]] = []

    analysis = getattr(mv, "analysis", None) or {}
    body_count = getattr(mv, "body_count", None)
    analyzed = None
    if analysis.get("checks_version") != GEOMETRY_CHECKS_VERSION and getattr(mv, "file", None):
        try:
            with mv.file.open("rb") as fh:
                analyzed = analyze_mesh_bytes(mv.file_name, fh.read())
            analysis = analyzed["analysis"]
            body_count = analyzed["body_count"]
        except Exception:
            pass

    body_count = int(body_count or 1)
    bbox = [mv.bbox_x or 0, mv.bbox_y or 0, mv.bbox_z or 0]
    tech, material = order.technology, order.material
    pps = list(order.post_processings.all())

    if (mv.volume_cm3 or 0) <= 0 or body_count < 1:
        issues.append(
            {
                "code": "E-03",
                "message": "Модель вырождена: нулевой объём или нет твёрдых тел.",
            }
        )

    fits_tech = True
    all_printers = []
    tech_printers = []
    if tech:
        all_printers = catalog_services.get_printer_specs(include_inactive=True)
        tech_printers = [
            p
            for p in all_printers
            if p.technology_id == str(tech.pk)
        ]
        if tech_printers and not any(_fits_printer(p.dims_mm, bbox) for p in tech_printers):
            fits_tech = False
            issues.append(
                {
                    "code": "E-04",
                    "message": "Габариты модели превышают область печати всех принтеров выбранной технологии.",
                }
            )

    compat_errors = []
    if tech and material and order.quality_profile and order.color:
        compat_issues = catalog_services.check_compatibility(
            technology=tech,
            material=material,
            quality_profile=order.quality_profile,
            color=order.color,
            post_processings=pps,
            delivery_method=order.delivery_method,
            pickup_point=order.pickup_point,
            model_format=(mv.format or "").upper(),
            body_count=body_count,
        )
        for ci in compat_issues:
            compat_errors.append(ci.message)
            issues.append({"code": ci.code, "message": ci.message})

    if tech and material and fits_tech and not compat_errors:
        from scheduling import engine as scheduling_engine

        mat_spec = catalog_services.get_material_spec(material.pk)
        req = scheduling_engine.OrderRequirements(
            technology_id=str(tech.pk),
            material=mat_spec,
            color_id=str(order.color.pk) if order.color else None,
            dims_mm=tuple(float(x or 0) for x in bbox),
            print_hours=0.0,
        )
        req_spec = scheduling_engine.required_specialization(req, all_printers)
        if not any(
            not scheduling_engine.evaluate_printer(p, req, req_spec)
            for p in all_printers
        ):
            issues.append(
                {
                    "code": "E-06",
                    "message": "Не найден принтер, удовлетворяющий жёстким условиям.",
                }
            )

    if analysis.get("watertight") is False:
        msg = "Сетка не замкнута (есть отверстия)."
        if analysis.get("repaired"):
            msg += " Выполнено автоматическое исправление."
        issues.append({"code": "W-01", "message": msg})

    thin_map = params.get("thin_wall_mm", MIN_WALL_THICKNESS_MM)
    min_thickness = analysis.get("min_thickness_mm")
    if tech and min_thickness is not None and min_thickness < (threshold := thin_map.get(tech.code, 0.8)):
        issues.append(
            {
                "code": "W-02",
                "message": thin_wall_warning(min_thickness, threshold, tech.code),
            }
        )

    needs_support = bool(analysis.get("needs_support"))
    if needs_support:
        issues.append(
            {
                "code": "W-03",
                "message": OVERHANG_WARNING,
            }
        )

    has_assembly = any(
        getattr(p, "code", "") == "ASSEMBLY" or p.name == "Сборка" for p in pps
    )
    if body_count > 1 and not has_assembly:
        issues.append(
            {
                "code": "W-04",
                "message": multibody_warning(body_count, mv.format or ""),
            }
        )

    if bbox and max(bbox) > 0 and (min(bbox) < 1 or max(bbox) > 1000):
        issues.append(
            {
                "code": "W-05",
                "message": "Подозрительные единицы измерения: габарит < 1 мм или > 1000 мм.",
            }
        )

    if any(i["code"].startswith("E-") for i in issues):
        verdict = "ERROR"
    elif issues:
        verdict = "WARNING"
    else:
        verdict = "OK"

    if getattr(mv, "_state", None) is not None and not mv._state.adding:
        ValidationResultRecord.objects.create(
            model_version=mv,
            verdict=verdict,
            issues=issues,
            needs_support=needs_support,
        )
        pm = mv.print_model
        pm.status = (
            PrintModel.Status.REJECTED
            if verdict == "ERROR"
            else PrintModel.Status.VALIDATED
        )
        pm.validation_errors = [item["message"] for item in issues]
        existing_result = dict(pm.validation_result or {})
        if analyzed is not None:
            version_metrics = dict(existing_result.get("version_metrics") or {})
            version_metrics[str(mv.version)] = {"body_count": body_count, "analysis": analysis}
            existing_result["version_metrics"] = version_metrics
        existing_result.update(
            {
                "state": "completed",
                "valid": verdict != "ERROR",
                "verdict": verdict,
                "findings": issues,
                "dimensions_mm": bbox,
                "volume_cm3": mv.volume_cm3,
                "needs_support": needs_support,
            }
        )
        pm.validation_result = existing_result
        pm.save(
            update_fields=(
                "status",
                "validation_errors",
                "validation_result",
                "updated_at",
            )
        )

    result = {
        "version": mv.version,
        "verdict": verdict,
        "issues": issues,
        "needs_support": needs_support,
    }
    meta = dict(order.model_meta or {})
    meta["validation"] = result
    order.model_meta = meta
    order.save(update_fields=["model_meta", "updated_at"])
    return SimpleNamespace(**result)


def latest_for(mv):
    """Последний результат валидации для версии модели."""
    from models_app.models import ValidationResultRecord

    if mv is None or getattr(mv, "_state", None) is None:
        return None
    record = (
        ValidationResultRecord.objects.filter(model_version=mv)
        .order_by("-created_at")
        .first()
    )
    if record is None:
        return None
    return SimpleNamespace(
        version=mv.version,
        verdict=record.verdict,
        issues=record.issues,
        needs_support=record.needs_support,
    )
