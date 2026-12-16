import re
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
import trimesh
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from users.models import User
from models_app.models import PrintModel
from validation.api import validate_file
from validation.benchmarks import TYPICAL_BENCHMARK_CASES, calculate_spec_quote
from validation.contracts import ValidationContext
from validation.services import (
    MAX_3MF_UNCOMPRESSED_SIZE,
    MAX_FILE_SIZE,
    MAX_THICKNESS_SAMPLES,
    THICKNESS_RAY_BATCH_SIZE,
    _count_bodies,
    _minimum_sampled_thickness,
    _validate_3mf_archive,
    analyze_mesh_bytes,
)


def export_mesh(mesh: trimesh.Trimesh, file_type: str) -> bytes:
    data = mesh.export(file_type=file_type)
    return data.encode("utf-8") if isinstance(data, str) else data


def box_mesh(
    extents: tuple[float, float, float] = (10.0, 20.0, 30.0),
) -> trimesh.Trimesh:
    return trimesh.creation.box(extents=extents)


def meter_3mf() -> bytes:
    model_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<model unit="meter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">
  <resources>
    <object id="1" type="model">
      <mesh>
        <vertices>
          <vertex x="0" y="0" z="0"/>
          <vertex x="0.01" y="0" z="0"/>
          <vertex x="0" y="0.01" z="0"/>
          <vertex x="0" y="0" z="0.01"/>
        </vertices>
        <triangles>
          <triangle v1="0" v2="2" v3="1"/>
          <triangle v1="0" v2="1" v3="3"/>
          <triangle v1="0" v2="3" v3="2"/>
          <triangle v1="1" v2="2" v3="3"/>
        </triangles>
      </mesh>
    </object>
  </resources>
  <build><item objectid="1"/></build>
</model>
"""
    archive = BytesIO()
    with ZipFile(archive, "w", ZIP_DEFLATED) as zip_file:
        zip_file.writestr("3D/3dmodel.model", model_xml)
    return archive.getvalue()


class ValidationTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="validator@example.com",
            password="Strong-pass-123",
        )
        self.client.force_authenticate(self.user)
        queue_patcher = patch("models_app.api.django_rq.get_queue")
        self.addCleanup(queue_patcher.stop)
        self.queue = queue_patcher.start()
        self.queue.return_value.enqueue.side_effect = (
            lambda task, *args, **kwargs: task(*args, **kwargs)
        )

    def tearDown(self):
        for model in PrintModel.objects.all():
            if re.fullmatch(r"models/[0-9a-f]{32}\.(stl|obj|3mf)", model.file.name):
                model.file.delete(save=False)
        super().tearDown()

    def test_rejects_empty_file(self):
        file = SimpleUploadedFile("empty.stl", b"", content_type="model/stl")
        response = self.client.post(
            reverse("validation-upload"),
            {"file": file},
            format="multipart",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(response.data["errors"])

    def test_validates_obj_dimensions(self):
        obj = export_mesh(box_mesh(), "obj")
        file = SimpleUploadedFile(
            "cube.obj",
            obj,
            content_type="text/plain",
        )
        response = self.client.post(
            reverse("validation-upload"),
            {"file": file},
            format="multipart",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data["valid"])
        self.assertEqual(response.data["dimensions"], [10.0, 20.0, 30.0])

    def test_analyzes_obj_with_texture_coordinates(self):
        obj = b"""o tetrahedron
