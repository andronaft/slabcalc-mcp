"""SlabCalc MCP: concrete, rebar and tape-measure math as a read-only MCP server (Python MCP SDK 2.x).

    pip install -r requirements.txt && python server.py      # http://127.0.0.1:8000/mcp
    python server.py --stdio                                 # for Claude Desktop, Cursor and other local clients
The Dre Dev MCP host imports this package next to the other apps' servers and mounts build_app() at /slabcalc.

Pure arithmetic on the user's numbers: nothing is stored, nothing is logged with the inputs, nothing is sent anywhere.
"""
import math
import os
import sys
from typing import Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from . import core as c
from .links import AppLinks, WEBSITE_URL, app_links

MAX_LONG = 5000  # ft or m: far above any slab, footing or wall, low enough that no call can strain the server
MAX_SHORT = 1000  # in or cm
MAX_COUNT = 10000
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


def _ro(title: str) -> ToolAnnotations:
    """READ_ONLY with the tool's title: directories (Claude's) read annotations.title."""
    return READ_ONLY.model_copy(update={"title": title})
CAVEAT = ("Estimates for ordering, not an engineered design: the ready-mix plant, your engineer and the local code "
          "decide the mix, thickness, reinforcement and joints.")

Units = Literal["imperial", "metric"]
UNITS_FIELD = Field("imperial", description="imperial: lengths in feet, thickness/diameters in inches, yd³ and lb "
                                            "bags; metric: lengths in metres, thickness/diameters in cm, m³ and kg "
                                            "bags")

server = MCPServer(
    name="slabcalc",
    title="SlabCalc: Concrete Slab, Bag and Rebar Calculator",
    version="0.1.0",
    website_url=WEBSITE_URL,
    instructions=(
        "Concrete takeoff math from the SlabCalc app: cubic yards or cubic metres of concrete for slabs (with a "
        "thickened edge), footings, pads, columns, post holes, walls and stairs, the ready-mix order rounded up to "
        "the ¼ yd³ / 0.25 m³ step, and how many 80, 60, 40 lb or 25, 30 kg bags of mix; the rebar grid for a slab "
        "(bars each way, sticks to buy, laps, weight, cut list); and a feet-inch-fraction tape calculator. Ask the "
        "user for a missing size rather than assuming one, and check whether the thickness is in inches or cm. "
        "Give the order or bag count first, with the unit and the waste % used. These are estimates for ordering; "
        "the plant, an engineer and the local code decide the mix, reinforcement and joints."
    ),
)


class BagCount(BaseModel):
    bag: str
    yield_per_bag: float
    yield_unit: str = Field(description="ft³ (imperial) or L (metric), as printed on the bag")
    bags: int = Field(description="Bags to buy, rounded up")
    total_weight: float
    weight_unit: str
    own_bag: bool = False


class PourEstimate(BaseModel):
    units: str
    answer: str = Field(description="The line to tell the plant or the helper")
    volume: float = Field(description="Concrete needed with the extra, in volume_unit")
    volume_unit: str = Field(description="yd³ (imperial) or m³ (metric)")
    volume_before_extra: float
    volume_ft3: float
    volume_m3: float
    extra_percent: float
    ready_mix_order: float = Field(description="volume rounded up to the ¼ yd³ / 0.25 m³ step plants load in")
    small_pour: bool = Field(description="Under 1 yd³ (0.76 m³): mix from bags, a truck would be a short load")
    bags: list[BagCount]
    mixer_batches: int = Field(description="Batches of the first bag size at 2 bags a batch (an assumption)")
    details: dict[str, float | int | str] = Field(default_factory=dict)
    warnings: list[str]
    method: str
    caveat: str = CAVEAT
    more: AppLinks


def _own_bag(units: Units, weight: float | None, yld: float | None) -> tuple[float, float] | None:
    if weight is None and yld is None:
        return None
    if weight is None or yld is None:
        raise ToolError("Give both own_bag_weight and own_bag_yield (from the bag's label), or neither.")
    metric = units == "metric"
    return (weight / c.KG_PER_LB if metric else weight, yld / 1000 / c.M3_PER_FT3 if metric else yld)


