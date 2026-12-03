"""Compile a vision agent's measured facade layout into standard LEGO part dimensions."""
import math
from copy import deepcopy

from jsonschema import Draft7Validator

from .grounding import check_grounding
from .schema import COLORS, GABLE_STEPS, array, choice, fields, integer, tuple_of, validate_parameters

PERCENT = {"type": "number", "minimum": 0, "maximum": 100}
COORD = {"type": "number", "minimum": -150, "maximum": 200}
ELEVATION = {"type": "number", "minimum": 0, "maximum": 360}
COLOR = choice(*COLORS)
BOOL = {"type": "boolean"}
RECT = tuple_of(COORD, COORD, COORD, COORD)
SPAN = tuple_of(PERCENT, PERCENT)
ROOF = choice("front_gable", "side_gable", "gable", "flat", "arch", "sawtooth", "unknown")
VOLUME = fields(["rect", "eave"], {
    "mass": integer(0, 15), "evidence": {"type": "string", "minLength": 1, "maxLength": 500},
    "mount": choice("ground", "roof"),
    "rect": RECT, "bottom": ELEVATION, "eave": ELEVATION,
    "roof": ROOF, "pitch": choice("shallow", "normal", "steep"), "floors": integer(1, 24),
    "windows": array(PERCENT, 0, 30), "side_windows": array(PERCENT, 0, 30),
    "window_width": PERCENT, "side_window_width": PERCENT,
    "left_windows": array(PERCENT, 0, 30), "entry": {"anyOf": [PERCENT, {"type": "null"}]},
    "garage": SPAN, "attic_window": BOOL, "entry_transom": BOOL, "detached": BOOL,
    "style": choice("classic", "glass", "louver"),
    **{key: COLOR for key in ("wall_color", "roof_color", "ground_wall", "wainscot", "frame",
                               "glass", "trim", "gable_color", "door_color", "band", "louver_color")},
})
PORCH = fields(["span", "front", "back", "eave"], {
    "span": SPAN, "front": COORD, "back": COORD, "eave": ELEVATION, "sloped": BOOL,
    "posts": array(PERCENT, 2, 8), "entry": PERCENT, "rail": BOOL, "steps": BOOL,
    **{key: COLOR for key in ("roof_color", "post_color", "base_color", "rail_color")},
})
DETAIL = fields(["kind", "rect", "top"], {
    "kind": choice("chimney", "box", "columns", "utility", "canopy", "steps", "balconies"),
    "rect": RECT, "bottom": ELEVATION, "top": ELEVATION, "color": COLOR,
    "evidence": {"type":"string", "minLength": 1, "maxLength": 500},
})
PHOTO_PLAN_SCHEMA = fields(["family", "volumes"], {
    "family": {"const": "blocks"}, "volumes": array(VOLUME, 1, 16),
    "porch": PORCH, "details": array(DETAIL, 0, 16),
    "survey_corrections": array(fields(["mass", "evidence"], {
        "mass": integer(0, 15), "evidence": {"type": "string", "minLength": 1, "maxLength": 600},
        "roof": ROOF, "wall_color": COLOR, "roof_color": COLOR,
    }), 0, 16),
    "masonry_colors": array(COLOR, 0, 16), "masonry_accents": array(COLOR, 0, 3),
})
_validator = Draft7Validator(PHOTO_PLAN_SCHEMA)


