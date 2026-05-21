import csv
import json
import os

import FreeCAD as App
import FreeCADGui as Gui
import Mesh


# ============================================================
# CONFIG
# ============================================================

CONFIG_JSON_PATH = globals().get("CONFIG_JSON_PATH", r"C:\temp\config.json")
CONFIG_JSON_PATH = os.path.abspath(CONFIG_JSON_PATH)
CONFIG_DIR = os.path.dirname(CONFIG_JSON_PATH)


def resolve_path(path_value):
    path_value = os.path.expandvars(os.path.expanduser(str(path_value)))
    if os.path.isabs(path_value):
        return path_value
    return os.path.abspath(os.path.join(CONFIG_DIR, path_value))


with open(CONFIG_JSON_PATH, "r", encoding="utf-8") as f:
    CFG = json.load(f)


SIZE_X = float(CFG["size_x"])
SIZE_Y = float(CFG["size_y"])

EXTEND_XY = float(CFG.get("extend_xy", 0.0))
TOTAL_HEIGHT = float(CFG.get("total_height", 0.0))

INVERSE = str(CFG.get("inverse", "")).lower().replace(",", "").replace(" ", "")

POINTS_CSV_PATH = resolve_path(CFG["points_csv_path"])
HOLDERS_CSV_PATH = resolve_path(CFG["holders_csv_path"])
OUTPUT_PATH = resolve_path(CFG["output_path"])

OUTPUT_DIR = os.path.dirname(OUTPUT_PATH)
OUTPUT_BASE = os.path.splitext(os.path.basename(OUTPUT_PATH))[0]
STL_PATH = os.path.join(OUTPUT_DIR, OUTPUT_BASE + ".stl")
CP_OUTPUT_PATH = os.path.join(OUTPUT_DIR, OUTPUT_BASE + "_cp.FCStd")
CP_STL_PATH = os.path.join(OUTPUT_DIR, OUTPUT_BASE + "_cp.stl")

BASE_HEIGHT = float(CFG.get("base_height", 4.0))

CYLINDER_DIAMETER = float(CFG["cylinder_diameter"])

HOLE_DEPTH = float(CFG["hole_depth"])
HOLE_BOTTOM_DIAMETER = float(CFG["hole_bottom_diameter"])
HOLE_TOP_DIAMETER = float(CFG["hole_top_diameter"])
HOLE_TOP_HEIGHT = float(CFG["hole_top_height"])
HOLE_CONE_HEIGHT = float(CFG["hole_cone_height"])

HOLDER_CFG = CFG["holder"]

HX = float(HOLDER_CFG["hx"])
HY = float(HOLDER_CFG["hy"])
HZ = float(HOLDER_CFG["hz"])

PW = float(HOLDER_CFG["pw"])
PH = float(HOLDER_CFG["ph"])
PZ = float(HOLDER_CFG["pz"])

DZ = float(HOLDER_CFG["dz"])
DD = float(HOLDER_CFG["dd"])

MUSHROOM_CFG = CFG.get("mushroom", {})

G1H = float(MUSHROOM_CFG.get("g1h", 1.5))
G1D = float(MUSHROOM_CFG.get("g1d", 4.2))
G2B = float(MUSHROOM_CFG.get("g2b", 4.8))
G2T = float(MUSHROOM_CFG.get("g2t", 2.0))
G2H = float(MUSHROOM_CFG.get("g2h", 3.0))

CORNER_HOLES_CFG = CFG.get("corner_holes", {})

FS = float(CORNER_HOLES_CFG.get("fs", 5.0))
FD = float(CORNER_HOLES_CFG.get("fd", 5.0))

COUNTERPART_CFG = CFG.get("counterpart", {})

COUNTERPART_HEIGHT = float(COUNTERPART_CFG.get("height", 3.0))
COUNTERPART_STANDS_HEIGHT = float(COUNTERPART_CFG.get("stands_height", 8.0))
COUNTERPART_STANDS_THICKNESS = float(COUNTERPART_CFG.get("stands_thickness", 2.0))
COUNTERPART_STANDS_LENGTH = float(COUNTERPART_CFG.get("stands_length", 15.0))
COUNTERPART_STANDS_POS_THICKNESS = float(
    COUNTERPART_CFG.get("stands_pos_thickness", 1.0)
)


# ============================================================
# UTILS
# ============================================================

def normalized(v):
    v = App.Vector(v)
    v.normalize()
    return v