def _estimate(units: Units, ft3: float, extra: float, own: tuple[float, float] | None, method: str, tool: str,
              warnings: list[str] | None = None, details: dict | None = None) -> PourEstimate:
    metric = units == "metric"
    if not ft3 > 0:
        raise ToolError("The sizes give no volume: check that every size is above zero (and a post fits its hole).")
    total = c.with_extra(ft3, extra)
    unit = "m³" if metric else "yd³"
    order = c.order_rounded(total, metric)
    vol = c.volume_display(total, metric)
    small = c.is_small_pour(total)
    bags = []
    for i, b in enumerate(c.bag_sizes(metric, own)):
        n = b.bags_for(total)
        bags.append(BagCount(
            bag=b.label,
            yield_per_bag=round(b.yield_ft3 * c.M3_PER_FT3 * 1000, 1) if metric else round(b.yield_ft3, 3),
            yield_unit="L" if metric else "ft³",
            bags=n,
            total_weight=round(n * b.weight_lb * (c.KG_PER_LB if metric else 1)),
            weight_unit="kg" if metric else "lb",
            own_bag=own is not None and i == 0,
        ))
    first = bags[0]
    if small:
        answer = (f"{first.bags} × {first.bag} bags of concrete mix ({vol:g} {unit} with {extra:g} % extra); "
                  f"as ready-mix it would be {order:g} {unit}, a short load.")
    else:
        answer = (f"Order {order:g} {unit} of ready-mix ({vol:g} {unit} needed with {extra:g} % extra), "
                  f"or {first.bags} × {first.bag} bags.")
    return PourEstimate(
        units=units, answer=answer, volume=vol, volume_unit=unit,
        volume_before_extra=c.volume_display(ft3, metric),
        volume_ft3=round(total, 2), volume_m3=round(total * c.M3_PER_FT3, 3), extra_percent=extra,
        ready_mix_order=order, small_pour=small, bags=bags, mixer_batches=c.mixer_batches(first.bags),
        details=details or {}, warnings=warnings or [],
        method=method + (" Ready-mix rounds up to ¼ yd³ (0.25 m³). Bags: Quikrete 1101 yields 0.60 / 0.45 / 0.30 ft³ "
                         "per 80 / 60 / 40 lb bag (45 × 80 lb = 1 yd³); SAKRET 25 kg 11.5 L, SAKRETE 30 kg 14 L; "
                         "bag counts rounded up."),
        more=app_links(tool),
    )


def _thickness_warning(t_ft: float, metric: bool, name: str) -> list[str]:
    if t_ft < c.THIN_FT or t_ft > c.THICK_FT:
        unit = "cm" if metric else "inches"
        return [f"A {name} under 2 in (5 cm) or over 3 ft (90 cm) is usually a size typed in the wrong unit: "
                f"this one is read in {unit}."]
    return []


EXTRA_FIELD = Field(10, ge=0, le=100, allow_inf_nan=False,
                    description="Extra for waste, spillage and uneven subgrade, % (the app's default 10; 5 for walls)")
OWN_W = Field(None, gt=0, le=200, allow_inf_nan=False, description="Your own bag's weight, lb or kg (optional)")
OWN_Y = Field(None, gt=0, le=200, allow_inf_nan=False,
              description="Your own bag's yield from its label, ft³ (imperial) or litres (metric)")


class Rect(BaseModel):
    length: float = Field(gt=0, le=MAX_LONG, allow_inf_nan=False, description="ft or m")
    width: float = Field(gt=0, le=MAX_LONG, allow_inf_nan=False, description="ft or m")