def photo_plan_contract():
    return {"schema": PHOTO_PLAN_SCHEMA, "palette": COLORS, "instructions": [
        "Measure the main building's entire horizontal facade as 100 units. X increases to the right; ground Y increases toward the rear. Measure vertical heights in the SAME units, eave from ground to wall top (exclude roof). A raised dormer's bottom and eave are both absolute above ground.",
        "Only with direct visible evidence contradicting an earlier observation, record survey_corrections with mass index, a specific explanation and corrected roof, wall_color or roof_color. Mark detached=true with evidence only for a genuinely separate annex.",
        "Each rect is [left,front,right,back] giving four ground bounds, not width/depth. Give one volume per observed mass with its zero-based mass index. Give additional small visible roof projections a short evidence description and omit mass for them. Keep the principal house behind its projecting gables. Choose shallow, normal or steep pitch from the actual roof. A front_gable has a triangular end facing the main facade.",
        "windows, side_windows and left_windows are horizontal centers of photographed windows in PERCENT OF THAT WALL from its local starting corner. entry is the center of a front door in local percent. garage is the local percent span of an observed vehicle door. attic_window marks a window inside the gable. entry_transom marks glazing directly over an entry. Use classic, glass or louver for wall style.",
        "Set window_width and side_window_width to the width of ONE pictured window group as a percentage of its wall. One group may comprise several frames under one lintel.",
        "Set mount=roof for projecting dormers and also give their absolute bottom elevation. Distinguish an end gable at the front, with roof=front_gable, from a roof end on a side wall.",
        "For a chimney omitted from the survey, supply its specific visible location and material in details[].evidence.",
        "Describe a covered porch in porch. Its span and post positions use GLOBAL facade percentages. Its front and back are ground coordinates in the same units as rect. eave is its lowest roof-edge height. Identify stone base and upper post colors, roof color, rails, entry and steps where visible. For an ordinary bare entrance use the volume's entry.",
        "Color fields take numeric palette codes. Specify masonry_colors only for actual exposed brick or stone; masonry_accents selects up to 3 secondary colors for mottled stone. Preserve the color of timber, stone, roof covering and trim as separate materials. Unseen windows can be empty lists.",
    ]}


def _nearest(value, step=1):
    return max(step, step * math.floor(value / step + .5))


def _percent_at(center, percent, width):
    return center + round(percent * width / 100)


def _shape(v, masses):
    observed = masses[v['mass']].get('roof') if 'mass' in v else None
    if observed == 'gable' and v.get('roof') in ('front_gable','side_gable'):
        return v['roof']
    if observed in ('unknown','gable', None) and v.get('roof', observed) == 'gable' and v.get('attic_window') and v.get('windows'):
        # An otherwise unoriented gable with a window on its front triangle.
        return 'front_gable'
    return observed if observed not in ('unknown', None) else v.get('roof', 'flat')


def _visible_setbacks(plan, masses):
    """A surveyed gable face buried inside its parent cannot appear in the front elevation."""
    bodies = [v for v in plan['volumes'] if not v.get('bottom') and not v.get('detached')]
    for child in bodies:
        if 'mass' not in child or _shape(child, masses) != 'front_gable':
            continue
        left, front, right, back = child['rect']
        width, depth = right-left, back-front
        for host in bodies:
            x, y, end_x, end_y = host['rect']
            if end_x-x < 1.6*width or x > left+1 or end_x < right-1 or not y <= front < end_y:
                continue
            if host['eave'] < child['eave']*.55:
                continue
            # Keep a surveyed rear wing recessed but expose its outside face
            # if it is flush with its parent's side, rather than moving it to the front.
            if masses[child['mass']].get('depth') == 'rear':
                extension = min(.22*width, .12*(end_x-x))
                if min(left-x, end_x-right) <= .15*width:
                    offset = -extension if left-x < end_x-right else extension
                    child['rect'] = [left+offset, front, right+offset, back]
                break
            # Earlier fronts project farther. Estimate a shallow intersection
            # while leaving the photographed depth and ridge length intact.
            rel_y = (front-y)/max(1, end_y-y)
            projection = min(width*.35, depth*.45) * max(.35, 1-2*rel_y)
            new_front = y-projection
            child['rect'] = [left, new_front, right, new_front+depth]
            break


