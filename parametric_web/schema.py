"""Bound the geometry produced by a vision model before starting construction."""
from __future__ import annotations

import math

from jsonschema import Draft7Validator


def integer(low, high):
    return {"type": "integer", "minimum": low, "maximum": high}


def choice(*values):
    return {"enum": list(values)}


def array(item, low, high):
    return {"type": "array", "items": item, "minItems": low, "maxItems": high}


def fields(required, properties):
    return {"type": "object", "required": required, "properties": properties,
            "additionalProperties": False}


def tuple_of(*items):
    return {"type": "array", "items": list(items), "minItems": len(items), "maxItems": len(items)}


COLORS = {0: "black", 1: "blue", 2: "green", 4: "red", 7: "light gray", 14: "yellow",
          15: "white", 19: "tan", 22: "purple", 25: "orange", 28: "dark tan",
          36: "transparent red", 40: "transparent black", 43: "transparent light blue",
          47: "clear", 70: "reddish brown", 71: "light bluish gray", 72: "dark bluish gray",
          84: "medium nougat", 134: "copper", 151: "sand green", 191: "bright light orange",
          272: "dark blue", 288: "dark green", 300: "metallic copper", 308: "dark brown",
          320: "dark red", 484: "dark orange", 503: "very light gray"}
GABLE_STEPS = {"gable": 2, "gable18": 3, "gable45": 1}
color = choice(*COLORS)
rect = tuple_of(integer(-12, 144), integer(-12, 96), integer(1, 144), integer(1, 96))
position = integer(0, 144)
window = {"oneOf": [position, tuple_of(position, integer(2, 96))]}
bays = array(tuple_of(position, integer(2, 96), integer(3, 54)), 0, 16)
block = fields(["rect"], {
    "rect": rect, "bottom": integer(6, 360), "heights": array(integer(12, 54), 1, 24),
    "floors": integer(1, 20), "pitch": integer(12, 54), "style": choice("classic", "glass", "louver"),
    "roof": choice("flat", "gable", "gable18", "gable45", "arch", "sawtooth", "none"),
    "roof_axis": choice("x", "y"), "gable_window_width": {**integer(4, 24), "multipleOf": 4}, "arch_rise": integer(2, 24),
    "doors": array(position, 0, 16), "bays": bays, "side_bays": bays,
    "window_gap": integer(1, 16), "window_width": integer(2, 32),
    "window_sill": integer(2, 45), "window_height": integer(3, 45),
    "entry_transom": {"type": "boolean"}, "entry_floor": integer(0, 19), "band_height": integer(1, 5),
    "fins": array(position, 0, 64),
    **{face: array(window, 0, 48) for face in ("front", "side", "back", "left")},
    **{key: {"type": "boolean"} for key in ("parapet", "shutters", "docks", "bay_glass_band")},
    **{key: color for key in ("wall", "roof_color", "floor_color", "ground_wall", "frame", "glass",
                               "louver_color", "shutter_color", "door_frame", "door_color",
                               "bay_color", "fin_color", "glass_color", "band", "cap", "trim",
                               "gable_color", "wainscot")},
})
feature = fields(["kind", "rect"], {
    "kind": choice("canopy", "balconies", "steps", "stairs", "chimney", "utility", "columns", "box", "shed_roof"),
    "rect": rect, "bottom": integer(1, 360), "top": integer(3, 440), "levels": array(integer(1, 420), 1, 20),
    "spacing": integer(1, 32), "width": integer(1, 8), "pitch": integer(12, 54),
    "count": integer(1, 10), "floors": integer(1, 8),
    **{name: color for name in ("rail", "column", "color")}
})
blocks = fields(["family", "size", "blocks"], {
    "family": {"const": "blocks"}, "size": tuple_of(integer(8, 144), integer(8, 96)),
    "blocks": array(block, 1, 16), "features": array(feature, 0, 32),
    "base_front": integer(1, 12), "masonry_colors": array(color, 0, 16), "masonry_accents": array(color, 0, 3)
})
atrium = fields(["family", "width", "depth", "wing_bottom_z", "roof_z", "bottom_outer_inset",
                 "top_atrium_halfwidth", "bottom_atrium_halfwidth", "ribs_per_wing"], {
    "family": {"const": "louver_atrium"}, "width": integer(32, 144), "depth": integer(12, 80),
    "wing_bottom_z": {"type": "number", "minimum": 2.4, "maximum": 9.6},
    "roof_z": {"type": "number", "minimum": 12, "maximum": 54},
    "bottom_outer_inset": integer(1, 36), "top_atrium_halfwidth": integer(4, 48),
    "bottom_atrium_halfwidth": integer(3, 36), "ribs_per_wing": integer(3, 40),
    **{key: color for key in ("fin_color", "frame_color", "glass_color", "roof_color")}
})
PARAMETER_SCHEMA = {"$schema": "http://json-schema.org/draft-07/schema#",
                    "oneOf": [blocks, atrium]}