@server.tool(title="Concrete for a slab: yards, order and bags", annotations=_ro("Concrete for a slab: yards, order and bags"))
def estimate_concrete_slab(
    thickness_in_or_cm: float = Field(gt=0, le=MAX_SHORT, allow_inf_nan=False,
                                      description="Slab thickness: inches (imperial) or cm (metric); 4 in / 10 cm "
                                                  "is the usual patio, walk or car driveway"),
    shape: Literal["rectangle", "round", "area"] = Field("rectangle", description="rectangle (one, or up to 6 for "
                                                         "an L or T shape), round, or a known area"),
    rectangles_ft_or_m: list[Rect] | None = Field(None, min_length=1, max_length=6,
                                                  description="For shape=rectangle: length × width of each part"),
    diameter_ft_or_m: float | None = Field(None, gt=0, le=MAX_LONG, allow_inf_nan=False,
                                           description="For shape=round"),
    area_ft2_or_m2: float | None = Field(None, gt=0, le=1e7, allow_inf_nan=False, description="For shape=area"),
    thickened_edge: bool = Field(False, description="A turned-down edge (garage, shed) cast with the slab; one "
                                                    "rectangle or round only"),
    edge_width_in_or_cm: float | None = Field(None, gt=0, le=MAX_SHORT, allow_inf_nan=False,
                                              description="Edge band width (default 12 in / 30 cm)"),
    edge_depth_in_or_cm: float | None = Field(None, gt=0, le=MAX_SHORT, allow_inf_nan=False,
                                              description="Edge depth from the top of the slab (default 12 in / "
                                                          "30 cm, the least the house code allows for a footing)"),
    extra_percent: float = EXTRA_FIELD,
    units: Units = UNITS_FIELD,
    own_bag_weight: float | None = OWN_W,
    own_bag_yield: float | None = OWN_Y,
) -> PourEstimate:
    """Concrete slab calculator: cubic yards (or m³) of concrete for a slab, patio, driveway, sidewalk or shed base
    from length × width × thickness (L or T shapes as several rectangles, round slabs, or a known area), with an
    optional thickened edge, plus waste %. Gives the ready-mix order rounded up to ¼ yd³ (0.25 m³), the number of
    80, 60, 40 lb (Quikrete 1101: 0.60, 0.45, 0.30 ft³) or 25, 30 kg bags of mix, their weight and mixer batches, and
    how much more a slab ½ in (1 cm) thicker than planned takes. 10 × 10 ft at 4 in = 1.23 yd³; 1 yd³ = 45 × 80 lb."""
    metric = units == "metric"
    t = c.short_to_ft(thickness_in_or_cm, metric)
    rects = rectangles_ft_or_m or []
    if shape == "rectangle" and not rects:
        raise ToolError("shape=rectangle needs rectangles_ft_or_m: [{length, width}].")
    if shape == "round" and diameter_ft_or_m is None:
        raise ToolError("shape=round needs diameter_ft_or_m.")
    if shape == "area" and area_ft2_or_m2 is None:
        raise ToolError("shape=area needs area_ft2_or_m2.")
    if thickened_edge and not ((shape == "rectangle" and len(rects) == 1) or shape == "round"):
        raise ToolError("A thickened edge fits one rectangle or a round slab only.")
    d = c.long_to_ft(diameter_ft_or_m or 0, metric)
    band = c.short_to_ft(edge_width_in_or_cm or (30 if metric else 12), metric)
    depth = c.short_to_ft(edge_depth_in_or_cm or (30 if metric else 12), metric)

    if shape == "round":
        area = math.pi * d * d / 4
    elif shape == "area":
        area = c.area_to_ft2(area_ft2_or_m2, metric)
    else:
        area = sum(c.box(c.long_to_ft(r.length, metric), c.long_to_ft(r.width, metric), 1) for r in rects)

    def edge_at(th: float) -> float:
        if not thickened_edge:
            return 0.0
        if shape == "round":
            return c.edge_round(d, band, depth, th)
        r = rects[0]
        return c.edge_rect(c.long_to_ft(r.length, metric), c.long_to_ft(r.width, metric), band, depth, th)

    def ft3_at(th: float) -> float:
        return edge_at(th) + c.box(area, 1, th)

    own = _own_bag(units, own_bag_weight, own_bag_yield)
    warnings = _thickness_warning(t, metric, "slab thickness")
    if thickened_edge and not depth > t:
        warnings.append("The edge depth is not deeper than the slab, so the edge adds nothing.")
    ft3 = ft3_at(t)
    step = c.thicker_step_ft(metric)
    now, thicker = c.with_extra(ft3, extra_percent), c.with_extra(ft3_at(t + step), extra_percent)
    first = c.bag_sizes(metric, own)[0]
    details = {
        "area_ft2" if not metric else "area_m2": round(area * c.M2_PER_FT2, 2) if metric else round(area, 1),
        "thicker_by": "1 cm" if metric else "½ in",
        "thicker_needs_more": c.volume_display(max(0.0, thicker - now), metric),
        "thicker_order": c.order_rounded(thicker, metric),
        "thicker_bags": first.bags_for(thicker),
    }
    if thickened_edge:
        details["thickened_edge_volume"] = c.volume_display(c.with_extra(edge_at(t), extra_percent), metric)
    return _estimate(units, ft3, extra_percent, own,
                     "Volume = area × thickness (+ the thickened edge band × its depth below the slab, corners "
                     "once) × (1 + extra %).", "slab", warnings, details)


