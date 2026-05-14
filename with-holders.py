import csv
import json
import os

import FreeCAD as App
import FreeCADGui as Gui


# =========================
# ЗАГРУЗКА JSON
# =========================

CONFIG_JSON_PATH = globals().get(
    "CONFIG_JSON_PATH",
    r"C:\temp\config.json"
)

CONFIG_JSON_PATH = os.path.abspath(CONFIG_JSON_PATH)
CONFIG_DIR = os.path.dirname(CONFIG_JSON_PATH)


def resolve_path(path_value):
    """
    Абсолютный путь возвращается как есть.
    Относительный путь считается относительно директории config.json.
    """
    path_value = os.path.expandvars(os.path.expanduser(str(path_value)))

    if os.path.isabs(path_value):
        return path_value

    return os.path.abspath(os.path.join(CONFIG_DIR, path_value))


with open(CONFIG_JSON_PATH, "r", encoding="utf-8") as f:
    CFG = json.load(f)


SIZE_X = float(CFG["size_x"])
SIZE_Y = float(CFG["size_y"])

POINTS_CSV_PATH = resolve_path(CFG["points_csv_path"])
HOLDERS_CSV_PATH = resolve_path(CFG["holders_csv_path"])
OUTPUT_PATH = resolve_path(CFG["output_path"])

BASE_HEIGHT = float(CFG.get("base_height", 4.0))

CYLINDER_DIAMETER = float(CFG["cylinder_diameter"])
HOLE_DIAMETER = float(CFG["hole_diameter"])
HOLE_DEPTH = float(CFG["hole_depth"])

HOLDER_CFG = CFG["holder"]

HX = float(HOLDER_CFG["hx"])
HY = float(HOLDER_CFG["hy"])
HZ = float(HOLDER_CFG["hz"])

PW = float(HOLDER_CFG["pw"])
PH = float(HOLDER_CFG["ph"])
PZ = float(HOLDER_CFG["pz"])

DZ = float(HOLDER_CFG["dz"])
DD = float(HOLDER_CFG["dd"])


# =========================
# CSV
# =========================

def read_csv_points(csv_path, expected_cols):
    points = []

    with open(csv_path, newline="", encoding="utf-8-sig") as f:
        sample = f.read(1024)
        f.seek(0)

        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;")
        except csv.Error:
            dialect = csv.excel

        has_header = csv.Sniffer().has_header(sample)
        reader = csv.reader(f, dialect)

        if has_header:
            next(reader, None)

        for row_num, row in enumerate(reader, start=1):
            if not row or len(row) < expected_cols:
                continue

            try:
                values = [
                    float(row[i].strip().replace(",", "."))
                    for i in range(expected_cols)
                ]
            except ValueError:
                raise ValueError(f"Ошибка CSV в строке {row_num}: {row}")

            points.append(tuple(values))

    return points


def nearest_base_edge(x, y):
    distances = {
        "LEFT": x,
        "RIGHT": SIZE_X - x,
        "BOTTOM": y,
        "TOP": SIZE_Y - y,
    }
    return min(distances, key=distances.get)


# =========================
# ЦИЛИНДРЫ С ГЛУХИМИ ОТВЕРСТИЯМИ
# =========================

def make_cylinder_with_blind_hole(doc, index, x, y, z):
    outer_radius = CYLINDER_DIAMETER / 2.0
    hole_radius = HOLE_DIAMETER / 2.0

    if hole_radius >= outer_radius:
        raise ValueError("hole_diameter должен быть меньше cylinder_diameter")

    cyl = doc.addObject("Part::Cylinder", f"Cylinder_{index:03d}")
    cyl.Radius = outer_radius
    cyl.Height = z
    cyl.Placement.Base = App.Vector(x, y, BASE_HEIGHT)

    actual_hole_depth = min(HOLE_DEPTH, z)

    hole = doc.addObject("Part::Cylinder", f"BlindHoleTool_{index:03d}")
    hole.Radius = hole_radius
    hole.Height = actual_hole_depth + 0.1
    hole.Placement.Base = App.Vector(
        x,
        y,
        BASE_HEIGHT + z - actual_hole_depth,
    )

    cut = doc.addObject("Part::Cut", f"CylinderWithBlindHole_{index:03d}")
    cut.Base = cyl
    cut.Tool = hole

    cyl.ViewObject.Visibility = False
    hole.ViewObject.Visibility = False

    return cut


# =========================
# HOLDER
# =========================

def make_wall_hole(doc, name, center, direction, length):
    direction = direction.normalize()
    base = center - direction.multiply(length / 2.0)

    hole = doc.addObject("Part::Cylinder", name)
    hole.Radius = DD / 2.0
    hole.Height = length
    hole.Placement.Base = base
    hole.Placement.Rotation = App.Rotation(App.Vector(0, 0, 1), direction)
    hole.ViewObject.Visibility = False

    return hole


