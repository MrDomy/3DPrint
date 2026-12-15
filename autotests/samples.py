from io import BytesIO
from zipfile import ZipFile

POINTS = [(0, 0, 0), (10, 0, 0), (0, 20, 0), (0, 0, 30)]
FACES = [(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)]
XYZ = ["{} {} {}".format(*p) for p in POINTS]
OBJ = (
    "".join(f"v {p}\n" for p in XYZ)
    + "".join(f"f {a + 1} {b + 1} {c + 1}\n" for a, b, c in FACES)
).encode()
STL = (
    "solid part\n"
    + "".join(
        "facet normal 0 0 0\nouter loop\n"
        + "".join(f"vertex {XYZ[i]}\n" for i in face)
        + "endloop\nendfacet\n"
        for face in FACES
    )
    + "endsolid part\n"
).encode()


def archive(xml):
    buf = BytesIO()
    with ZipFile(buf, "w") as z:
        z.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>',
        )
        z.writestr(
            "_rels/.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>',
        )
        z.writestr("3D/3dmodel.model", xml)
    return buf.getvalue()


MF = archive(
    '<model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"><resources><object id="1" type="model"><mesh><vertices>'
    + "".join('<vertex x="{}" y="{}" z="{}"/>'.format(*p) for p in POINTS)
    + "</vertices><triangles>"
    + "".join('<triangle v1="{}" v2="{}" v3="{}"/>'.format(*f) for f in FACES)
    + '</triangles></mesh></object></resources><build><item objectid="1"/></build></model>'
)
FILES = {"obj": OBJ, "stl": STL, "3mf": MF}


def file(name, data):
    return {"name": name, "mimeType": "application/octet-stream", "buffer": data}