@server.tool(title="Concrete for footings, columns, post holes or a wall", annotations=_ro("Concrete for footings, columns, post holes or a wall"))
def estimate_concrete_footing_column_post(
    kind: Literal["footing", "footing_pads", "round_column", "square_column", "post_holes", "wall"] = Field(
        description="footing: a continuous strip footing; footing_pads: square pads; round_column: Sonotube / "
                    "form tube or pier; square_column; post_holes: fence or deck posts set in concrete; wall"),
    count: int = Field(1, ge=1, le=MAX_COUNT, description="Pads, columns or holes"),
    length_ft_or_m: float | None = Field(None, gt=0, le=MAX_LONG, allow_inf_nan=False,
                                         description="footing and wall length"),
    height_ft_or_m: float | None = Field(None, gt=0, le=MAX_LONG, allow_inf_nan=False,
                                         description="column height, wall height"),
    width_in_or_cm: float | None = Field(None, gt=0, le=MAX_SHORT, allow_inf_nan=False,
                                         description="footing width, wall thickness, pad or square column side"),
    depth_in_or_cm: float | None = Field(None, gt=0, le=MAX_SHORT, allow_inf_nan=False,
                                         description="footing or pad depth, post hole depth"),
    diameter_in_or_cm: float | None = Field(None, gt=0, le=MAX_SHORT, allow_inf_nan=False,
                                            description="round column (tube) or post hole diameter"),
    post_shape: Literal["square", "round", "none"] = Field("square", description="post_holes: the post set in "
                                                           "the hole; none for piers and deck footings"),
    post_size_in_or_cm: float | None = Field(None, gt=0, le=MAX_SHORT, allow_inf_nan=False,
                                             description="post_holes: actual post width, default 3.5 in (a 4×4; "
                                                         "5.5 for a 6×6) or 9 cm"),
    concrete_under_post_in_or_cm: float | None = Field(None, ge=0, le=MAX_SHORT, allow_inf_nan=False,
                                                       description="post_holes: concrete below the post, default "
                                                                   "6 in (15 cm) by Quikrete's method"),
    extra_percent: float = EXTRA_FIELD,
    units: Units = UNITS_FIELD,
    own_bag_weight: float | None = OWN_W,
    own_bag_yield: float | None = OWN_Y,
) -> PourEstimate:
    """Concrete for footings, pads, round columns (Sonotube form tubes), square columns, fence or deck post holes and
    cast-in-place walls: volume in cubic yards (or m³) with waste %, the ready-mix order rounded up to ¼ yd³, and bags
    of 80, 60, 40 lb or 25, 30 kg mix. Post holes follow Quikrete's method: the hole is filled around the post, with
    6 in of concrete under it, so the post displaces concrete only above that base; the answer also gives bags per
    hole. Walls also give the 4×8 plywood sheets for both faces. Round tube 12 in × 4 ft = 3.14 ft³."""
    metric = units == "metric"
    L = c.long_to_ft(length_ft_or_m or 0, metric)
    H = c.long_to_ft(height_ft_or_m or 0, metric)
    W = c.short_to_ft(width_in_or_cm or 0, metric)
    D = c.short_to_ft(depth_in_or_cm or 0, metric)
    dia = c.short_to_ft(diameter_in_or_cm or 0, metric)
    need = {
        "footing": ("length_ft_or_m", "width_in_or_cm", "depth_in_or_cm"),
        "footing_pads": ("width_in_or_cm", "depth_in_or_cm"),
        "round_column": ("diameter_in_or_cm", "height_ft_or_m"),
        "square_column": ("width_in_or_cm", "height_ft_or_m"),
        "post_holes": ("diameter_in_or_cm", "depth_in_or_cm"),
        "wall": ("length_ft_or_m", "height_ft_or_m", "width_in_or_cm"),
    }[kind]
    given = {"length_ft_or_m": length_ft_or_m, "height_ft_or_m": height_ft_or_m, "width_in_or_cm": width_in_or_cm,
             "depth_in_or_cm": depth_in_or_cm, "diameter_in_or_cm": diameter_in_or_cm}
    missing = [k for k in need if given[k] is None]
    if missing:
        raise ToolError(f"kind={kind} needs " + ", ".join(missing) + ".")
    own = _own_bag(units, own_bag_weight, own_bag_yield)
    warnings, details = [], {}
    if kind == "footing":
        ft3 = c.box(L, W, D)
        warnings += _thickness_warning(D, metric, "footing depth")
        method = "Volume = length × width × depth × (1 + extra %)."
    elif kind == "footing_pads":
        ft3 = c.box(W, W, D) * count
        method = "Volume = side × side × depth × pads × (1 + extra %)."
    elif kind == "round_column":
        ft3 = c.cylinder(dia, H) * count
        method = "Volume = π × diameter² ÷ 4 × height × columns × (1 + extra %)."
    elif kind == "square_column":
        ft3 = c.box(W, W, H) * count
        method = "Volume = side × side × height × columns × (1 + extra %)."
    elif kind == "wall":
        ft3 = c.box(L, H, W)
        warnings += _thickness_warning(W, metric, "wall thickness")
        long_side, short_side = (8, 4)
        per_face = min(c.ceil_count(L / long_side) * c.ceil_count(H / short_side),
                       c.ceil_count(L / short_side) * c.ceil_count(H / long_side))
        details["plywood_sheets_4x8_both_faces"] = 2 * per_face
        details["form_area_ft2" if not metric else "form_area_m2"] = (
            round(2 * L * H * c.M2_PER_FT2, 2) if metric else round(2 * L * H, 1))
        method = ("Volume = length × height × thickness × (1 + extra %). Form plywood: both faces in 4×8 ft "
                  "(1.22 × 2.44 m) sheets laid whichever way needs fewer; studs, walers and ties not counted (APA "
                  "Concrete Forming guide).")
    else:
        post = c.short_to_ft(post_size_in_or_cm or (9 if metric else 3.5), metric)
        area = {"square": post * post, "round": math.pi * post * post / 4, "none": 0.0}[post_shape]
        fits = {"square": post * math.sqrt(2) < dia, "round": post < dia, "none": True}[post_shape]
        if not fits:
            raise ToolError("The post does not fit the hole (a square post fits by its diagonal): make the hole "
                            "wider. Quikrete suggests a hole about 3 × the post width.")
        under = concrete_under_post_in_or_cm
        base = 0 if post_shape == "none" else c.short_to_ft(15 if metric and under is None else 6 if under is None
                                                            else under, metric)
        ft3 = c.post_holes(count, dia, D, area, base)
        per_hole = c.with_extra(ft3, extra_percent) / count
        first = c.bag_sizes(metric, own)[0]
        details["per_hole_volume_ft3" if not metric else "per_hole_volume_liters"] = (
            round(per_hole * c.M3_PER_FT3 * 1000, 1) if metric else round(per_hole, 3))
        details["bags_per_hole"] = round(per_hole / first.yield_ft3, 1)
        details["bags_per_hole_to_buy"] = c.ceil_count(per_hole / first.yield_ft3)
        details["bag_for_per_hole"] = first.label
        method = ("Quikrete 1101 method for setting posts: hole filled around the post, concrete base under it; "
                  "volume = holes × (π × hole² ÷ 4 × depth − post area × (depth − base)) × (1 + extra %).")
    return _estimate(units, ft3, extra_percent, own, method, kind, warnings, details)