v 0 0 0
v 10 0 0
v 0 10 0
v 0 0 10
vt 0 0
vt 1 0
vt 0 1
vt 1 1
usemtl sample
f 1/1 3/3 2/2
f 1/1 2/2 4/4
f 1/1 4/4 3/3
f 2/2 3/3 4/4
"""

        result = analyze_mesh_bytes("textured.obj", obj)

        self.assertEqual(result["bbox"], [10.0, 10.0, 10.0])
        self.assertEqual(result["body_count"], 1)

    def test_revalidates_saved_model(self):
        model = PrintModel.objects.create(
            owner=self.user,
            file=SimpleUploadedFile(
                "cube.obj",
                export_mesh(box_mesh((5.0, 6.0, 7.0)), "obj"),
            ),
            original_name="cube.obj",
            format=PrintModel.Format.OBJ,
            size=20,
        )
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("validation-model", args=[model.pk]))

        model.refresh_from_db()
        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
        self.assertIsNone(response.data["valid"])
        self.assertEqual(model.status, PrintModel.Status.VALIDATED)
        self.assertEqual(model.width_mm, 5.0)
        self.assertEqual(model.validation_result["state"], "completed")

    def test_loads_stl_obj_and_3mf_with_dimensions(self):
        mesh = box_mesh()
        for file_type in ("stl", "obj", "3mf"):
            with self.subTest(file_type=file_type):
                result = validate_file(
                    BytesIO(export_mesh(mesh, file_type)),
                    f"box.{file_type}",
                )

                self.assertTrue(result.valid)
                self.assertEqual(result.dimensions_mm, (10.0, 20.0, 30.0))

    def test_converts_3mf_units_to_millimeters(self):
        result = validate_file(BytesIO(meter_3mf()), "meter-model.3mf")

        self.assertTrue(result.valid)
        self.assertEqual(result.dimensions_mm, (10.0, 10.0, 10.0))

    def test_rejects_signature_mismatch_with_e01(self):
        result = validate_file(BytesIO(export_mesh(box_mesh(), "obj")), "model.stl")

        self.assertFalse(result.valid)
        self.assertEqual(result.findings[0].code, "E-01")

    def test_rejects_oversized_upload_with_e01(self):
        class OversizedFile:
            name = "large.stl"
            size = MAX_FILE_SIZE + 1

        result = validate_file(OversizedFile(), "large.stl")

        self.assertFalse(result.valid)
        self.assertEqual(result.findings[0].code, "E-01")

    def test_reports_point_cloud_as_degenerate_e03(self):
        obj = b"v 0 0 0\nv 10 20 30\n"
        result = validate_file(BytesIO(obj), "points.obj")

        self.assertFalse(result.valid)
        self.assertEqual(result.findings[0].code, "E-03")

    def test_attempts_to_repair_open_mesh_in_memory_with_w01(self):
        mesh = box_mesh()
        mesh.update_faces(np.arange(len(mesh.faces)) != 0)
        result = validate_file(BytesIO(export_mesh(mesh, "stl")), "open.stl")

        codes = {finding.code for finding in result.findings}
        self.assertTrue(result.valid)
        self.assertIn("W-01", codes)
        self.assertNotIn("E-03", codes)

    def test_wall_thickness_warning_uses_selected_technology(self):
        file_data = export_mesh(box_mesh((0.6, 10.0, 10.0)), "stl")

        fdm_result = validate_file(
            BytesIO(file_data),
            "thin.stl",
            ValidationContext(technology="FDM"),
        )
        sls_result = validate_file(
            BytesIO(file_data),
            "thin.stl",
            ValidationContext(technology="SLS"),
        )

        self.assertIn("W-02", {finding.code for finding in fdm_result.findings})
        self.assertNotIn("W-02", {finding.code for finding in sls_result.findings})

    def test_thickness_ignores_first_exit_through_adjacent_face(self):
        mesh = box_mesh((10, 10, 10))
        adjacent = np.flatnonzero(mesh.face_normals @ mesh.face_normals[0] == 0)[0]
        opposite = np.flatnonzero(mesh.face_normals @ mesh.face_normals[1] == -1)[0]
        origins = mesh.triangles_center[:2]
        hits = origins - mesh.face_normals[:2] * np.array([[0.02], [10.0]])
        with patch.object(mesh.ray, "intersects_id", return_value=(
            np.array([adjacent, opposite]), np.array([0, 1]), hits,
        )):
            self.assertAlmostEqual(_minimum_sampled_thickness(mesh), 10)

    def test_thickness_uses_minimum_across_batches_including_last_partial_batch(self):
        # 36 faces: two full batches, then four faces of the thin box.
        boxes = [box_mesh((10, 10, width)) for width in (4, 8, 0.6)]
        for i, box in enumerate(boxes):
            box.apply_translation((20 * i, 0, 0))
        mesh = trimesh.util.concatenate(boxes)
        # Only the last four rays can find the 0.6 mm wall.
        thin_faces = (np.arange(len(mesh.faces)) >= 24) & (np.abs(mesh.face_normals[:, 2]) > 0.9)
        mesh.faces = mesh.faces[np.argsort(thin_faces, kind="stable")]
        with patch.object(mesh.ray, "intersects_id", wraps=mesh.ray.intersects_id) as cast:
            self.assertAlmostEqual(_minimum_sampled_thickness(mesh), 0.6)
        self.assertEqual([len(call.args[0]) for call in cast.call_args_list], [16, 16, 4])

    def test_thickness_bounds_ray_batches_without_reducing_sample_count(self):
        mesh = trimesh.creation.icosphere(subdivisions=4)
        empty = np.empty(0, dtype=np.int64)
        with patch.object(mesh.ray, "intersects_id", return_value=(
            empty, empty, np.empty((0, 3)),
        )) as cast:
            self.assertIsNone(_minimum_sampled_thickness(mesh))
        batches = [call.args[0] for call in cast.call_args_list]
        self.assertLessEqual(max(map(len, batches)), THICKNESS_RAY_BATCH_SIZE)
        expected = np.linspace(0, len(mesh.faces) - 1, MAX_THICKNESS_SAMPLES, dtype=np.int64)
        np.testing.assert_array_equal(np.concatenate(batches), mesh.triangles_center[expected])

    def test_overhang_warning_sets_support_result(self):
        mesh = box_mesh()
        mesh.apply_transform(
            trimesh.transformations.rotation_matrix(
                np.deg2rad(30),
                (0, 1, 0),
            )
        )
        result = validate_file(BytesIO(export_mesh(mesh, "stl")), "tilted.stl")

        self.assertIn("W-03", {finding.code for finding in result.findings})
        self.assertTrue(result.needs_support)
        self.assertEqual(result.support_factor, 1.0)

    def test_body_count_matches_face_connectivity_even_for_fragmented_meshes(self):
        rng = np.random.default_rng(32)
        mesh = trimesh.creation.icosphere(subdivisions=2)
        shuffled = rng.permutation(len(mesh.faces))
        for size in (1, 75, 230, len(mesh.faces)):
            with self.subTest(faces=size):
                part = mesh.copy()
                part.update_faces(shuffled[:size])
                self.assertEqual(_count_bodies(part), len(part.split(only_watertight=False)))

    def test_disconnected_bodies_warn_unless_assembly_selected(self):
        first = box_mesh()
        second = box_mesh()
        second.apply_translation((30, 0, 0))
        data = export_mesh(trimesh.util.concatenate((first, second)), "stl")

        separate_result = validate_file(BytesIO(data), "parts.stl")
        assembly_result = validate_file(
            BytesIO(data),
            "parts.stl",
            ValidationContext(assembly_selected=True),
        )

        self.assertIn("W-04", {finding.code for finding in separate_result.findings})
        finding = next(finding for finding in separate_result.findings if finding.code == "W-04")
        self.assertIn("(2)", finding.message)
        self.assertIn("нужен файл 3MF", finding.message)
        self.assertNotIn("W-04", {finding.code for finding in assembly_result.findings})

    def test_warns_about_suspicious_model_units(self):
        result = validate_file(
            BytesIO(export_mesh(box_mesh((1200.0, 20.0, 20.0)), "stl")),
            "large.stl",
        )

        self.assertIn("W-05", {finding.code for finding in result.findings})

    def test_rejects_3mf_over_expansion_limit_with_e02(self):
        archive_context = MagicMock()
        archive_context.__enter__.return_value.infolist.return_value = [
            SimpleNamespace(file_size=MAX_3MF_UNCOMPRESSED_SIZE + 1)
        ]
        with patch("validation.services.zipfile.ZipFile", return_value=archive_context):
            finding = _validate_3mf_archive(b"")

        self.assertIsNotNone(finding)
        self.assertEqual(finding.code, "E-02")

    def test_benchmark_30_reference_orders_spec_compliance(self):
        # 24 typical orders T-01..T-24 (Appendix 7, Table 35): price diff <= 1 RUB, days diff == 0
        for case in TYPICAL_BENCHMARK_CASES:
            with self.subTest(case=case["id"]):
                price_rub, days = calculate_spec_quote(
                    technology=case["tech"],
                    material=case["mat"],
                    quality=case["qual"],
                    volume_cm3=case["vol"],
                    quantity=case["qty"],
                    needs_support=case["support"],
                    post_processing=case["post"],
                    delivery=case["deliv"],
                )
                self.assertLessEqual(abs(price_rub - case["price"]), 1)
                self.assertEqual(days, case["days"])

        # P-01: unsupported format STEP -> E-01
        p01 = validate_file(BytesIO(b"ISO-10303-21;"), "part.step")
        self.assertEqual(p01.verdict, "ERROR")
        self.assertEqual(p01.findings[0].code, "E-01")

        # P-02: truncated/corrupted STL -> E-02
        p02 = validate_file(BytesIO(b"solid broken"), "broken.stl")
        self.assertEqual(p02.verdict, "ERROR")
        self.assertEqual(p02.findings[0].code, "E-02")

        # P-03: 700x700x700 mm model on FDM -> E-04 (exceeds all FDM printers)
        p03 = validate_file(
            BytesIO(export_mesh(box_mesh((700.0, 700.0, 700.0)), "stl")),
            "huge.stl",
            ValidationContext(technology="FDM"),
        )
        self.assertEqual(p03.verdict, "ERROR")
        self.assertIn("E-04", {f.code for f in p03.findings})

        # P-04: SLA Standard Resin + color 'красный' -> E-05
        p04 = validate_file(
            BytesIO(export_mesh(box_mesh((50.0, 50.0, 50.0)), "stl")),
            "part.stl",
            ValidationContext(
                technology="SLA",
                material="Стандартная смола",
                quality_profile="Стандартное",
                color="красный",
            ),
        )
        self.assertEqual(p04.verdict, "ERROR")
        self.assertIn("E-05", {f.code for f in p04.findings})

        # P-05: DMLS when DMLS-01 is retired (0 active printers) -> E-06
        p05 = validate_file(
            BytesIO(export_mesh(box_mesh((60.0, 40.0, 40.0)), "stl")),
            "steel.stl",
            ValidationContext(
                technology="DMLS",
                material="Нержавеющая сталь 316L",
                quality_profile="Стандартное",
                color="металлик",
                available_printers_count=0,
            ),
        )
        self.assertEqual(p05.verdict, "ERROR")
        self.assertIn("E-06", {f.code for f in p05.findings})

        # P-06: thin walls + overhang + open mesh -> WARNING with W-01, W-02, W-03
        thin_tilted = box_mesh((0.5, 40.0, 40.0))
        thin_tilted.apply_transform(
            trimesh.transformations.rotation_matrix(np.deg2rad(30), (0, 1, 0))
        )
        thin_tilted.update_faces(np.arange(len(thin_tilted.faces)) != 0)
        p06 = validate_file(
            BytesIO(export_mesh(thin_tilted, "stl")),
            "statuette.stl",
            ValidationContext(technology="FDM"),
        )
        self.assertEqual(p06.verdict, "WARNING")
        self.assertTrue(p06.valid)
        self.assertTrue(p06.needs_support)
        self.assertEqual({f.code for f in p06.findings}, {"W-01", "W-02", "W-03"})
        p06_price, p06_days = calculate_spec_quote(
            technology="FDM",
            material="PLA",
            quality="Стандартное",
            volume_cm3=60.0,
            quantity=1,
            needs_support=True,
        )
        self.assertEqual(p06_price, 434)  # 433.038 ₽ before rounding up
        self.assertEqual(p06_days, 1)
