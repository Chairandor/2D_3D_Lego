"""Describe visible architecture before planning, and check that the plan represents it."""
from itertools import combinations

from jsonschema import Draft7Validator

from .schema import COLORS, GABLE_STEPS, array, choice, fields, integer, tuple_of


def nullable(rule):
    return {"anyOf": [rule, {"type": "null"}]}


color = nullable(choice(*COLORS))
text = {"type": "string", "minLength": 1, "maxLength": 1500}
percent = {"type": "number", "minimum": 0, "maximum": 100}
mass_fields = {
    "name": text, "left": percent, "right": percent,
    "depth": choice("front", "middle", "rear", "unknown"),
    "floors": nullable(integer(1, 24)), "wall_color": color, "roof_color": color,
    "roof": choice("front_gable", "side_gable", "gable", "flat", "arch", "sawtooth", "unknown"),
}
DETAILS = ("covered_porch", "dormer", "chimney", "balcony", "garage_door", "columns", "steps")
OBSERVATION_SCHEMA = fields(["family", "view", "description", "masses", "details"], {
    "family": choice("blocks", "louver_atrium"),
    "view": choice("front", "front_left", "front_right", "oblique"),
    "description": text,
    "masses": array(fields(list(mass_fields), {
        **mass_fields, "peak_height": nullable(percent),
        "attic_window": {"type": "boolean"}, "evidence": text,
        "role": choice("enclosed", "open_porch", "dormer"),
    }), 0, 16),
    "details": {"type": "array", "items": choice(*DETAILS), "maxItems": len(DETAILS), "uniqueItems": True},
    "porch_span": nullable(tuple_of(percent, percent)),
    "porch_roof": choice("sloped", "flat", "unknown"),
    "porch_posts": nullable(integer(0, 20)),
    "facade_ratio": nullable({"type": "number", "exclusiveMinimum": 0, "maximum": 200}),
    "fin_color": color, "glass_color": color,
})
_validator = Draft7Validator({**OBSERVATION_SCHEMA, 'properties': {
    **OBSERVATION_SCHEMA['properties'],
    'silhouette': fields(['projected_width_over_height', 'skyline'], {
        'projected_width_over_height': {'type': 'number', 'exclusiveMinimum': 0},
        'skyline': array(tuple_of(percent, percent), 19, 19),
    }),
}})


def validate_observations(data):
    problem = next(_validator.iter_errors(data), None)
    if problem:
        path = ".".join(map(str, problem.absolute_path))
        raise ValueError(f"Observations {path}: {problem.message[:240]}")
    if data["family"] == "blocks" and not data["masses"]:
        raise ValueError("Describe the visible primary building masses.")
    porch = data.get("porch_span")
    if porch is not None and (porch[0] >= porch[1] or "covered_porch" not in data["details"]):
        raise ValueError("porch_span should cover a left-to-right interval of the observed covered porch.")
    for mass in data["masses"]:
        if not mass["right"] > mass["left"]:
            raise ValueError(f"Observed mass {mass['name']}: right must exceed left.")
    return data


def check_grounding(spec, observations):
    """Compare the proposed facade with measurements made before the model saw the building grammar."""
    if spec["family"] != observations["family"]:
        raise ValueError(f"The observed facade requires family={observations['family']}.")
    problems = []
    if spec["family"] == "louver_atrium":
        for key, default in (("fin_color", 134), ("glass_color", 43)):
            observed = observations.get(key)
            if observed is not None and spec.get(key, default) != observed:
                problems.append(f"{key} should use observed LDraw color {observed}.")
        ratio = observations.get("facade_ratio")
        if ratio and observations["view"] == "front" and abs(spec["width"] / spec["roof_z"] / ratio - 1) > .35:
            problems.append(f"Width divided by height should approximate the visible facade ratio {ratio}.")
    else:
        problems.extend(_block_differences(spec, observations))
    if problems:
        raise ValueError("Plan differs from the photo observations: " + " ".join(problems))