@server.tool(title="Concrete for steps (stairs on grade)", annotations=_ro("Concrete for steps (stairs on grade)"))
def estimate_concrete_stairs(
    steps: int = Field(ge=1, le=100, description="Number of risers"),
    rise_in_or_cm: float = Field(gt=0, le=MAX_SHORT, allow_inf_nan=False, description="Riser height, e.g. 7 in"),
    run_in_or_cm: float = Field(gt=0, le=MAX_SHORT, allow_inf_nan=False, description="Tread depth, e.g. 11 in"),
    width_ft_or_m: float = Field(gt=0, le=MAX_LONG, allow_inf_nan=False, description="Stair width, e.g. 4 ft"),
    landing_in_or_cm: float = Field(0, ge=0, le=MAX_SHORT * 10, allow_inf_nan=False,
                                    description="Depth of a landing as the top step, 0 if none (e.g. 36 in)"),
    extra_percent: float = EXTRA_FIELD,
    units: Units = UNITS_FIELD,
    own_bag_weight: float | None = OWN_W,
    own_bag_yield: float | None = OWN_Y,
) -> PourEstimate:
    """Concrete steps calculator: cubic yards (or m³) and bags of mix for solid stairs on grade, every step a block
    down to the ground, with an optional landing as the top step. V = width × rise × (run × n(n−1)/2 + top × n),
    plus waste %; ready-mix order rounded up to ¼ yd³ and 80/60/40 lb or 25/30 kg bag counts."""
    metric = units == "metric"
    ft3 = c.stairs(steps, c.short_to_ft(rise_in_or_cm, metric), c.short_to_ft(run_in_or_cm, metric),
                   c.long_to_ft(width_ft_or_m, metric), c.short_to_ft(landing_in_or_cm, metric))
    return _estimate(units, ft3, extra_percent, _own_bag(units, own_bag_weight, own_bag_yield),
                     "Solid stairs on grade: V = width × rise × (run × n(n−1)/2 + top × n), top = landing depth when "
                     "given, × (1 + extra %).", "stairs")


class BarRow(BaseModel):
    bars: int
    length: float = Field(description="Each bar's length in ft or m (before laps)")
    length_text: str
    laps_per_bar: int


class SpacingRow(BaseModel):
    spacing: float
    sticks: int
    total_weight: float


class RebarEstimate(BaseModel):
    units: str
    bar: str
    bar_diameter: float = Field(description="in (imperial) or mm (metric)")
    weight_per_length: float = Field(description="lb/ft or kg/m")
    stock_length: float = Field(description="ft or m")
    lap_length: float = Field(description="in or cm")
    along_length: BarRow = Field(description="Bars running the long way, spread across the width")
    across_width: BarRow
    sticks_to_buy: int
    total_length: float = Field(description="ft or m of bar, laps included")
    total_weight: float = Field(description="lb or kg")
    cut_list: list[str]
    by_spacing: list[SpacingRow] = Field(description="The same slab at the common spacings, to compare")
    warnings: list[str]
    method: str
    caveat: str = CAVEAT
    more: AppLinks