def apply_inverse(x, y):
    if "x" in INVERSE:
        x = SIZE_X - x
    if "y" in INVERSE:
        y = SIZE_Y - y
    return x, y


def read_csv_points(csv_path, expected_cols, apply_inv=True):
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

            if apply_inv and expected_cols >= 2:
                values[0], values[1] = apply_inverse(values[0], values[1])

            points.append(tuple(values))

    return points


def nearest_base_edge(x, y):
    # Важно: edge вычисляется относительно исходной базы,
    # а не расширенной EXTEND_XY-базы.
    distances = {
        "LEFT": x,
        "RIGHT": SIZE_X - x,
        "BOTTOM": y,
        "TOP": SIZE_Y - y,
    }
    return min(distances, key=distances.get)


# ============================================================
# FREECAD API HELPERS
# ============================================================

def add_box(doc, name, length, width, height, x, y, z):
    """
    Создаёт параметрический FreeCAD Box.

    FreeCAD API:
    - doc.addObject("Part::Box", name) добавляет объект в TreeView.
    - Length/Width/Height задаются в миллиметрах.
    - Placement.Base задаёт левый-нижний-нижний угол параллелепипеда.
    """
    obj = doc.addObject("Part::Box", name)
    obj.Length = length
    obj.Width = width
    obj.Height = height
    obj.Placement.Base = App.Vector(x, y, z)
    return obj


def add_cylinder(doc, name, radius, height, x, y, z):
    """
    Создаёт параметрический цилиндр с осью по Z.

    FreeCAD API:
    - Part::Cylinder по умолчанию ориентирован вдоль локальной оси Z.
    - Placement.Base задаёт центр нижнего основания цилиндра.
    """
    obj = doc.addObject("Part::Cylinder", name)
    obj.Radius = radius
    obj.Height = height
    obj.Placement.Base = App.Vector(x, y, z)
    return obj


def cut_sequence(doc, base_obj, tools, name_prefix):
    """
    Последовательно вычитает tools из base_obj.

    FreeCAD API:
    - Part::Cut — булева операция разности.
    - Cut.Base — исходное тело.
    - Cut.Tool — вычитаемое тело.
    - Старые промежуточные объекты скрываются через ViewObject.Visibility,
      чтобы в модели был виден только последний результат, но TreeView
      сохранял историю построения.
    """
    current = base_obj

    for n, tool in enumerate(tools, start=1):
        cut = doc.addObject("Part::Cut", f"{name_prefix}_{n:03d}")
        cut.Base = current
        cut.Tool = tool

        current.ViewObject.Visibility = False
        tool.ViewObject.Visibility = False

        current = cut

    return current


def export_visible_as_stl(doc, fcstd_path, stl_path, compound_name):
    """
    Сохраняет FCStd и экспортирует видимую геометрию в STL.

    FreeCAD API:
    - doc.recompute() пересчитывает дерево зависимостей после всех операций.
    - Part::Compound объединяет ссылки на видимые тела для единого STL.
    - Mesh.export экспортирует выбранные объекты в mesh-формат STL.
    - doc.saveAs сохраняет весь документ с историей операций.
    """
    doc.recompute()

    visible_shapes = [
        obj for obj in doc.Objects
        if hasattr(obj, "Shape")
        and hasattr(obj, "ViewObject")
        and obj.ViewObject.Visibility
    ]

    compound = doc.addObject("Part::Compound", compound_name)
    compound.Links = visible_shapes

    doc.recompute()
    doc.saveAs(fcstd_path)
    Mesh.export([compound], stl_path)


# ============================================================
# BASE
# ============================================================

def make_base_with_corner_holes(doc, name, plate_height):
    base_min_x = -EXTEND_XY
    base_min_y = -EXTEND_XY
    base_max_x = SIZE_X + EXTEND_XY
    base_max_y = SIZE_Y + EXTEND_XY

    base = add_box(
        doc,
        name,
        SIZE_X + 2 * EXTEND_XY,
        SIZE_Y + 2 * EXTEND_XY,
        plate_height,
        base_min_x,
        base_min_y,
        0,
    )

    hole_centers = [
        (base_min_x + FS, base_min_y + FS),
        (base_max_x - FS, base_min_y + FS),
        (base_min_x + FS, base_max_y - FS),
        (base_max_x - FS, base_max_y - FS),
    ]

    tools = []

    for i, (x, y) in enumerate(hole_centers, start=1):
        h = add_cylinder(
            doc,
            f"{name}CornerHoleTool_{i:03d}",
            FD / 2.0,
            plate_height + 0.2,
            x,
            y,
            -0.1,
        )
        tools.append(h)

    result = cut_sequence(doc, base, tools, f"{name}CornerCut")
    result.Label = name + "WithCornerHoles"
    return result


