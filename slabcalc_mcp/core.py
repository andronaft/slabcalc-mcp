"""Concrete, rebar and tape math: a Python port of the SlabCalc app's calculator (slabcalc-app, origin/main 985e1a1:
lib/feature/calc.dart, units.dart, dims.dart, tools/concrete_tools.dart, tools/steel_tools.dart, tools/tape_math.dart).

Like the app, every length is held in feet and every volume in cubic feet; metric only converts at the edges.
Sources for the constants are the app's docs/SOURCES.md (Quikrete 1101 and SAKRET data sheets, ASTM A615, EN 10080,
CSA G30.18). Pure functions, no I/O.
"""
import math
import re
from dataclasses import dataclass

M_PER_FT = 0.3048
FT3_PER_YD3 = 27.0
M3_PER_FT3 = 0.028316846592
KG_PER_LB = 0.45359237
M2_PER_FT2 = 0.09290304
MM_PER_IN = 25.4


def _pos(v: float) -> float:
    return v if math.isfinite(v) and v > 0 else 0.0


def ceil_count(v: float) -> int:
    """Rounding up that ignores floating-point dust: 45.0000000001 bags is 45 bags (calc.dart ceilCount)."""
    return math.ceil(v - 1e-9) if math.isfinite(v) and v > 0 else 0


def round_half_up(v: float) -> int:
    """Dart's double.round(): halves away from zero (Python's round() goes to even)."""
    return int(math.floor(abs(v) + 0.5)) * (1 if v >= 0 else -1)


# --- units -----------------------------------------------------------------------------------------------------------

def long_to_ft(v: float, metric: bool) -> float:
    """Slab, wall and footing lengths: feet, or metres in metric (Dim.long)."""
    return v / M_PER_FT if metric else v


def short_to_ft(v: float, metric: bool) -> float:
    """Thickness, diameters, spacing, rise: inches, or centimetres in metric (Dim.short)."""
    return v / 100 / M_PER_FT if metric else v / 12


def area_to_ft2(v: float, metric: bool) -> float:
    return v / M2_PER_FT2 if metric else v


def order_unit_ft3(metric: bool) -> float:
    """Ready-mix is sold by the cubic yard (US) or the cubic metre."""
    return 1 / M3_PER_FT3 if metric else FT3_PER_YD3


def order_units(ft3: float, metric: bool) -> float:
    return ft3 / order_unit_ft3(metric)


def order_rounded(ft3: float, metric: bool) -> float:
    """Ready-mix is ordered in steps of ¼ yd³ or 0.25 m³, rounded up."""
    return ceil_count(order_units(ft3, metric) * 4) / 4


def volume_display(ft3: float, metric: bool) -> float:
    """The volume in yd³/m³ to two decimals, or to three when two would land on a ¼ step the order is above
    (widgets.dart fmtVolumeValue): 1.7525 yd³ reads 1.753, never "1.75" next to "Order 2 yd³"."""
    units = order_units(ft3, metric)
    two = round_half_up(units * 100) / 100
    on_step = abs(two * 4 - round_half_up(two * 4)) < 1e-9
    if on_step and order_rounded(ft3, metric) > two + 1e-9:
        return math.ceil(units * 1000 - 1e-6) / 1000
    return round(units, 2)


# --- volumes (calc.dart Volume) --------------------------------------------------------------------------------------

def box(l: float, w: float, h: float) -> float:
    return _pos(l) * _pos(w) * _pos(h)


def cylinder(diameter: float, h: float) -> float:
    return math.pi * _pos(diameter) * _pos(diameter) / 4 * _pos(h)


def edge_rect(l: float, w: float, band: float, depth: float, thickness: float) -> float:
    """A thickened (turned-down) edge cast with the slab: a band just inside the outline, depth from the top of the
    slab. Only the part under the slab's own thickness is extra; the corners are counted once."""
    if not depth > thickness:
        return 0.0
    inner = _pos(l - 2 * _pos(band)) * _pos(w - 2 * _pos(band))
    return (_pos(l) * _pos(w) - inner) * (depth - _pos(thickness))