def _len_text(ft: float, metric: bool) -> str:
    return f"{ft * c.M_PER_FT:.2f}".rstrip("0").rstrip(".") + " m" if metric else c.fmt_feet_inches(ft)


@server.tool(title="Rebar grid for a slab: bars, sticks, weight", annotations=_ro("Rebar grid for a slab: bars, sticks, weight"))
def estimate_rebar_grid(
    length_ft_or_m: float = Field(gt=0, le=1000, allow_inf_nan=False),
    width_ft_or_m: float = Field(gt=0, le=1000, allow_inf_nan=False),
    spacing_in_or_cm: float = Field(ge=2, le=200, allow_inf_nan=False,
                                    description="On centre both ways, from the plans: e.g. 12, 16, 18, 24 in or "
                                                "15–30 cm"),
    bar: Literal["#3", "#4", "#5", "#6", "#7", "#8", "Ø8", "Ø10", "Ø12", "Ø16", "10M", "15M", "20M"] | None = Field(
        None, description="ASTM A615 #3–#8, EN 10080 Ø8–Ø16 or CSA 10M–20M; default #4 (imperial) or Ø10 (metric)"),
    edge_cover_in_or_cm: float | None = Field(None, ge=0, le=100, allow_inf_nan=False,
                                              description="Bars stop this far in from every side (default 3 in / "
                                                          "7.5 cm)"),
    stock_length_ft_or_m: float | None = Field(None, gt=0, le=100, allow_inf_nan=False,
                                               description="Stick length sold: 10, 20, 40 ft or 6, 12 m; default "
                                                           "20 ft / 6 m"),
    lap_bar_diameters: float = Field(40, ge=0, le=200, allow_inf_nan=False,
                                     description="Lap splice in bar diameters (rule of thumb 40, #4 → 20 in); the "
                                                 "engineer's figure wins"),
    units: Units = UNITS_FIELD,
) -> RebarEstimate:
    """Rebar calculator for a slab grid: bars each way at a spacing on centre with edge cover, sticks of 20 ft (or
    10, 40 ft; 6, 12 m) to buy with lap splices where a bar is longer than a stick, total length and weight by
    ASTM A615 (#4 = 0.668 lb/ft), EN 10080 or CSA G30.18, a cut list, and the same slab at 12/16/18/24 in (15–30 cm)
    spacing to compare. Bars per direction = ceil(span ÷ spacing) + 1 so no gap exceeds the spacing; short bars are
    cut several to a stick. 20 × 12 ft, #4 at 16 in, 3 in cover: 10 + 16 bars, 26 sticks of 20 ft."""
    metric = units == "metric"
    if edge_cover_in_or_cm is None:
        edge_cover_in_or_cm = 7.5 if metric else 3
    b = c.BARS[bar or ("Ø10" if metric else "#4")]
    stock = c.long_to_ft(stock_length_ft_or_m, metric) if stock_length_ft_or_m else (6 / c.M_PER_FT if metric
                                                                                     else 20.0)
    lap = lap_bar_diameters * b.diameter_ft
    spacing = c.short_to_ft(spacing_in_or_cm, metric)
    edge = c.short_to_ft(edge_cover_in_or_cm, metric)
    L, W = c.long_to_ft(length_ft_or_m, metric), c.long_to_ft(width_ft_or_m, metric)
    g = c.rebar_grid(L, W, spacing, edge, stock, lap, b)
    if g.bars_long == 0:
        raise ToolError("The edge cover leaves no room for bars: the slab must be wider than twice the cover.")
    if g.pieces == 0 or (g.long_bar > stock + 1e-9 and g.laps_long == 0) or (
            g.short_bar > stock + 1e-9 and g.laps_short == 0):
        raise ToolError("The lap is as long as the stick: bars longer than a stick can't be spliced. Use longer "
                        "stock or a shorter lap.")
    warnings = []
    if spacing_in_or_cm > (60 if metric else 24):
        warnings.append("Spacing over 24 in (60 cm) is wider than slab grids usually are: check the plans.")
    if bar and (bar.startswith("#") == metric):
        warnings.append(f"{bar} is a {'US' if bar.startswith('#') else 'metric'} bar; the lengths are in "
                        f"{'metric' if metric else 'imperial'} units.")
    mlen = (lambda ft: round(ft * c.M_PER_FT, 2)) if metric else (lambda ft: round(ft, 2))

    def lines(runs: int, run: float) -> list[str]:
        out = []
        st = _len_text(stock, metric)
        for grp in c.cut_list(runs, run, stock, lap):
            if grp.whole(stock):
                out.append(f"{grp.sticks} sticks used whole ({st})")
            elif grp.offcut < 1 / 96:
                out.append(f"{grp.sticks} sticks: {grp.per_stick} × {_len_text(grp.piece, metric)} each")
            else:
                out.append(f"{grp.sticks} sticks: {grp.per_stick} × {_len_text(grp.piece, metric)} each, "
                           f"{_len_text(grp.offcut, metric)} left")
        return out

    chips = c.SPACING_CHIPS_CM if metric else c.SPACING_CHIPS_IN
    rows = []
    for sp in chips:
        r = c.rebar_grid(L, W, c.short_to_ft(sp, metric), edge, stock, lap, b)
        rows.append(SpacingRow(spacing=sp, sticks=r.pieces,
                               total_weight=round(r.weight_lb * (c.KG_PER_LB if metric else 1), 1)))
    return RebarEstimate(
        units=units, bar=b.label,
        bar_diameter=round(b.diameter_in * c.MM_PER_IN, 1) if metric else b.diameter_in,
        weight_per_length=round(b.kg_per_m, 3) if metric else b.lb_per_ft,
        stock_length=mlen(stock),
        lap_length=round(lap * c.M_PER_FT * 100, 1) if metric else round(lap * 12, 2),
        along_length=BarRow(bars=g.bars_long, length=mlen(g.long_bar), length_text=_len_text(g.long_bar, metric),
                            laps_per_bar=g.laps_long),
        across_width=BarRow(bars=g.bars_short, length=mlen(g.short_bar), length_text=_len_text(g.short_bar, metric),
                            laps_per_bar=g.laps_short),
        sticks_to_buy=g.pieces,
        total_length=mlen(g.total_ft),
        total_weight=round(g.weight_lb * (c.KG_PER_LB if metric else 1), 1),
        cut_list=lines(g.bars_long, g.long_bar) + lines(g.bars_short, g.short_bar),
        by_spacing=rows,
        warnings=warnings,
        method="Bars per direction = ceil((span − 2 × cover) ÷ spacing) + 1. Bars longer than a stick are lapped "
               "(lap = diameters × bar diameter); short bars are cut several to a stick, leftovers not reused "
               "otherwise, so the count errs one stick high. Weights: ASTM A615, EN 10080, CSA G30.18.",
        more=app_links("rebar"),
    )