def _block_differences(spec, observations):
    blocks, masses = spec["blocks"], observations["masses"]
    if len(blocks) != len(masses):
        return [f"Use one block for each of the {len(masses)} observed structural masses, in observation order. "
                "Keep projecting dormers as small raised blocks; porch roofs or rails use features."]
    differences = []
    xmin = min(b["rect"][0] for b in blocks)
    xmax = max(b["rect"][0] + b["rect"][2] for b in blocks)
    span = xmax - xmin
    for index, (b, m) in enumerate(zip(blocks, masses)):
        label = f"blocks[{index}] ({m['name']})"
        floor_count = len(b["heights"]) if "heights" in b else b.get("floors", 1)
        if m["floors"] is not None and floor_count != m["floors"]:
            differences.append(f"{label} has {m['floors']} visible storeys.")
        visible_wall = "ground_wall" if floor_count == 1 and "ground_wall" in b else "wall"
        for key, observed, default in ((visible_wall, m["wall_color"], 503), ("roof_color", m["roof_color"], 72)):
            if observed is not None and b.get(key, default) != observed:
                differences.append(f"{label}.{key} should use observed color {observed}.")
        roof = b.get("roof", "flat")
        seen_roof = m["roof"]
        if seen_roof in ("gable", "front_gable", "side_gable"):
            axis = {"front_gable": "x", "side_gable": "y"}.get(seen_roof)
            if roof not in GABLE_STEPS or axis and b.get("roof_axis", "y") != axis:
                differences.append(f"{label} needs a gabled roof" + (f" with roof_axis={axis}." if axis else "."))
        elif seen_roof != "unknown" and roof != seen_roof:
            differences.append(f"{label} needs a {seen_roof} roof.")
        x, y, w, d = b["rect"]
        if x < 0 or y < 0 or x + w > spec["size"][0] or y + d > spec["size"][1]:
            differences.append(f"Expand the base or shift {label} so the entire body fits on it.")
        if observations["view"] == "front":
            left, right = 100 * (x-xmin) / span, 100 * (x+w-xmin) / span
            if abs(left-m["left"]) > 23 or abs(right-m["right"]) > 23:
                differences.append(f"{label} should span roughly {m['left']}%–{m['right']}% of the facade.")
    for i, j in combinations(range(len(masses)), 2):
        near, far = (i, j) if masses[i]["depth"] == "front" else (j, i)
        a, b = masses[near], masses[far]
        if a["depth"] == "front" and b["depth"] == "rear" and blocks[near]["rect"][1] >= blocks[far]["rect"][1]:
            differences.append(f"Set front edge y of blocks[{near}] ahead of blocks[{far}], preserving the observed setback.")
        if observations["view"] == "front" and min(a["right"], b["right"]) - max(a["left"], b["left"]) > 18:
            x1, _, w1, _ = blocks[near]["rect"]
            x2, _, w2, _ = blocks[far]["rect"]
            if min(x1+w1, x2+w2) <= max(x1, x2):
                differences.append(f"The visible spans of blocks[{near}] and blocks[{far}] overlap; stagger their fronts in depth.")
    roof_features = [f for f in spec.get("features", []) if f["kind"] in ("canopy", "shed_roof")]
    details = observations["details"]
    if "covered_porch" in details and not roof_features:
        differences.append("The photographed covered porch needs either a canopy or a shed_roof with posts.")
    porch = observations.get("porch_span")
    if porch is not None and roof_features and observations["view"] == "front":
        left = min(f["rect"][0] for f in roof_features)
        right = max(f["rect"][0] + f["rect"][2] for f in roof_features)
        if max(abs(100*(left-xmin)/span-porch[0]), abs(100*(right-xmin)/span-porch[1])) > 22:
            differences.append(f"Match the observed porch coverage ({porch[0]}% to {porch[1]}% of facade).")
    has_bay = any(b.get("bays") or b.get("side_bays") for b in blocks)
    if ("garage_door" in details) != has_bay:
        differences.append("Use garage bays only when the observations include a visible garage_door; match its mass.")
    return differences