# ============================================================
# TUBES / CYLINDERS
# ============================================================

def make_hole_tool_cylinder(doc, name, x, y, z, radius, height):
    tool = add_cylinder(doc, name, radius, height, x, y, z)
    tool.ViewObject.Visibility = False
    return tool


def make_hole_tool_cone(doc, name, x, y, z, bottom_radius, top_radius, height):
    """
    Создаёт усечённый конус для вычитания.

    FreeCAD API:
    - Part::Cone задаётся Radius1, Radius2 и Height.
    - Radius1 — радиус нижнего основания, Radius2 — верхнего.
    """
    tool = doc.addObject("Part::Cone", name)
    tool.Radius1 = bottom_radius
    tool.Radius2 = top_radius
    tool.Height = height
    tool.Placement.Base = App.Vector(x, y, z)
    tool.ViewObject.Visibility = False
    return tool


def make_cylinder_with_blind_hole(doc, index, x, y, raw_z):
    z = TOTAL_HEIGHT - raw_z if TOTAL_HEIGHT > 0 else raw_z

    if z <= 0:
        return None

    outer_radius = CYLINDER_DIAMETER / 2.0
    bottom_radius = HOLE_BOTTOM_DIAMETER / 2.0
    top_radius = HOLE_TOP_DIAMETER / 2.0

    if bottom_radius >= outer_radius or top_radius >= outer_radius:
        raise ValueError("Диаметры отверстия должны быть меньше cylinder_diameter")

    actual_depth = min(HOLE_DEPTH, z)

    top_height = min(HOLE_TOP_HEIGHT, actual_depth)
    remaining = actual_depth - top_height

    cone_height = min(HOLE_CONE_HEIGHT, remaining)
    bottom_height = remaining - cone_height

    cyl = add_cylinder(
        doc,
        f"Cylinder_{index:03d}",
        outer_radius,
        z,
        x,
        y,
        BASE_HEIGHT,
    )

    tools = []

    hole_bottom_z = BASE_HEIGHT + z - actual_depth
    current_z = hole_bottom_z

    if bottom_height > 0:
        tools.append(
            make_hole_tool_cylinder(
                doc,
                f"BlindHoleBottomTool_{index:03d}",
                x,
                y,
                current_z - 0.05,
                bottom_radius,
                bottom_height + 0.1,
            )
        )
        current_z += bottom_height

    if cone_height > 0:
        tools.append(
            make_hole_tool_cone(
                doc,
                f"BlindHoleConeTool_{index:03d}",
                x,
                y,
                current_z,
                bottom_radius,
                top_radius,
                cone_height,
            )
        )
        current_z += cone_height

    if top_height > 0:
        tools.append(
            make_hole_tool_cylinder(
                doc,
                f"BlindHoleTopTool_{index:03d}",
                x,
                y,
                current_z,
                top_radius,
                top_height + 0.1,
            )
        )

    current = cut_sequence(doc, cyl, tools, f"CylinderHoleCut_{index:03d}")

    # Грибок на дне глухого отверстия.
    stem = add_cylinder(
        doc,
        f"MushroomStem_{index:03d}",
        G1D / 2.0,
        G1H,
        x,
        y,
        hole_bottom_z,
    )

    cap = doc.addObject("Part::Cone", f"MushroomCap_{index:03d}")
    cap.Radius1 = G2B / 2.0
    cap.Radius2 = G2T / 2.0
    cap.Height = G2H
    cap.Placement.Base = App.Vector(x, y, hole_bottom_z + G1H)

    # Part::Fuse объединяет тела без потери истории построения.
    fuse1 = doc.addObject("Part::Fuse", f"CylinderWithStem_{index:03d}")
    fuse1.Base = current
    fuse1.Tool = stem

    fuse2 = doc.addObject("Part::Fuse", f"CylinderWithMushroom_{index:03d}")
    fuse2.Base = fuse1
    fuse2.Tool = cap

    current.ViewObject.Visibility = False
    stem.ViewObject.Visibility = False
    cap.ViewObject.Visibility = False
    fuse1.ViewObject.Visibility = False

    fuse2.Label = f"CylinderWithSteppedBlindHoleAndMushroom_{index:03d}"
    return fuse2


# ============================================================
# HOLDERS
# ============================================================