class TapeStep(BaseModel):
    op: Literal["+", "-", "*", "/"] = Field("+", description="+ or − a length; * or / by a plain number. The first "
                                                             "step's op is ignored")
    value: str = Field(min_length=1, max_length=40,
                       description="A tape reading: 12' 6 1/2\", 12'-6½\", 12 ft 6 in, 150\", 5/8\" (metric: 3.75 m, "
                                   "375 cm, 3750 mm); a plain number for * and /")


class TapeLine(BaseModel):
    op: str
    value: str
    read_as: str


class TapeResult(BaseModel):
    total: str = Field(description="Feet and inches to the nearest fraction (imperial) or metres (metric)")
    total_ascii: str = Field(description="The same with plain-text fractions: 48' 5-5/8\"")
    total_inches_text: str
    total_ft: float
    total_in: float
    total_m: float
    total_cm: float
    lines: list[TapeLine]
    note: str
    more: AppLinks


@server.tool(title="Add, subtract, multiply tape-measure lengths (feet-inch-fractions)", annotations=_ro("Add, subtract, multiply tape-measure lengths (feet-inch-fractions)"))
def calculate_tape_measure(
    steps: list[TapeStep] = Field(min_length=1, max_length=50, description="Left to right, like a construction "
                                                                           "calculator"),
    units: Units = Field("imperial", description="imperial: feet, inches and fractions; metric: m, cm, mm"),
    bare_number_unit: Literal["ft", "in"] = Field("ft", description="What a number without ' or \" means "
                                                                     "(the app reads it as feet)"),
    fraction: Literal[8, 16] = Field(8, description="Round the answer to the nearest 1/8 in (the app) or 1/16 in"),
) -> TapeResult:
    """Feet-inch-fraction calculator, the job a handheld construction calculator does: add and subtract tape-measure
    readings like 12' 6½" + 4' 3¾" − 8⅜", multiply or divide by a count (× 3, ÷ 2), left to right. Gives the total
    in feet and inches to the nearest ⅛ in (or 1/16), in decimal feet, inches, metres and cm. Reads 12' 6 1/2",
    12'-6", 12 ft 6 in, 150", 5/8" and metric m/cm/mm. 12' 6½" + 4' 3¾" − 8⅜" × 3 = 48' 5⅝"."""
    metric = units == "metric"
    parsed, out = [], []
    names = {"+": "add", "-": "subtract", "*": "multiply", "/": "divide"}
    for i, st in enumerate(steps):
        op = None if i == 0 else names[st.op]
        if op in ("multiply", "divide"):
            v = c.parse_number(st.value)
            if v is None:
                raise ToolError(f"Step {i + 1}: '{st.value[:40]}' is not a plain number; × and ÷ take a count, "
                                f"not a length.")
            how = f"{v:g}"
        else:
            r = c.parse_length(st.value, metric, bare_number_unit)
            if r is None:
                raise ToolError(f"Step {i + 1}: can't read '{st.value[:40]}' as a length. Write it like 12' 6 1/2\" "
                                f"or 150\"" + (" (metric: 3.75 m, 375 cm)" if metric else "") + ".")
            v, how = r
        parsed.append((op, v))
        out.append(TapeLine(op="" if i == 0 else st.op, value=st.value, read_as=how))
    total = c.tape_total(parsed)
    if total is None:
        raise ToolError("Division by zero.")
    if abs(total) > 1e7:
        raise ToolError("The total is too large to be a length.")
    if metric:
        m = total * c.M_PER_FT
        main = f"{m:.3f}".rstrip("0").rstrip(".") + " m"
        ascii_, inches_text = c.fmt_feet_inches(total, fraction, True), c.fmt_inches(total, fraction, True)
    else:
        main = c.fmt_feet_inches(total, fraction)
        ascii_, inches_text = c.fmt_feet_inches(total, fraction, True), c.fmt_inches(total, fraction)
    return TapeResult(
        total=main, total_ascii=ascii_, total_inches_text=inches_text,
        total_ft=round(total, 4), total_in=round(total * 12, 3), total_m=round(total * c.M_PER_FT, 4),
        total_cm=round(total * c.M_PER_FT * 100, 2), lines=out,
        note=f"Worked left to right, the way a construction calculator does; rounded to the nearest 1/{fraction} in.",
        more=app_links("tape"),
    )