def make_holder(doc, index, x, y):
    edge = nearest_base_edge(x, y)

    short_side = min(HX, HY)
    long_side = max(HX, HY)

    if edge in ("LEFT", "RIGHT"):
        holder_x = short_side
        holder_y = long_side
        wall_span = holder_y
    else:
        holder_x = long_side
        holder_y = short_side
        wall_span = holder_x

    if PW >= wall_span:
        raise ValueError(
            f"PW слишком большой для Holder_{index:03d}: "
            f"не остаются боковые стенки"
        )

    if PH <= 0 or PZ <= 0:
        raise ValueError("PH и PZ должны быть больше нуля")

    if DZ < 0 or DZ > PZ:
        raise ValueError("DZ должен быть в диапазоне от 0 до PZ")

    holder_min_x = x - holder_x / 2.0
    holder_min_y = y - holder_y / 2.0

    holder = doc.addObject("Part::Box", f"Holder_{index:03d}")
    holder.Length = holder_x
    holder.Width = holder_y
    holder.Height = HZ
    holder.Placement.Base = App.Vector(holder_min_x, holder_min_y, BASE_HEIGHT)

    pocket_z = BASE_HEIGHT + HZ - PZ
    pocket_height = PZ + 0.1
    hole_z = pocket_z + DZ

    pocket = doc.addObject("Part::Box", f"HolderPocketTool_{index:03d}")
    tools = [pocket]

    wall_thickness = (wall_span - PW) / 2.0
    hole_len = wall_thickness + 0.2

    if edge == "LEFT":
        pocket.Length = PH
        pocket.Width = PW
        pocket.Height = pocket_height
        pocket.Placement.Base = App.Vector(
            holder_min_x,
            y - PW / 2.0,
            pocket_z,
        )

        axis_x = holder_min_x + PH / 2.0

        centers = [
            App.Vector(axis_x, y - PW / 2.0 - wall_thickness / 2.0, hole_z),
            App.Vector(axis_x, y + PW / 2.0 + wall_thickness / 2.0, hole_z),
        ]

        direction = App.Vector(0, 1, 0)

    elif edge == "RIGHT":
        pocket.Length = PH
        pocket.Width = PW
        pocket.Height = pocket_height
        pocket.Placement.Base = App.Vector(
            holder_min_x + holder_x - PH,
            y - PW / 2.0,
            pocket_z,
        )

        axis_x = holder_min_x + holder_x - PH / 2.0

        centers = [
            App.Vector(axis_x, y - PW / 2.0 - wall_thickness / 2.0, hole_z),
            App.Vector(axis_x, y + PW / 2.0 + wall_thickness / 2.0, hole_z),
        ]

        direction = App.Vector(0, 1, 0)

    elif edge == "BOTTOM":
        pocket.Length = PW
        pocket.Width = PH
        pocket.Height = pocket_height
        pocket.Placement.Base = App.Vector(
            x - PW / 2.0,
            holder_min_y,
            pocket_z,
        )

        axis_y = holder_min_y + PH / 2.0

        centers = [
            App.Vector(x - PW / 2.0 - wall_thickness / 2.0, axis_y, hole_z),
            App.Vector(x + PW / 2.0 + wall_thickness / 2.0, axis_y, hole_z),
        ]

        direction = App.Vector(1, 0, 0)

    elif edge == "TOP":
        pocket.Length = PW
        pocket.Width = PH
        pocket.Height = pocket_height
        pocket.Placement.Base = App.Vector(
            x - PW / 2.0,
            holder_min_y + holder_y - PH,
            pocket_z,
        )

        axis_y = holder_min_y + holder_y - PH / 2.0

        centers = [
            App.Vector(x - PW / 2.0 - wall_thickness / 2.0, axis_y, hole_z),
            App.Vector(x + PW / 2.0 + wall_thickness / 2.0, axis_y, hole_z),
        ]

        direction = App.Vector(1, 0, 0)

    for side, center in enumerate(centers, start=1):
        tools.append(
            make_wall_hole(
                doc,
                f"HolderWallHoleTool_{index:03d}_{side}",
                center,
                direction,
                hole_len,
            )
        )

    current = holder

    for n, tool in enumerate(tools, start=1):
        cut = doc.addObject("Part::Cut", f"HolderCut_{index:03d}_{n}")
        cut.Base = current
        cut.Tool = tool

        current.ViewObject.Visibility = False
        tool.ViewObject.Visibility = False

        current = cut

    current.Label = f"HolderWithPocketAndWallHoles_{index:03d}"
    return current


# =========================
# ОСНОВНАЯ СБОРКА
# =========================

def build_model():
    doc = App.newDocument("GeneratedPart")

    base = doc.addObject("Part::Box", "Base")
    base.Length = SIZE_X
    base.Width = SIZE_Y
    base.Height = BASE_HEIGHT
    base.Placement.Base = App.Vector(0, 0, 0)

    for i, (x, y, z) in enumerate(read_csv_points(POINTS_CSV_PATH, 3), start=1):
        if z > 0:
            make_cylinder_with_blind_hole(doc, i, x, y, z)

    for i, (x, y) in enumerate(read_csv_points(HOLDERS_CSV_PATH, 2), start=1):
        make_holder(doc, i, x, y)

    doc.recompute()
    doc.saveAs(OUTPUT_PATH)

    Gui.ActiveDocument.ActiveView.fitAll()

    print(f"JSON: {CONFIG_JSON_PATH}")
    print(f"points.csv: {POINTS_CSV_PATH}")
    print(f"holders.csv: {HOLDERS_CSV_PATH}")
    print(f"Готово: {OUTPUT_PATH}")


build_model()