def make_wall_hole(doc, name, center, direction, length):
    """
    Создаёт горизонтальный цилиндр-резак для отверстия в стенке holder-а.

    FreeCAD API:
    - Цилиндр изначально направлен вдоль Z.
    - App.Rotation(App.Vector(0,0,1), direction) поворачивает локальную
      Z-ось цилиндра в нужный вектор direction.
    """
    direction = normalized(direction)
    base = center - direction.multiply(length / 2.0)

    hole = add_cylinder(doc, name, DD / 2.0, length, base.x, base.y, base.z)
    hole.Placement.Rotation = App.Rotation(App.Vector(0, 0, 1), direction)
    hole.ViewObject.Visibility = False

    return hole


def make_holder(doc, index, input_x, input_y):
    edge = nearest_base_edge(input_x, input_y)

    holder_z = BASE_HEIGHT + HZ

    # HX — вдоль края базы, HY — наружу от края базы.
    if edge in ("LEFT", "RIGHT"):
        holder_x = HY
        holder_y = HX
        wall_span = holder_y
    else:
        holder_x = HX
        holder_y = HY
        wall_span = holder_x

    if PW >= wall_span:
        raise ValueError(f"PW слишком большой для Holder_{index:03d}")

    if PH <= 0 or PZ <= 0:
        raise ValueError("PH и PZ должны быть больше нуля")

    if DZ < 0 or DZ > PZ:
        raise ValueError("DZ должен быть в диапазоне от 0 до PZ")

    if PZ > holder_z:
        raise ValueError("PZ больше полной высоты holder-а")

    if edge == "LEFT":
        holder_min_x = -holder_x
        holder_min_y = input_y - holder_y / 2.0
    elif edge == "RIGHT":
        holder_min_x = SIZE_X
        holder_min_y = input_y - holder_y / 2.0
    elif edge == "BOTTOM":
        holder_min_x = input_x - holder_x / 2.0
        holder_min_y = -holder_y
    elif edge == "TOP":
        holder_min_x = input_x - holder_x / 2.0
        holder_min_y = SIZE_Y

    holder = add_box(
        doc,
        f"Holder_{index:03d}",
        holder_x,
        holder_y,
        holder_z,
        holder_min_x,
        holder_min_y,
        0,
    )

    pocket_z = holder_z - PZ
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
        pocket.Placement.Base = App.Vector(-holder_x, input_y - PW / 2.0, pocket_z)

        axis_x = -holder_x + PH / 2.0
        centers = [
            App.Vector(axis_x, input_y - PW / 2.0 - wall_thickness / 2.0, hole_z),
            App.Vector(axis_x, input_y + PW / 2.0 + wall_thickness / 2.0, hole_z),
        ]
        direction = App.Vector(0, 1, 0)

    elif edge == "RIGHT":
        pocket.Length = PH
        pocket.Width = PW
        pocket.Height = pocket_height
        pocket.Placement.Base = App.Vector(
            SIZE_X + holder_x - PH,
            input_y - PW / 2.0,
            pocket_z,
        )

        axis_x = SIZE_X + holder_x - PH / 2.0
        centers = [
            App.Vector(axis_x, input_y - PW / 2.0 - wall_thickness / 2.0, hole_z),
            App.Vector(axis_x, input_y + PW / 2.0 + wall_thickness / 2.0, hole_z),
        ]
        direction = App.Vector(0, 1, 0)

    elif edge == "BOTTOM":
        pocket.Length = PW
        pocket.Width = PH
        pocket.Height = pocket_height
        pocket.Placement.Base = App.Vector(input_x - PW / 2.0, -holder_y, pocket_z)

        axis_y = -holder_y + PH / 2.0
        centers = [
            App.Vector(input_x - PW / 2.0 - wall_thickness / 2.0, axis_y, hole_z),
            App.Vector(input_x + PW / 2.0 + wall_thickness / 2.0, axis_y, hole_z),
        ]
        direction = App.Vector(1, 0, 0)

    elif edge == "TOP":
        pocket.Length = PW
        pocket.Width = PH
        pocket.Height = pocket_height
        pocket.Placement.Base = App.Vector(
            input_x - PW / 2.0,
            SIZE_Y + holder_y - PH,
            pocket_z,
        )

        axis_y = SIZE_Y + holder_y - PH / 2.0
        centers = [
            App.Vector(input_x - PW / 2.0 - wall_thickness / 2.0, axis_y, hole_z),
            App.Vector(input_x + PW / 2.0 + wall_thickness / 2.0, axis_y, hole_z),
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

    current = cut_sequence(doc, holder, tools, f"HolderCut_{index:03d}")
    current.Label = f"HolderOutsideWithPocketAndWallHoles_{index:03d}"
    return current


# ============================================================
# COUNTERPART
# ============================================================

def make_counterpart_corner_stands(doc):
    z0 = COUNTERPART_HEIGHT
    h = COUNTERPART_STANDS_HEIGHT
    t = COUNTERPART_STANDS_THICKNESS
    l = COUNTERPART_STANDS_LENGTH
    half_t = t / 2.0

    # Плата-резак: вычитает из уголков место под плату толщиной
    # COUNTERPART_STANDS_POS_THICKNESS. Верх вычитания совпадает
    # с верхом уголков.
    slot_z = (
        COUNTERPART_HEIGHT
        + COUNTERPART_STANDS_HEIGHT
        - COUNTERPART_STANDS_POS_THICKNESS
    )

    slot = add_box(
        doc,
        "CounterpartPositioningBoardTool",
        SIZE_X,
        SIZE_Y,
        COUNTERPART_STANDS_POS_THICKNESS + 0.1,
        0,
        0,
        slot_z,
    )

    # Контур исходной базы проходит по середине толщины стенок уголков.
    corners = [
        # bottom-left
        [
            (0, -half_t, l, t),
            (-half_t, 0, t, l),
        ],

        # bottom-right
        [
            (SIZE_X - l, -half_t, l, t),
            (SIZE_X - half_t, 0, t, l),
        ],

        # top-left
        [
            (0, SIZE_Y - half_t, l, t),
            (-half_t, SIZE_Y - l, t, l),
        ],

        # top-right
        [
            (SIZE_X - l, SIZE_Y - half_t, l, t),
            (SIZE_X - half_t, SIZE_Y - l, t, l),
        ],
    ]

    for ci, legs in enumerate(corners, start=1):
        leg_objs = []

        for li, (x, y, lx, ly) in enumerate(legs, start=1):
            leg_objs.append(
                add_box(
                    doc,
                    f"CounterpartCornerStand_{ci:03d}_{li:03d}",
                    lx,
                    ly,
                    h,
                    x,
                    y,
                    z0,
                )
            )

        fuse = doc.addObject("Part::Fuse", f"CounterpartCornerStandFuse_{ci:03d}")
        fuse.Base = leg_objs[0]
        fuse.Tool = leg_objs[1]

        cut = doc.addObject("Part::Cut", f"CounterpartCornerStandWithSlot_{ci:03d}")
        cut.Base = fuse
        cut.Tool = slot

        leg_objs[0].ViewObject.Visibility = False
        leg_objs[1].ViewObject.Visibility = False
        fuse.ViewObject.Visibility = False

        cut.Label = f"CounterpartCornerStandWithBoardSlot_{ci:03d}"

    slot.ViewObject.Visibility = False


# ============================================================
# BUILD
# ============================================================

def build_main_model():
    # FreeCAD API: App.newDocument создаёт отдельный документ/чертёж.
    doc = App.newDocument("GeneratedPart")

    make_base_with_corner_holes(doc, "Base", BASE_HEIGHT)

    for i, (x, y, z) in enumerate(read_csv_points(POINTS_CSV_PATH, 3), start=1):
        make_cylinder_with_blind_hole(doc, i, x, y, z)

    for i, (x, y) in enumerate(read_csv_points(HOLDERS_CSV_PATH, 2), start=1):
        make_holder(doc, i, x, y)

    export_visible_as_stl(doc, OUTPUT_PATH, STL_PATH, "ExportCompound")

    # FreeCAD GUI API: подогнать вид под всю модель.
    Gui.ActiveDocument.ActiveView.fitAll()

    print(f"Main FCStd: {OUTPUT_PATH}")
    print(f"Main STL: {STL_PATH}")


def build_counterpart_model():
    doc = App.newDocument("GeneratedPart_CP")

    make_base_with_corner_holes(doc, "CounterpartBase", COUNTERPART_HEIGHT)
    make_counterpart_corner_stands(doc)

    export_visible_as_stl(doc, CP_OUTPUT_PATH, CP_STL_PATH, "CounterpartExportCompound")

    Gui.ActiveDocument.ActiveView.fitAll()

    print(f"Counterpart FCStd: {CP_OUTPUT_PATH}")
    print(f"Counterpart STL: {CP_STL_PATH}")


build_main_model()
build_counterpart_model()