# Plain-text routes next to /mcp: the OpenAI domain check and a health check for the proxy and uptime monitors.
from starlette.requests import Request
from starlette.responses import PlainTextResponse


@server.custom_route("/.well-known/openai-apps-challenge", methods=["GET"])
async def openai_apps_challenge(request: Request) -> PlainTextResponse:
    token = os.environ.get("OPENAI_APPS_CHALLENGE", "").strip()
    return PlainTextResponse(token, status_code=200 if token else 404)


@server.custom_route("/health", methods=["GET"])
async def health(request: Request) -> PlainTextResponse:
    return PlainTextResponse("ok")


def build_app():
    """PUBLIC_HOST (e.g. mcp.zhukovskyi.space) is the Host the proxy passes; other hosts are refused (DNS rebinding
    protection). Without it only localhost works."""
    from mcp.server.transport_security import TransportSecuritySettings

    port = os.environ.get("PORT", "8000")
    hosts = ["127.0.0.1", f"127.0.0.1:{port}", "localhost", f"localhost:{port}"]
    origins = ["https://chatgpt.com", "https://chat.openai.com", "https://platform.openai.com", "https://claude.ai"]
    origins += [o.strip() for o in os.environ.get("EXTRA_ALLOWED_ORIGINS", "").split(",") if o.strip()]
    public = os.environ.get("PUBLIC_HOST", "").strip()
    if public:
        hosts.append(public)
        origins.append(f"https://{public}")
    security = TransportSecuritySettings(allowed_hosts=hosts, allowed_origins=origins)
    app = server.streamable_http_app(stateless_http=True, json_response=True, transport_security=security,
                                     host=os.environ.get("HOST", "127.0.0.1"),
                                     streamable_http_path=os.environ.get("MCP_PATH", "/mcp"))
    return NoStreamOnGet(app)  # .app is the inner Starlette app; the multi-server host starts its lifespan


class NoStreamOnGet:
    """Stateless JSON server: GET on the MCP path answers 405 at once instead of holding an event stream open."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] == "GET" and scope["path"].rstrip("/").endswith("/mcp"):
            await PlainTextResponse("MCP endpoint: send JSON-RPC with POST.", status_code=405,
                                    headers={"Allow": "POST"})(scope, receive, send)
            return
        await self.app(scope, receive, send)


def main():
    if "--stdio" in sys.argv:
        server.run("stdio")
    else:
        import uvicorn

        uvicorn.run(build_app(), host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8000")),
                    proxy_headers=True, forwarded_allow_ips="127.0.0.1", access_log=True)