def _fit_silhouette(plan, observations):
    ratio = (observations.get('silhouette') or {}).get('projected_width_over_height')
    if not ratio or not math.isfinite(ratio) or ratio <= 0:
        return
    masses = observations['masses']
    volumes = plan['volumes']
    footprints = [v['rect'] for v in volumes]
    porch = plan.get('porch')
    if porch:
        footprints.append([porch['span'][0], porch['front'], porch['span'][1], porch['back']])
    azimuth = {'front': 0, 'front_left': -24, 'front_right': 24, 'oblique': 24}[observations['view']]
    angle = math.radians(azimuth)
    # Near-horizontal street view. Use the projected union of rectangles,
    # not the full diagonal of their overall plan bounding box.
    edges = [x*math.cos(angle) + y*math.sin(angle) for x0, y0, x1, y1 in footprints
             for x in (x0, x1) for y in (y0, y1)]
    target_peak = (max(edges)-min(edges))/ratio
    rises = []
    for v in volumes:
        x, y, right, back = v['rect']
        roof = _shape(v, masses)
        span = right-x if roof == 'front_gable' else back-y
        slope = {'steep': .6, 'normal': .3, 'shallow': .2}[v.get('pitch','normal')]
        rises.append(span*slope if 'gable' in roof else 0)
    # Uniformly fit the eaves while preserving the pitch of actual slope parts.
    scale = min((target_peak-rise)/v['eave'] for v, rise in zip(volumes, rises) if v['eave'] > 0)
    if scale <= 0:
        raise ValueError("Roof rises alone exceed the source silhouette. Recheck pitches and plan depth.")
    for v, rise in zip(volumes, rises):
        base = v.get('bottom',0)*scale
        fitted = v['eave']*scale
        relative = masses[v['mass']].get('peak_height') if 'mass' in v else None
        if relative and not base:
            # Peak observations concern the exterior outline, not just the wall height.
            measured = target_peak*relative/100-rise
            if measured > 0:
                fitted = measured
        v['bottom'] = base
        v['eave'] = fitted
    if porch:
        porch['eave'] *= scale
    for f in plan.get('details', []):
        f['top'] *= scale
        if 'bottom' in f:
            f['bottom'] *= scale


def _dimensions(plan, masses):
    rectangles = [v['rect'] for v in plan['volumes']] + [d['rect'] for d in plan.get('details', [])]
    if 'porch' in plan:
        porch = plan['porch']
        rectangles.append([porch['span'][0], porch['front'], porch['span'][1], porch['back']])
    if any(r <= x or b <= y for x, y, r, b in rectangles):
        raise ValueError("Each rect (including porch) must have right > left and back > front; give endpoints, not widths.")
    xmin, ymin = min(r[0] for r in rectangles), min(r[1] for r in rectangles)
    width, depth = max(r[2] for r in rectangles)-xmin, max(r[3] for r in rectangles)-ymin
    if width < 20:
        raise ValueError("Set horizontal units so the entire photographed facade is approximately 100 wide.")
    tallest = 1
    tallest_floor = 1
    highest_base = 1
    total_area = 1
    for v in plan['volumes']:
        observed = masses[v['mass']] if 'mass' in v else {}
        x, y, right, back = v['rect']
        roof = _shape(v, masses)
        pitch = {"shallow": .5, "normal": .75, "steep": 1.5}[v.get('pitch', 'normal')]
        roof_rise = pitch * (right-x if roof == 'front_gable' else back-y) if 'gable' in roof else 0
        tallest = max(tallest, 2.5*v['eave'] + roof_rise)
        floors = observed.get('floors') or v.get('floors', 1)
        tallest_floor = max(tallest_floor, 2.5*(v['eave']-v.get('bottom',0))/floors)
        highest_base = max(highest_base, 2.5*v.get('bottom',0))
        total_area += (right-x)*(back-y)*floors
    for detail in plan.get("details", []):
        tallest = max(tallest, 2.5*detail["top"]*475/428)
        highest_base = max(highest_base, 2.5*detail.get("bottom", 0))
    return xmin, ymin, min(.88, 125/width, 80/depth, 475/tallest, 54/tallest_floor,
                           354/highest_base, math.sqrt(145000/total_area))


def _rect(bounds, dimensions, x_step=1, y_step=1):
    x, y, right, back = bounds
    xmin, ymin, scale = dimensions
    return [6 + round((x-xmin)*scale), 8 + round((y-ymin)*scale),
            _nearest((right-x)*scale, x_step), _nearest((back-y)*scale, y_step)]