def edge_round(diameter: float, band: float, depth: float, thickness: float) -> float:
    if not depth > thickness:
        return 0.0
    d = _pos(diameter)
    inner = _pos(d - 2 * _pos(band))
    return math.pi / 4 * (d * d - inner * inner) * (depth - _pos(thickness))


def stairs(steps: int, rise: float, run: float, width: float, platform: float = 0) -> float:
    """Solid stairs on grade, every step a block down to the ground; the top step is the landing when given.
    V = width × rise × (run × n(n−1)/2 + top × n)."""
    if steps <= 0:
        return 0.0
    top = platform if platform > 0 else run
    return _pos(width) * _pos(rise) * (_pos(run) * steps * (steps - 1) / 2 + _pos(top) * steps)


def post_holes(count: int, hole_diameter: float, depth: float, post_area: float, base: float = 0) -> float:
    """Holes filled around the post; Quikrete's method puts `base` of concrete under the post, so the post displaces
    concrete only above it."""
    if count <= 0:
        return 0.0
    hole = cylinder(hole_diameter, depth)
    post = _pos(post_area) * max(0.0, _pos(depth) - _pos(base))
    return count * max(0.0, hole - post)


def with_extra(ft3: float, extra_pct: float) -> float:
    return _pos(ft3) * (1 + _pos(extra_pct) / 100)


# --- bags ------------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class BagSize:
    label: str
    weight_lb: float
    yield_ft3: float

    def bags_for(self, ft3: float) -> int:
        return ceil_count(ft3 / self.yield_ft3)


LB_BAGS = (  # QUIKRETE Concrete Mix 1101 data sheet
    BagSize("80 lb", 80, 0.60),
    BagSize("60 lb", 60, 0.45),
    BagSize("40 lb", 40, 0.30),
)
KG_BAGS = (  # SAKRET Premium-Beton 25 kg (0.46 L/kg, lower bound) and SAKRETE Concrete Mix 30 kg (0.014 m³)
    BagSize("25 kg", 25 / KG_PER_LB, 25 * 0.46 / 1000 / M3_PER_FT3),
    BagSize("30 kg", 30 / KG_PER_LB, 0.014 / M3_PER_FT3),
)
BAGS_PER_BATCH = 2  # the app's stated assumption for a portable drum mixer, not a manufacturer's figure


def _trim(v: float) -> str:
    tenth = round_half_up(v * 10) / 10
    return f"{tenth:.0f}" if tenth == round(tenth) else f"{tenth:.1f}"


def bag_label(weight_lb: float, metric: bool) -> str:
    return f"{_trim(weight_lb * KG_PER_LB)} kg" if metric else f"{_trim(weight_lb)} lb"


def bag_sizes(metric: bool, custom: tuple[float, float] | None = None) -> list[BagSize]:
    """Stock sizes for the units; the user's own bag (weight lb, yield ft³) first, replacing a stock size with the
    same label."""
    stock = list(KG_BAGS if metric else LB_BAGS)
    if custom is None or not custom[0] > 0 or not custom[1] > 0:
        return stock
    own = BagSize(bag_label(custom[0], metric), custom[0], custom[1])
    return [own] + [b for b in stock if b.label != own.label]


def mixer_batches(bags: int) -> int:
    return 0 if bags <= 0 else ceil_count(bags / BAGS_PER_BATCH)


def is_small_pour(ft3: float) -> bool:
    """Under a cubic yard (0.76 m³) a pour is mixed from bags: a truck that small is a short load."""
    return 0 < ft3 < FT3_PER_YD3


def thicker_step_ft(metric: bool) -> float:
    """"What if it comes out thicker": ½ inch, or 1 cm in metric."""
    return 0.01 / M_PER_FT if metric else 0.5 / 12


THIN_FT, THICK_FT = 2 / 12, 3.0  # thickness under 2" (5 cm) or over 3 ft (90 cm) is usually a missing unit


# --- rebar -----------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class RebarSize:
    label: str
    diameter_in: float
    lb_per_ft: float

    @property
    def diameter_ft(self) -> float:
        return self.diameter_in / 12

    @property
    def kg_per_m(self) -> float:
        return self.lb_per_ft * KG_PER_LB / M_PER_FT