_validators = {"blocks": Draft7Validator(blocks), "louver_atrium": Draft7Validator(atrium)}


def agent_contract():
    return {"schema": PARAMETER_SCHEMA, "colors": COLORS, "instructions": [
        "Return the single model object. Field names are fixed. Choose numeric LDraw codes from colors. Omit uncertain optional settings. All coordinates refer to the building, not the source image pixels.",
        "For family=blocks choose size=[ground_width,ground_depth] in studs. Each main volume has rect=[left,front,width,depth] in the same ground plan. Front is negative y. Choose an overall scale that fits all observed masses inside the base. Overlapping projections may be separate masses staggered along y. Preserve relative widths and setbacks.",
        "For each block use floors=storey count and pitch=24 plates, or heights=[one plate height per storey]. The default ground bottom is 6 plates. Floors repeat the given window positions. Use valid LDraw codes in wall and roof_color.",
        "Where an attic window is clearly seen, use gable_window_width on a gabled block. It must be divisible by 4; width + 8*step <= gable span, with step=2 for gable, 3 for gable18, or 1 for gable45. A projecting dormer has its own raised small windowed block.",
        "A gabled end visible on the front facade usually needs roof=gable and roof_axis=x. For gable the span (width if x, depth if y) must be divisible by 4 and the other dimension even. For shallow gable18 the span must be divisible by 6. For steep gable45 the span and ridge must both be even. Match the observed pitch. Use roof=flat for flat sections.",
        "All facade offsets are measured from THIS block's corner. An integer is a start offset; a pair is [start,width]. front/side/back/left contain window offsets only. Omit them for regular automatic windows; [] explicitly suppresses that row.",
        "Every window must leave one stud at both ends and have no overlap. Classic frames are multiples of 4 studs wide and 9 plates high. Glass/louver openings are multiples of 2 studs by 3 plates. Omit window_height/window_sill for automatic sizing.",
        "Use doors=[start] for a standard 4-stud entry. A garage uses bays=[[start,width,height]] on its own block: width in even studs, height in multiples of 3 plates; start+width <= block width, height+3 <= total block height. Only use a bay when a large vehicle opening is visible. Avoid windows over its opening.",
        "Set top in absolute plates above bottom for columns, chimneys and solid boxes. A canopy includes a roof and corner posts; columns alone are unroofed. Use ground_wall or wainscot, frame, band, masonry_colors and roof_color to express the distinct visible materials.",
        "A sloping porch can use feature kind=shed_roof, with top in absolute plates at the front eave, even width and depth divisible by 3 (rise=depth plates). Use columns with explicit top to support it. Two-tone supports can use stone lower posts and aligned timber upper posts. A flat canopy includes its own corner supports. Model rails with low boxes leaving an entrance gap.",
        "Use family=louver_atrium for two symmetric inclined louver wings enclosing an inverted-trapezoid atrium. All its dimensions are studs. Choose even width, roof and plinth heights divisible by 0.4, top_atrium_halfwidth > bottom_atrium_halfwidth. Both top and bottom wing widths must be >= ribs_per_wing-1.",
    ]}


