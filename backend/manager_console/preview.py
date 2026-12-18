"""Ортографическая проекция поверхности модели в символьных ячейках терминала."""
from io import BytesIO
from math import cos, sin
from zipfile import ZipFile

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import Screen
from textual.widgets import Footer, Static

from .api import ApiError
from .presentation import ACCENT_DARK


def load_surface(data, file_format):
    try:
        import numpy as np
        import trimesh
    except ImportError as exc:
        raise ApiError("Для 3D установите зависимости из backend/manager_console/requirements.txt.") from exc
    kind = file_format.lower()
    if kind not in ("stl", "obj", "3mf"):
        raise ApiError("Поддерживаются STL, OBJ и 3MF.")
    try:
        if kind == "3mf":
            with ZipFile(BytesIO(data)) as archive:
                members = archive.infolist()
                if len(members) > 2000 or sum(item.file_size for item in members) > 500 * 1024**2:
                    raise ValueError
                if any(item.file_size > max(1024**2, item.compress_size * 100) for item in members):
                    raise ValueError
        mesh = trimesh.load_scene(BytesIO(data), file_type=kind, process=False, skip_materials=True).to_geometry()
        if not isinstance(mesh, trimesh.Trimesh) or not mesh.area or not np.isfinite(mesh.area):
            raise ValueError
        # Ограничиваем работу при вращении независимо от числа треугольников исходного файла.
        points, faces = trimesh.sample.sample_surface(mesh, 80000, seed=42)
        points -= mesh.bounds.mean(axis=0)
        points /= np.linalg.norm(mesh.extents)
        if not np.isfinite(points).all():
            raise ValueError
        return points, mesh.face_normals[faces]
    except Exception as exc:
        raise ApiError("Не удалось прочитать поверхность модели. Проверьте файл и зависимости для 3D.") from exc


def project(surface, width, height, yaw, pitch, zoom):
    import numpy as np
    points, normals = surface
    x_axis = np.array([cos(yaw), -sin(yaw), 0])
    y_axis = np.array([sin(yaw) * sin(pitch), cos(yaw) * sin(pitch), -cos(pitch)])
    depth_axis = np.cross(x_axis, y_axis)
    scale = min(width, 2 * height) * zoom
    x = np.floor(width / 2 + scale * (points @ x_axis)).astype(int)
    y = np.floor(height / 2 + scale * (points @ y_axis) / 2).astype(int)
    visible = (x >= 0) & (x < width) & (y >= 0) & (y < height)
    pixels = y[visible] * width + x[visible]
    # Глубина и яркость упакованы вместе, остаётся ближайшая к камере точка.
    ramp = np.array(list(" .:-=+*#%@"))
    depth = ((points[visible] @ depth_axis + 1) * 100000).astype(int)
    light = -0.4 * x_axis - 0.55 * y_axis - 0.72 * depth_axis
    intensity = np.abs(normals[visible] @ light)
    shade = 2 + np.rint((len(ramp) - 3) * intensity).astype(int)
    frame = np.zeros(width * height, dtype=int)
    np.maximum.at(frame, pixels, depth * len(ramp) + shade)
    image = ramp[(frame % len(ramp)).reshape(height, width)]
    return "\n".join("".join(row) for row in image)


class ModelView(Screen):
    BINDINGS = [
        ("escape", "pop_screen", "Назад"),
        Binding("left", "rotate(-1,0)", show=False), Binding("right", "rotate(1,0)", show=False),
        Binding("up", "rotate(0,1)", show=False), Binding("down", "rotate(0,-1)", show=False),
        ("plus", "zoom(1.2)", "Ближе"), ("minus", "zoom(0.8333)", "Дальше"), ("r", "reset", "Сброс"),
    ]

    def __init__(self, model, surface):
        super().__init__()
        self.model = model
        self.surface = surface
        self.yaw, self.pitch, self.zoom = 0.6, 0.5, 1.1

    def compose(self) -> ComposeResult:
        yield Static(f"  {self.model['file_name']}    v{self.model['version']}    /    Стрелки: поворот   +/-: масштаб",
                     markup=False, classes="section")
        yield Static("", id="surface", markup=False)
        yield Footer()

    def on_resize(self):
        self.call_after_refresh(self.draw)

    def on_mount(self):
        self.call_after_refresh(self.draw)

    def draw(self):
        view = self.query_one("#surface", Static)
        width, height = view.size
        if width and height:
            frame = project(self.surface, width, height, self.yaw, self.pitch, self.zoom)
            view.update(Text(frame, style=ACCENT_DARK, no_wrap=True))

    def action_pop_screen(self):
        self.app.pop_screen()

    def action_rotate(self, dx, dy):
        self.yaw += 0.18 * dx
        self.pitch += 0.18 * dy
        self.draw()

    def action_zoom(self, factor):
        self.zoom = max(0.3, min(6, self.zoom * factor))
        self.draw()

    def action_reset(self):
        self.yaw, self.pitch, self.zoom = 0.6, 0.5, 1.1
        self.draw()