_LB_FT_PER_KG_M = M_PER_FT / KG_PER_LB
US_BARS = (  # ASTM A615 nominal diameters and weights
    RebarSize("#3", 0.375, 0.376),
    RebarSize("#4", 0.500, 0.668),
    RebarSize("#5", 0.625, 1.043),
    RebarSize("#6", 0.750, 1.502),
    RebarSize("#7", 0.875, 2.044),
    RebarSize("#8", 1.000, 2.670),
)
METRIC_BARS = (  # EN 10080 (7850 kg/m³ × nominal area) and CSA G30.18 for 10M/15M/20M
    RebarSize("Ø8", 8 / MM_PER_IN, 0.395 * _LB_FT_PER_KG_M),
    RebarSize("Ø10", 10 / MM_PER_IN, 0.617 * _LB_FT_PER_KG_M),
    RebarSize("Ø12", 12 / MM_PER_IN, 0.888 * _LB_FT_PER_KG_M),
    RebarSize("Ø16", 16 / MM_PER_IN, 1.58 * _LB_FT_PER_KG_M),
    RebarSize("10M", 11.3 / MM_PER_IN, 0.785 * _LB_FT_PER_KG_M),
    RebarSize("15M", 16.0 / MM_PER_IN, 1.570 * _LB_FT_PER_KG_M),
    RebarSize("20M", 19.5 / MM_PER_IN, 2.355 * _LB_FT_PER_KG_M),
)
BARS = {b.label: b for b in US_BARS + METRIC_BARS}


def pieces_for(runs: int, run: float, stock: float, lap: float = 0) -> tuple[int, int]:
    """(stock pieces, laps per run) that cover `runs` runs of `run`, joined with `lap` overlaps when a run is longer
    than one piece. Short runs are cut several to a piece; leftovers are not reused otherwise, so this errs on the
    side of one piece too many."""
    if runs <= 0 or run <= 0 or stock <= 0:
        return 0, 0
    if run <= stock + 1e-9:
        return ceil_count(runs / math.floor(stock / run + 1e-9)), 0
    if stock <= lap:
        return 0, 0
    per_run = ceil_count((run - lap) / (stock - lap))
    last = run - (per_run - 1) * (stock - lap)
    last_per_stock = math.floor(stock / last + 1e-9)
    return runs * (per_run - 1) + ceil_count(runs / last_per_stock), per_run - 1


@dataclass(frozen=True)
class CutGroup:
    sticks: int
    per_stick: int
    piece: float
    offcut: float

    def whole(self, stock: float) -> bool:
        return self.per_stick == 1 and abs(self.piece - stock) < 1e-9


def cut_list(runs: int, run: float, stock: float, lap: float = 0) -> list[CutGroup]:
    """How to cut the stock that pieces_for counts, stick by stick."""
    if runs <= 0 or run <= 0 or stock <= 0:
        return []

    def cut(piece: float) -> list[CutGroup]:
        per = math.floor(stock / piece + 1e-9)
        full, rest = runs // per, runs % per
        out = []
        if full > 0:
            out.append(CutGroup(full, per, piece, max(0.0, stock - per * piece)))
        if rest > 0:
            out.append(CutGroup(1, rest, piece, max(0.0, stock - rest * piece)))
        return out

    if run <= stock + 1e-9:
        return cut(min(run, stock))
    if stock <= lap:
        return []
    per_run = ceil_count((run - lap) / (stock - lap))
    last = run - (per_run - 1) * (stock - lap)
    whole, ends = runs * (per_run - 1), cut(last)
    if len(ends) == 1 and ends[0].whole(stock):
        return [CutGroup(whole + ends[0].sticks, 1, stock, 0.0)]
    return [CutGroup(whole, 1, stock, 0.0)] + ends


@dataclass(frozen=True)
class RebarGrid:
    bars_long: int
    long_bar: float
    bars_short: int
    short_bar: float
    pieces: int
    laps_long: int
    laps_short: int
    total_ft: float
    weight_lb: float

    @property
    def empty(self) -> bool:
        return self.pieces == 0


