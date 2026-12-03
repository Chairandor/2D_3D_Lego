"""Build standard LDraw parts from validated architectural parameter JSON."""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from ._atrium import Atrium
from ._blocks import Building
from ._ldraw import LIBRARY, export_glb, palette, resolve
from .schema import validate_parameters


def _write_model(parts, output):
    lines = ["0 FILE building.ldr", "0 Architectural LEGO model", "0 Name: building.ldr",
             "0 Author: Parametric architecture generator"]
    last_stage = None
    for part in sorted(parts, key=lambda p: -p["position"][1]):
        stage = int(-part["position"][1] // 72)
        if last_stage is not None and stage != last_stage:
            lines.append("0 STEP")
        last_stage = stage
        transform = " ".join(f"{value:.9g}" for value in part["position"]+part["matrix"])
        lines.append(f"1 {part['color']} {transform} {part['part']}.dat")
    lines.append("0 NOFILE")
    output.write_text("\n".join(lines)+"\n", encoding="utf-8")


def _write_attribution(names, output):
    visited = set()
    rows = ["Geometry from the LDraw Parts Library, https://www.ldraw.org/",
            "LDraw is a trademark of the Estate of James Jessiman."]
    pending = [name+".dat" for name in names]
    while pending:
        path = resolve(pending.pop())
        if path in visited:
            continue
        visited.add(path)
        lines = path.read_text(errors="replace").splitlines()
        rows.extend(["", str(path.relative_to(LIBRARY))])
        rows.extend(line for line in lines if line.startswith(("0 Author:", "0 !LICENSE")))
        for line in lines:
            words = line.split()
            if words and words[0] == "1":
                pending.append(" ".join(words[14:]))
    output.write_text("\n".join(rows)+"\n", encoding="utf-8")


def build(spec: dict, output_dir: Path, *, include_glb=True) -> dict:
    """Populate a new job directory. Publish summary.json after all files are ready."""
    # Earlier design files include descriptive metadata. Strip only recognized legacy
    # fields, then subject the complete geometry to the same bounds as a fresh job.
    if isinstance(spec, dict) and "family" not in spec:
        if {"asset", "size", "blocks"} <= spec.keys():
            ignore = {"asset", "reference_review", "interpretation_notes", "key_features"}
            spec = {"family": "blocks", **{k: v for k,v in spec.items() if k not in ignore}}
        elif {"wing_bottom_z", "top_atrium_halfwidth", "roof_z"} <= spec.keys():
            ignore = {"name", "source", "units", "assumptions"}
            spec = {"family": "louver_atrium", **{k: v for k,v in spec.items() if k not in ignore}}
    spec = validate_parameters(spec)
    if not (LIBRARY / "LDConfig.ldr").is_file():
        raise FileNotFoundError("Set LDRAW_LIBRARY to an LDraw library containing LDConfig.ldr, parts/ and p/.")
    output_dir = Path(output_dir).resolve()
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    if output_dir.exists() and (not output_dir.is_dir() or any(output_dir.iterdir())):
        raise FileExistsError("Select a new or empty output directory for this build.")
    parts = (Building(spec) if spec["family"] == "blocks" else Atrium(spec)).run()
    counts = Counter((p["part"], p["color"]) for p in parts)
    colors = palette()
    summary = {"family": spec["family"], "part_count": len(parts), "part_color_combinations": len(counts),
               "physical_stability_certified": False}
    # Stage beside the destination. rename() publishes every artifact in one step,
    # and cannot replace a nonempty result from a concurrent job.
    with TemporaryDirectory(dir=output_dir.parent, prefix=".build-") as work:
        stage = Path(work) / "output"
        stage.mkdir()
        (stage/"parameters.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
        _write_model(parts, stage/"model.mpd")
        with (stage/"bom.csv").open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(["part", "color_code", "color_name", "quantity"])
            for (part, color), count in sorted(counts.items()):
                writer.writerow([part, color, colors[color][0], count])
        if include_glb:
            from .preview import render_front
            render_front(parts, stage / "front.png")
            export_glb(parts, stage/"model.glb")
            _write_attribution(sorted({p["part"] for p in parts}), stage/"ldraw-attribution.txt")
        marker = stage/"summary.json"
        marker.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        stage.replace(output_dir)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--no-glb", action="store_true")
    args = parser.parse_args()
    spec = json.loads(args.spec.read_text(encoding="utf-8"))
    print(json.dumps(build(spec, args.out, include_glb=not args.no_glb)))


if __name__ == "__main__":
    main()