def _window_offsets(centers, width, occupied, window_width):
    result = []
    if width < window_width + 2:
        return result
    for center in sorted(centers):
        start = max(1, min(width-window_width-1, _percent_at(0, center, width)-window_width//2))
        end = start + window_width
        if all(end <= lo or start >= hi for lo, hi in occupied):
            result.append([start, window_width])
            occupied.append((start, end))
    return result


def _volume(v, mass, dimensions):
    shape = _shape(dict(v, mass=0), [mass])
    if shape == "unknown":
        shape = "flat"
    axis = 'x' if shape == 'front_gable' else 'y'
    roof = {"shallow": "gable18", "normal": "gable", "steep": "gable45"}[v.get("pitch", "normal")] if "gable" in shape else shape
    step = GABLE_STEPS.get(roof)
    x_step, y_step = (2*step, 2) if step and axis == 'x' else ((2, 2*step) if step else (1, 1))
    rect = _rect(v["rect"], dimensions, x_step, y_step)
    # Preserve a visible small dormer's framed opening when snapping a narrow footprint.
    window_min = 6 if v.get("style", "classic") == "classic" else 4
    if v.get('windows') and rect[2] < window_min:
        rect[2] = math.ceil(window_min/x_step)*x_step
    if (v.get('side_windows') or v.get('left_windows')) and rect[3] < window_min:
        rect[3] = math.ceil(window_min/y_step)*y_step
    w, d = rect[2:]
    scale = 2.5 * dimensions[2]
    floor_count = mass.get("floors") or v.get("floors", 1)
    ground = v.get("bottom", 0)
    if v["eave"] <= ground:
        raise ValueError("Each volume eave must exceed bottom (both measured from ground).")
    total = (v["eave"]-ground) * scale
    min_height = 20 if v.get("entry") is not None and floor_count == 1 else 12
    heights = [min(54, max(min_height, round(total*(i+1)/floor_count)-round(total*i/floor_count))) for i in range(floor_count)]
    small_dormer = v.get('mount') == 'roof' and floor_count == 1 and total <= min_height
    if not small_dormer and abs(sum(heights) - total) > max(3, total*.30):
        raise ValueError(f"Volume {v.get('mass', v.get('evidence'))}: {floor_count} storeys will not fit "
                         "between the proposed bottom and eave in the same scale as the other masses. "
                         "Recheck those measurements against the facade.")
    b = {"rect": rect, "bottom": 6+round(ground*scale), "heights": heights,
         "roof": roof, "wall": mass.get("wall_color") if mass.get("wall_color") is not None else v.get("wall_color", 503),
         "roof_color": mass.get("roof_color") if mass.get("roof_color") is not None else v.get("roof_color", 72),
         "style": v.get("style", "classic")}
    if step:
        b["roof_axis"] = axis
        span = w if axis == "x" else d
        if v.get("attic_window") and span >= 8*step + 4:
            b["gable_window_width"] = min(12, 4*max(1, min((span-8*step)//4, round(span/20))))
    for key in ("ground_wall", "wainscot", "frame", "trim", "gable_color", "door_color", "band", "louver_color"):
        if key in v:
            b[key] = v[key]
    if "trim" in v:
        b.setdefault("band", v["trim"])
    if "frame" in v:
        b.setdefault("door_frame", v["frame"])
    if "gable_color" in b and b["gable_color"] == v.get("wall_color"):
        b["gable_color"] = b["wall"]
    if floor_count == 1 and mass.get("wall_color") is not None and "ground_wall" in b:
        b["ground_wall"] = mass["wall_color"]
    if "glass" in v and v["glass"] in (36, 40, 43, 47):
        b["glass"] = v["glass"]
    reserved = []
    if v.get("entry") is not None and w >= 4:
        door = max(0, min(w-4, _percent_at(0, v["entry"], w)-2))
        b["doors"] = [door]
        reserved.append((door, door+4))
        if v.get("entry_transom") and heights[0] >= 29:
            b["entry_transom"] = True
    if "garage" in v:
        lo, hi = v["garage"]
        if hi <= lo or w < 4:
            raise ValueError("A garage needs a nonempty left-right span on a facade of at least four studs.")
        bay_w = min(w//2*2, max(4, _nearest((hi-lo)*w/100, 2)))
        start = max(0, min(w-bay_w, _percent_at(0, .5*(lo+hi), w)-bay_w//2))
        b["bays"] = [[start, bay_w, min(24, (heights[0]-3)//3*3)]]
        reserved.append((start, start+bay_w))
    unit = 4 if b["style"] == "classic" else 2
    front_width = min(max(unit, (w-2)//unit*unit), _nearest(w*v.get("window_width", 0)/100, unit))
    side_width = min(max(unit, (d-2)//unit*unit), _nearest(d*v.get("side_window_width", 0)/100, unit))
    b["front"] = _window_offsets(v.get("windows", []), w, reserved, front_width)
    b["side"] = _window_offsets(v.get("side_windows", []), d, [], side_width)
    b["left"] = _window_offsets(v.get("left_windows", []), d, [], side_width)
    b["back"] = []
    return b


def _porch(p, dimensions, blocks, observed):
    lo, hi = p["span"]
    rect = _rect([lo, p["front"], hi, p["back"]], dimensions, 2, 3 if p.get('sloped') else 1)
    x, y, w, d = rect
    top = max(12, 6+round(p['eave']*2.5*dimensions[2]))
    posts = p.get("posts", [lo, lo+(hi-lo)/3, hi-(hi-lo)/3, hi])
    if any(post < lo-1 or post > hi+1 for post in posts):
        raise ValueError("porch.posts uses global facade percentages inside porch.span.")
    target = x+round(w*(p['entry']-lo)/(hi-lo)) if 'entry' in p else x+w//2
    target = min(x+w-1, max(x+1, target))
    ground = [b for b in blocks if b['bottom'] == 6]
    def wall_at(xx):
        return min((b for b in ground if b['rect'][0]+2 <= xx <= b['rect'][0]+b['rect'][2]-2),
                   key=lambda b: b['rect'][1], default=None)
    visible_doors = []
    for b in ground:
        for door in b.get('doors', []):
            xx = b['rect'][0]+door+2
            if x+1 <= xx < x+w and wall_at(xx) is b:
                visible_doors.append(xx)
    entry_x = min(visible_doors, key=lambda xx: abs(xx-target)) if visible_doors else target
    wall = wall_at(entry_x)
    if not visible_doors and 'entry' in p:
        if wall is None:
            candidates = [(abs(xx-target), xx) for xx in range(x+1,x+w) if wall_at(xx) is not None]
            if not candidates:
                raise ValueError("Place the photographed porch entrance in front of an exterior wall.")
            entry_x = min(candidates)[1]
            wall = wall_at(entry_x)
        door_offset = entry_x-wall['rect'][0]-2
        wall.setdefault('doors', []).append(door_offset)
        wall.setdefault('door_frame', wall.get('frame',15))
    if wall is not None and wall['rect'][1] > y+d:
        depth = wall['rect'][1]-y
        d = 3*math.ceil(depth/3) if p.get('sloped') else depth
        rect[3] = d
    roof_color = p.get("roof_color", blocks[0]["roof_color"])
    if p.get("sloped"):
        roof = dict(kind='shed_roof', rect=rect, color=roof_color, top=top)
    else:
        roof = dict(kind='canopy', rect=rect, column=p.get('post_color', 15), color=roof_color, top=top)
    result = [roof]
    post_width = min(3, max(1, w//15), w, d)
    centers = sorted({max(x,min(x+w-post_width, x+round(w*(post-lo)/(hi-lo))-post_width//2)) for post in posts})
    split = 6 + (top-6)//3
    for post in centers:
        if post < entry_x+2 and post+post_width > entry_x-2:
            continue
        if 'base_color' in p and split > 6:
            result.append(dict(kind='box', rect=[post,y,post_width,post_width], bottom=6, top=split, color=p['base_color']))
        width = min(2, post_width)
        base = split if 'base_color' in p else 6
        if top-2 > base:
            result.append(dict(kind='box', rect=[post+(post_width-width)//2,y,width,width], bottom=base,
                               top=top-2, color=p.get('post_color', 15)))
    if p.get("rail"):
        rail_y = y + post_width//2
        for a, b in ((x, entry_x-3), (entry_x+3, x+w)):
            if b > a:
                result.append(dict(kind='box', rect=[a,rail_y,b-a,1], bottom=9,
                                   top=12, color=p.get("rail_color", p.get("post_color", 15))))
    if p.get('steps', 'steps' in observed['details']):
        result.append(dict(kind='steps', rect=[entry_x-3,y-3,6,3], bottom=3, count=3, color=p.get('base_color',71)))
    return result


def _detail(f, dimensions):
    rect = _rect(f['rect'], dimensions)
    bottom, top = f.get('bottom', 0), f['top']
    if top <= bottom:
        raise ValueError("A detail's top must exceed its bottom.")
    bottom, top = 6+round(bottom*2.5*dimensions[2]), 6+round(top*2.5*dimensions[2])
    item = dict(kind=f['kind'], rect=rect, bottom=bottom, top=max(bottom+1, top))
    if "color" in f:
        item["color"] = f["color"]
    if item["kind"] == 'balconies':
        item['levels'] = [top]
    return item


def _intersection(a, b):
    x = max(a[0], b[0])
    y = max(a[1], b[1])
    return x, y, min(a[0]+a[2], b[0]+b[2])-x, min(a[1]+a[3], b[1]+b[3])-y


def _surface(b, contact):
    """Lowest supported roof height under the intersecting footprint, in plates."""
    x, y, w, d = b["rect"]
    cx, cy, cw, cd = contact
    deck = b["bottom"] + sum(b["heights"]) + 3
    step = GABLE_STEPS.get(b["roof"])
    if step is not None:
        span, left, right = (w, cx-x, cx+cw-x) if b.get("roof_axis") == "x" else (d, cy-y, cy+cd-y)
        inward = max(0, min(left, span-right))
        return deck + 3*int(inward // step)
    if b["roof"] == "arch":
        ends = [(cx-x+.5)/w, (cx+cw-x-.5)/w]
        return deck + round(b.get("arch_rise",12) * min(math.sqrt(max(0,1-(2*t-1)**2)) for t in ends))
    if b["roof"] == "sawtooth":
        return deck + min(3*((yy-y)%9//2) for yy in range(cy,cy+cd))
    return deck


def _attach_raised(blocks):
    attached = []
    for b in sorted(blocks, key=lambda item: item["bottom"]):
        if b["bottom"] > 6:
            covers = []
            for support in attached:
                contact = _intersection(b["rect"], support["rect"])
                if contact[2] > 0 and contact[3] > 0:
                    area = contact[2]*contact[3]
                    height = _surface(support, contact)
                    covers.append((area/(1 + abs(height-b["bottom"])*.015), height))
            if not covers:
                # A dormer can be measured with its front face on the eave.
                # Move only an edge-adjacent projection onto the nearest roof plane.
                x,y,w,d = b['rect']
                nudges = []
                for support in attached:
                    sx,sy,sw,sd = support['rect']
                    _,_,xo,yo = _intersection(b['rect'], support['rect'])
                    if xo >= .45*w and -max(1,.4*d) <= yo <= 0:
                        shift = (sy-y-d//3 if y < sy else sy+sd-y-2*d//3)
                        nudges.append((abs(shift), support, [x,y+shift,w,d]))
                    if yo >= .45*d and -max(1,.4*w) <= xo <= 0:
                        shift = (sx-x-w//3 if x < sx else sx+sw-x-2*w//3)
                        nudges.append((abs(shift), support, [x+shift,y,w,d]))
                if not nudges:
                    raise ValueError("A raised volume has no supporting footprint. Place its rect on the visible host roof.")
                _, support, rect = min(nudges,key=lambda item:item[0])
                b['rect'] = rect
                covers.append((1, _surface(support,_intersection(rect,support['rect']))))
            b["bottom"] = max(covers)[1]
        attached.append(b)


def _check_connected(blocks, volumes, porch_rect):
    # Allow two studs of snapping tolerance across a shared wall. A detached annex must be visible.
    rects = [b["rect"] for b, v in zip(blocks, volumes) if b["bottom"] == 6 and not v.get("detached")]
    if len(rects) <= 1:
        return
    if porch_rect:
        rects.append(porch_rect)
    connected = {0}
    to_visit = [0]
    while to_visit:
        current = to_visit.pop()
        for i, rect in enumerate(rects):
            if i in connected:
                continue
            _, _, xo, yo = _intersection(rects[current], rect)
            if (xo >= 1 and yo >= -2) or (yo >= 1 and xo >= -2):
                connected.add(i)
                to_visit.append(i)
    if len(connected) != len(rects):
        raise ValueError("The principal building has disconnected ground-level volumes. Align a shared wall, link the actual porch, or mark a genuinely detached annex with evidence.")


def _porch_columns(f, p):
    if f["kind"] != "columns" or not p or "posts" not in p:
        return False
    lo, hi = p["span"]
    x, y, right, back = f["rect"]
    overlap_x = max(0, min(hi, right)-max(x, lo))
    overlap_y = max(0, min(p["back"], back)-max(y, p["front"]))
    # A second row on a different facade or height remains an independent feature.
    return (overlap_x >= .8*(right-x) and overlap_y >= .8*(back-y)
            and abs(y-p["front"]) <= max(1, .15*(p["back"]-p["front"]))
            and f.get("bottom",0) <= p["eave"] and abs(f["top"]-p["eave"]) <= .2*max(1,p["eave"]))


def _open_porch_mass(mass, observations, span):
    if not span or 'covered_porch' not in observations['details']:
        return False
    if mass.get('role') is not None:
        return mass['role'] == 'open_porch'
    # Older surveys occasionally counted the covered open space twice.
    # Use its own name and photographed coverage; an enclosed sunroom remains a volume.
    name = mass['name'].lower().strip()
    if not any(term in name for term in ('porch', '门廊', '敞廊', '开放前廊', '前廊')):
        return False
    if any(term in name for term in ('enclosed', 'sunroom', 'conservatory', '封闭', '阳光房')):
        return False
    left, right = mass['left'], mass['right']
    common = min(right,span[1])-max(left,span[0])
    return common > .65*max(right-left,span[1]-span[0])


def _is_dormer(v):
    evidence = v.get('evidence','').lower()
    return v.get('mount') == 'roof' or (v.get('mount') is None
                and any(word in evidence for word in ('dormer', '老虎窗', '屋面窗')))


def survey_mass_indices(plan, observations):
    """Survey ID for each design volume, including an unambiguously identified roof window."""
    masses = observations['masses']
    volumes = plan['volumes']
    span = observations.get('porch_span') or plan.get('porch',{}).get('span')
    indices = [v.get('mass') for v in volumes]
    missing = {i for i,m in enumerate(masses) if not _open_porch_mass(m,observations,span)}-set(indices)
    windows = [i for i,v in enumerate(volumes) if indices[i] is None and _is_dormer(v)]
    if len(missing) == len(windows) == 1:
        idx = next(iter(missing))
        if masses[idx].get('role') == 'dormer':
            indices[windows[0]] = idx
    return indices


def compile_photo_plan(plan, observations):
    """Translate only agent-authored measurements. No lookup by image or preset."""
    errors = []
    for error in _validator.iter_errors(plan):
        path = ".".join(map(str, error.absolute_path))
        errors.append(f"{path or 'plan'}: {error.message[:240]}")
    if errors:
        raise ValueError("\n".join(errors))
    if observations['family'] != 'blocks':
        raise ValueError("This design format applies to observations in family=blocks.")
    plan = deepcopy(plan)
    masses = [dict(m) for m in observations['masses']]
    corrected = set()
    for correction in plan.get("survey_corrections", []):
        idx = correction["mass"]
        updates = {key: value for key, value in correction.items() if key not in ("mass", "evidence")}
        if idx >= len(masses) or idx in corrected or not updates or not correction["evidence"].strip():
            raise ValueError("A survey correction requires a unique existing mass, observed difference and corrected field.")
        masses[idx].update(updates)
        corrected.add(idx)
    volumes = plan['volumes']
    referenced = survey_mass_indices(plan,observations)
    for v,idx in zip(volumes,referenced):
        if idx is not None:
            v['mass'] = idx
    indices = [idx for idx in referenced if idx is not None]
    span = observations.get('porch_span') or plan.get('porch',{}).get('span')
    open_porch = {i for i,m in enumerate(masses) if _open_porch_mass(m, observations, span)}
    required = set(range(len(masses)))-open_porch
    if len(indices) != len(set(indices)) or not required <= set(indices) <= set(range(len(masses))):
        raise ValueError(f"Reference every observed mass exactly once using mass indices 0 to {len(masses)-1}. "
                         "Describe any additional visible roof projections with evidence and omit their mass index.")
    if open_porch:
        remap = {old: new for new,old in enumerate(sorted(required))}
        volumes = [v for v in volumes if v.get('mass') not in open_porch]
        if not required or not volumes:
            raise ValueError("Identify an enclosed building behind the open porch.")
        plan['volumes'] = volumes
        for v in volumes:
            if 'mass' in v:
                v['mass'] = remap[v['mass']]
        masses = [masses[i] for i in sorted(required)]
    observations = dict(observations, masses=masses)
    for v in volumes:
        if v.get("detached") and not v.get("evidence", "").strip():
            raise ValueError("Give visible evidence for a detached annex.")
        if 'mass' not in v and (not v.get('evidence', '').strip() or v['rect'][2]-v['rect'][0] > 48):
            raise ValueError("An additional volume requires photo evidence and must be a secondary projection (up to 48% facade width).")
        mass = masses[v['mass']] if 'mass' in v else {}
        # The survey's wood color can describe the gable cladding even when
        # the measured face directly below it is explicitly built in masonry.
        if ('wall_color' in v and v['wall_color'] in plan.get('masonry_colors', [])
                and v.get('ground_wall') == v['wall_color'] and v.get('gable_color') == mass.get('wall_color')
                and v.get('gable_color') is not None and v['wall_color'] != v['gable_color']):
            mass['wall_color'] = v['wall_color']
        roof_window = mass.get('role') == 'dormer' or v.get('mount') == 'roof' or ('mass' not in v and _is_dormer(v))
        if roof_window:
            v['mount'] = 'roof'
        if roof_window and not v.get('bottom'):
            # Use the projected width to estimate just the short exposed dormer wall.
            # Exact support elevation is resolved from its host's pitched surface after snapping.
            width = v['rect'][2]-v['rect'][0]
            v['bottom'] = max(1, v['eave']-max(8,min(18,width*.8)))

    porch = plan.get('porch')
    if porch is None and 'covered_porch' in observations['details']:
        bounds = observations.get('porch_span')
        if not bounds:
            raise ValueError("Describe the observed covered porch with its span, front, back, eave and post materials.")
        ground_volumes = [v for v in volumes if not v.get('bottom')]
        if not ground_volumes:
            raise ValueError("A covered porch needs a ground-level mass.")
        front = min(v['rect'][1] for v in ground_volumes)
        first = min(ground_volumes, key=lambda v: v['rect'][1])
        mass = masses[first['mass']] if 'mass' in first else {}
        porch = dict(span=bounds, front=front-6, back=front+1,
                     eave=first['eave']/(mass.get('floors') or first.get('floors',1)))
    if porch is not None:
        plan['porch'] = porch
        if observations.get('porch_roof') in ('flat', 'sloped'):
            porch['sloped'] = observations['porch_roof'] == 'sloped'
    # An isolated roof stack changes the silhouette. Require an observation or
    # an explicit description of the pictured stack before compiling that detail.
    plan['details'] = [d for d in plan.get('details', [])
                       if d['kind'] != 'chimney' or 'chimney' in observations['details']
                       or d.get('evidence','').strip()]
    _visible_setbacks(plan, masses)
    _fit_silhouette(plan, observations)
    dimensions = _dimensions(plan, masses)
    substitutions = {}
    for v in volumes:
        if 'mass' in v and "wall_color" in v:
            color = masses[v['mass']].get('wall_color')
            if color is not None:
                substitutions.setdefault(v['wall_color'], set()).add(color)
    blocks, marked = [], {}
    for v in volumes:
        mass = masses[v['mass']] if 'mass' in v else {}
        if 'mass' not in v and len(substitutions.get(v.get("wall_color"), [])) == 1:
            mass = dict(wall_color=next(iter(substitutions[v["wall_color"]])))
        block = _volume(v, mass, dimensions)
        blocks.append(block)
        if 'mass' in v:
            marked[v['mass']] = block
    _attach_raised(blocks)
    features = [_detail(item, dimensions) for item in plan.get('details', []) if not _porch_columns(item, porch)]
    porch_features = _porch(porch, dimensions, blocks, observations) if porch is not None else []
    _check_connected(blocks, volumes, porch_features[0]['rect'] if porch_features else None)
    features.extend(porch_features)
    rects = [item['rect'] for item in blocks+features]
    size = [max(8, max(r[0]+r[2] for r in rects) + 5), max(8, max(r[1]+r[3] for r in rects) + 4)]
    spec = dict(family="blocks", size=size, blocks=blocks, features=features)
    for key in ('masonry_colors', 'masonry_accents'):
        if key in plan:
            spec[key] = plan[key]
    def check(spec):
        # Extra dormers supplement the survey; compare its measured primary masses in survey order.
        check_grounding(dict(spec, blocks=[marked[i] for i in range(len(masses))]), observations)
    return validate_parameters(spec, check_plan=check)