def rebar_grid(length: float, width: float, spacing: float, edge: float, stock: float, lap: float,
               bar: RebarSize) -> RebarGrid:
    """A grid both ways at `spacing` on centre, `edge` in from every side. Bars per direction = spaces rounded up + 1,
    so no gap is ever wider than the spacing."""
    l, w = max(length, width), min(length, width)
    long_bar, short_bar = l - 2 * edge, w - 2 * edge
    if long_bar <= 0 or short_bar <= 0 or spacing <= 0:
        return RebarGrid(0, 0, 0, 0, 0, 0, 0, 0, 0)
    bars_long = ceil_count(short_bar / spacing) + 1  # bars running the length, spread across the width
    bars_short = ceil_count(long_bar / spacing) + 1
    a_pieces, a_laps = pieces_for(bars_long, long_bar, stock, lap)
    b_pieces, b_laps = pieces_for(bars_short, short_bar, stock, lap)
    total = bars_long * (long_bar + a_laps * lap) + bars_short * (short_bar + b_laps * lap)
    return RebarGrid(bars_long, long_bar, bars_short, short_bar, a_pieces + b_pieces, a_laps, b_laps, total,
                     total * bar.lb_per_ft)


def stock_lengths(metric: bool) -> list[float]:
    """Stock lengths the bars are sold in, in feet: 10/20/40 ft, or 6/12 m."""
    return [6 / M_PER_FT, 12 / M_PER_FT] if metric else [10.0, 20.0, 40.0]


SPACING_CHIPS_IN = (12, 16, 18, 24)
SPACING_CHIPS_CM = (15, 20, 25, 30)


# --- tape (feet-inch-fraction) calculator ----------------------------------------------------------------------------

def tape_total(lines: list[tuple[str | None, float]]) -> float | None:
    """Running total left to right like a construction calculator: lengths added and subtracted, multiplied or
    divided by plain numbers. None for an empty tape or a division by zero (calc.dart tapeTotal)."""
    if not lines:
        return None
    total = lines[0][1]
    for op, v in lines[1:]:
        if op == "add":
            total += v
        elif op == "subtract":
            total -= v
        elif op == "multiply":
            total *= v
        elif op == "divide":
            if v == 0:
                return None
            total /= v
        else:
            total = v
    return total


GLYPHS = {"⅛": 1 / 8, "¼": 1 / 4, "⅜": 3 / 8, "½": 1 / 2, "⅝": 5 / 8, "¾": 3 / 4, "⅞": 7 / 8}
_EIGHTHS = ["", "⅛", "¼", "⅜", "½", "⅝", "¾", "⅞"]
_NUM = r"\d{1,6}(?:\.\d{1,6})?"
# 12' 6 1/2", 12'-6½", 12 ft 6.5 in, 150", 6 1/2 in, ½", 12.5', bare numbers. The pattern is fixed, never built
# from input, and the input is at most 40 characters.
_IMPERIAL = re.compile(
    rf"^(?:(?P<ft>{_NUM})\s*(?:'|’|ft|feet|foot)\s*-?\s*)?"
    rf"(?:(?P<inch>{_NUM})?\s*(?:-?\s*(?P<num>\d{{1,2}})\s*/\s*(?P<den>\d{{1,2}})|(?P<glyph>[⅛¼⅜½⅝¾⅞]))?)"
    r"\s*(?P<imark>\"|”|''|in|inch|inches)?$")
_METRIC = re.compile(rf"^(?P<v>{_NUM})\s*(?P<u>mm|cm|m)?$")