def _canonical(value):
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Dimensions must be finite.")
        return int(value) if value.is_integer() else value
    if isinstance(value, list):
        return [_canonical(v) for v in value]
    if isinstance(value, dict):
        return {k: _canonical(v) for k, v in value.items()}
    return value


def _inside(x, y, w, d, size, label, errors):
    if x < -12 or y < -12 or x+w > size[0]+12 or y+d > size[1]+12:
        errors.append(f"{label} footprint [{x}, {y}, {w}, {d}] exceeds base size {size} with its 12-stud margin.")


def window_elevation(block, floor_height):
    """Return the sill offset and opening height in plates for one floor."""
    style = block.get("style", "classic")
    if style == "glass":
        default_height = 3 * ((floor_height - 3) // 3)
    elif style == "classic" and floor_height >= 24:
        default_height = 18
    else:
        default_height = 9
    height = block.get("window_height", default_height)
    sill = block.get("window_sill", max(2, (floor_height - height) // 2))
    return sill, height


def _check_blocks(data):
    errors = []
    size = data["size"]
    floor_area = 0
    for index, b in enumerate(data["blocks"]):
        label = f"blocks[{index}]"
        x, y, w, d = b["rect"]
        _inside(x-1, y-1, w+2, d+2, size, label, errors)
        heights = b.get("heights", [b.get("pitch", 24)] * b.get("floors", 1))
        floor_area += w*d*len(heights)
        roof = b.get("roof", "flat")
        span, ridge = (w, d) if b.get("roof_axis") == "x" else (d, w)
        step = GABLE_STEPS.get(roof)
        if step is not None and (span % (2*step) or ridge % 2):
            errors.append(f"{label}.rect {b['rect']} with {roof} has span {span} and ridge length {ridge}; choose a span divisible by {2*step} and an even ridge.")
        if "gable_window_width" in b:
            if step is None:
                errors.append(f"{label}.gable_window_width requires a gabled roof.")
            elif b["gable_window_width"] + 8 * step > span:
                errors.append(f"{label}.gable_window_width requires window width + {8*step} <= span {span}.")
        rise = 3*span//(2*step) if step is not None else b.get("arch_rise", 15)
        if b.get("bottom", 6) + sum(heights) + rise + 5 >= 512:
            errors.append(f"{label} is too tall: bottom + storeys {heights} + roof rise {rise} + 5 must be below 512 plates.")
        if b.get("entry_floor", 0) >= len(heights):
            errors.append(f"{label}.entry_floor={b['entry_floor']} exceeds zero-based maximum {len(heights)-1}.")
        if b.get("entry_transom") and (not b.get("doors") or b.get("entry_floor", 0) >= len(heights) or heights[b.get("entry_floor", 0)] < 29):
            errors.append(f"{label}.entry_transom requires a door on a storey at least 29 plates high.")
        for door in b.get("doors", []):
            if door+4 > w or sum(heights[b.get("entry_floor", 0):]) < 20:
                errors.append(f"{label}.doors offset {door}: use 0..{w-4} studs and allow at least 20 plates above the entry floor.")
        for face, limit in (("bays", w), ("side_bays", d)):
            for start, width, height in b.get(face, []):
                if start+width > limit or width%2 or height%3 or height+3 > sum(heights):
                    errors.append(f"{label}.{face} entry {[start, width, height]}: start + width must be <= {limit}, width even, height divisible by 3 and <= {sum(heights)-3} plates.")
        if any(offset >= w for offset in b.get("fins", [])):
            errors.append(f"{label}.fins offsets {b['fins']} must be below {w} studs.")
        classic_windows = b.get("style", "classic") == "classic"
        part_width, part_height = (4, 9) if classic_windows else (2, 3)
        if b.get("window_width", 4) % part_width:
            errors.append(f"{label}.window_width={b['window_width']} must be a multiple of {part_width} studs.")
        for floor_number, floor_height in enumerate(heights, 1):
            sill, height = window_elevation(b, floor_height)
            if height % part_height:
                errors.append(f"{label}.window_height={height} must be a multiple of {part_height} plates.")
            if sill + height > floor_height:
                errors.append(f"{label} window_sill {sill} + window_height {height} exceeds floor {floor_number}'s {floor_height} plates.")
        for face, limit in (("front", w), ("back", w), ("side", d), ("left", d)):
            occupied = set()
            for entry in b.get(face, []):
                start, width = (entry, b.get("window_width", 4)) if isinstance(entry, int) else entry
                if start < 1 or start + width > limit - 1 or width % part_width:
                    errors.append(f"{label}.{face} entry {entry!r}: start={start}, width={width}; require start >= 1, start + width <= {limit-1}, and width divisible by {part_width}.")
                span = range(start, start + width)
                if not occupied.isdisjoint(span):
                    errors.append(f"{label}.{face}: window at {start} of width {width} overlaps a previous window; revise the local stud offset.")
                occupied.update(span)
    if floor_area > 160_000:
        errors.append("Combined floor area exceeds the interactive job limit.")
    for index, f in enumerate(data.get("features", [])):
        label = f"features[{index}]"
        x, y, w, d = f["rect"]
        _inside(x, y, w, d, size, label, errors)
        kind, bottom = f["kind"], f.get("bottom", 6)
        if kind in ("box", "columns", "utility", "chimney") and f.get("top", 0) <= bottom:
            errors.append(f"{label} {kind} top={f.get('top')} must exceed bottom={bottom}.")
        if kind == "shed_roof" and (w % 2 or d % 3 or "top" not in f or f.get("top", 0) + d >= 512):
            errors.append(f"{label} shed_roof requires even width, depth divisible by 3, explicit top in plates, and top + depth < 512.")
        if kind == "balconies" and not f.get("levels"):
            errors.append(f"{label} balconies require a nonempty levels list.")
        if kind == "stairs":
            pitch, floors = f.get("pitch", 24), f.get("floors", 2)
            if bottom+pitch*floors+2 >= 512:
                errors.append(f"{label} stairs: bottom={bottom} + pitch={pitch} × floors={floors} + 2 must be below 512.")
            _inside(x-4, y, w+8, max(d, pitch//2), size, label, errors)
        if kind == "chimney":
            _inside(x-1, y-1, w+2, d+2, size, label, errors)
        if kind == "steps":
            _inside(x, y, w, max(d,f.get("count",4)), size, label, errors)
        if kind == "columns":
            _inside(x, y, w+f.get("width",1)-1, d, size, label, errors)
    return errors


def validate_parameters(data, *, check_plan=None):
    if not isinstance(data, dict) or not isinstance(data.get("family"), str) or data["family"] not in _validators:
        raise ValueError("Set family to blocks or louver_atrium.")
    messages = []
    for error in _validators[data["family"]].iter_errors(data):
        path = ".".join(str(key) for key in error.absolute_path)
        messages.append(f"{path or 'parameters'}: {error.message[:240]}")
    if messages:
        raise ValueError("\n".join(messages))
    data = _canonical(data)
    if data["family"] == "blocks":
        messages.extend(_check_blocks(data))
    else:
        half = data["width"] / 2
        upper, lower = data["top_atrium_halfwidth"], data["bottom_atrium_halfwidth"]
        bottom_width = half - lower - data["bottom_outer_inset"]
        if data["width"] % 2 or upper <= lower or min(half-upper,bottom_width) < data["ribs_per_wing"]-1:
            messages.append("Use an even facade width and widening atrium with enough space for each wing's fins.")
        if any(not math.isclose(v*2.5,round(v*2.5)) for v in (data["wing_bottom_z"],data["roof_z"])):
            messages.append("Vertical endpoints must be whole plate heights (multiples of 0.4 stud).")
    if check_plan is not None:
        try:
            check_plan(data)
        except ValueError as exc:
            messages.append(str(exc))
    if messages:
        raise ValueError("\n".join(messages))
    return data


validate_spec = validate_parameters