def parse_length(text: str, metric: bool, bare_unit: str) -> tuple[float, str] | None:
    """A tape reading in feet, with how it was read. Imperial: 12' 6 1/2", 12'6½", 12'-6", 12 ft 6 in, 150", 6½",
    12.5'; a bare number is in `bare_unit` (ft, like the app's length fields, or in). Metric: 3.75 m, 375 cm,
    3750 mm; a bare number is metres. Fractions with denominators 2 to 64. None if it can't be read for sure."""
    s = text.strip().replace(" ", " ").replace(",", ".") if metric else text.strip().replace(" ", " ")
    if not s:
        return None
    if metric:
        m = _METRIC.match(s)
        if not m:
            return None
        v = float(m["v"])
        unit = m["u"] or "m"
        metres = v / {"m": 1, "cm": 100, "mm": 1000}[unit]
        return metres / M_PER_FT, f"{v:g} {unit}"
    m = _IMPERIAL.match(s)
    if not m or not any(m[k] for k in ("ft", "inch", "num", "glyph")):
        return None
    frac = 0.0
    if m["num"] is not None:
        num, den = int(m["num"]), int(m["den"])
        if den not in (2, 4, 8, 16, 32, 64) or num >= den or (m["inch"] and "." in m["inch"]):
            return None
        frac = num / den
    elif m["glyph"]:
        if m["inch"] and "." in m["inch"]:
            return None
        frac = GLYPHS[m["glyph"]]
    rest = (float(m["inch"]) if m["inch"] else 0.0) + frac
    has_rest = m["inch"] is not None or frac > 0
    if m["ft"] is not None:
        feet = float(m["ft"]) + rest / 12
        how = f"{float(m['ft']):g} ft" + (f" + {rest:g} in" if has_rest else "")
    elif m["imark"] or bare_unit == "in":
        feet = rest / 12
        how = f"{rest:g} in"
    else:
        feet = rest
        how = f"{rest:g} ft"
    if m["imark"] and not has_rest:
        return None
    return feet, how


def parse_number(text: str) -> float | None:
    """A plain count for × and ÷: 3, 2.5, 1½, 1 1/2."""
    s = text.strip()
    m = re.match(r"^(?P<w>\d{1,6}(?:\.\d{1,6})?)?\s*(?:(?P<num>\d{1,2})\s*/\s*(?P<den>\d{1,2})|(?P<g>[⅛¼⅜½⅝¾⅞]))?$", s)
    if not m or not any(m[k] for k in ("w", "num", "g")):
        return None
    v = float(m["w"]) if m["w"] else 0.0
    if m["num"] is not None:
        den = int(m["den"])
        if den == 0:
            return None
        v += int(m["num"]) / den
    elif m["g"]:
        v += GLYPHS[m["g"]]
    return v


def _split(feet: float, per_inch: int) -> tuple[int, int, int]:
    """(feet, inches, parts of an inch) to the nearest 1/per_inch inch."""
    e = round_half_up(abs(feet) * 12 * per_inch)
    f = e // (12 * per_inch)
    e -= f * 12 * per_inch
    return f, e // per_inch, e % per_inch


def _frac_ascii(parts: int, per_inch: int) -> str:
    g = math.gcd(parts, per_inch)
    return f"{parts // g}/{per_inch // g}"


def _inch_text(inches: int, parts: int, per_inch: int, ascii_: bool) -> str:
    if parts == 0:
        return f"{inches}"
    if not ascii_ and per_inch == 8:
        f = _EIGHTHS[parts]
        return f if inches == 0 else f"{inches}{f}"
    f = _frac_ascii(parts, per_inch)
    return f if inches == 0 else f"{inches}-{f}" if ascii_ else f"{inches} {f}"


def fmt_feet_inches(feet: float, per_inch: int = 8, ascii_: bool = False) -> str:
    """12' 6½" to the nearest ⅛" (dims.dart fmtFeetInches); under a foot just inches: 8½"."""
    sign = "−" if feet < 0 and _split(feet, per_inch) != (0, 0, 0) else ""
    f, i, p = _split(feet, per_inch)
    if f == 0:
        return f'{sign}{_inch_text(i, p, per_inch, ascii_)}"'
    if i == 0 and p == 0:
        return f"{sign}{f}'"
    return f"{sign}{f}' {_inch_text(i, p, per_inch, ascii_)}\""


def fmt_inches(feet: float, per_inch: int = 8, ascii_: bool = False) -> str:
    """18½": short dimensions stay in inches even past a foot (dims.dart fmtInches)."""
    sign = "−" if feet < 0 and _split(feet, per_inch) != (0, 0, 0) else ""
    f, i, p = _split(feet, per_inch)
    return f'{sign}{_inch_text(f * 12 + i, p, per_inch, ascii_)}"'
