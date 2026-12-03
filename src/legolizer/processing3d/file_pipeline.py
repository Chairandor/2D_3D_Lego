"""三条可追溯文件流水线：STL、单色点云、彩色点云 → legolization。"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import platform
import secrets
import shutil
import time
import traceback

import numpy as np
import open3d as o3d

from legolizer.constants import DEFAULT_PROJECT_DIR, STUD_PITCH_MM, BRICK_HEIGHT_MM
from legolizer.integrations.backend import run_strict_backend
from legolizer.integrations.legolization import run_layout_preview
from legolizer.processing3d.conversion import reconstruct_poisson_local
from legolizer.processing3d.mesh import cleanup_mesh, mesh_stats, normalize_mesh, read_mesh, write_mesh
from legolizer.processing3d.orientation import orientation_matrix, score_mesh_orientations
from legolizer.processing3d.colors import COMMON_LDRAW_COLORS, TEXTURE_LDRAW_COLORS, TIKO_LDRAW_COLORS
from legolizer.processing3d.texturing import bake_uv_atlas, export_preview_glb, split_vertex_fans, transfer_point_colors, uv_atlas_info
from legolizer.processing3d.texture_voxels import (TIKO_COLOR_HASHES, UV_BUNDLE_FILES, archived_tiko_assets,
                                                  archived_tiko_mesh, color_from_uv)
from legolizer.processing3d.voxel import mesh_to_voxel


from legolizer.processing3d.flow_config import FLOWS, POINT_CLOUD_MESH_PROFILE, TIKO_EXPOSURE_STOPS, validate_options


BRICK_VOXEL_MM = (STUD_PITCH_MM, STUD_PITCH_MM, BRICK_HEIGHT_MM)


def atomic_json(path: Path, value: dict) -> None:
    """用唯一临时文件和有限重试写状态，兼容 Windows 文件扫描锁。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".{secrets.token_hex(6)}.tmp")
    try:
        temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        for attempt in range(8):
            try:
                temporary.replace(path)
                return
            except PermissionError:
                if attempt == 7:
                    raise
                time.sleep(.05 * (attempt + 1))
    finally:
        temporary.unlink(missing_ok=True)




def _cloud_stats(cloud: o3d.geometry.PointCloud) -> dict:
    points = np.asarray(cloud.points)
    if len(points) < 10 or not np.isfinite(points).all():
        raise ValueError("点云需要至少 10 个有限点")
    return dict(points=len(points), has_colors=cloud.has_colors(), has_normals=cloud.has_normals(),
                extent_mm=np.ptp(points, axis=0).tolist(), finite=True)


def _reuse_geometry(state: dict, checkpoint: Path | None, target: str | None) -> dict[str, Path]:
    """Reuse only the compatible, completed prerequisites of the requested stage."""
    if checkpoint is None:
        return {}
    checkpoint = checkpoint.resolve()
    try:
        previous = json.loads((checkpoint / "pipeline3d.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if previous.get("flow") != state["flow"] or previous.get("source_sha256") != state["source_sha256"]:
        return {}
    old_options = previous.get("options", {})
    completed = {row["id"]: row for row in previous.get("stages", []) if row["status"] == "complete"}
    report = previous.get("report", {})
    coordinate_keys = ("source_to_processing", "source_up_axis", "source_unit_mm", "unit", "up_axis", "orientation", "color_policy")
    coordinates = previous.get("coordinates", {})
    requirements = (
        ("source", ("source_unit_mm", "source_up_axis"), ("original", "source"), ("source", "instance_extraction")),
        ("mesh", () if state["flow"] == "stl" else ("poisson_depth", "density_quantile"),
         ("mesh_ply",), ("mesh", "reconstruction", "color_transfer")),
        ("texture", (), ("texture", "atlas", "obj"), ("texture",)),
    )
    files = {}
    reused = []
    for name, options, required, reports in requirements:
        if name == target or name not in completed or any(old_options.get(key) != state["options"][key] for key in options):
            break
        assets = [asset for asset in previous.get("assets", []) if asset["stage"] == name]
        paths = {asset["id"]: Path(asset["path"]).resolve() for asset in assets}
        valid = {key for key, path in paths.items() if path.is_relative_to(checkpoint.parent) and path.is_file()}
        if not set(required) <= valid or name not in report:
            break
        if name == "source" and not all(key in coordinates for key in coordinate_keys):
            break
        if name == "texture":
            info = report["texture"]
            if not all((paths["atlas"].parent / info[key]).is_file() for key in ("obj", "texture")):
                break
        state["assets"].extend(asset for asset in assets if asset["id"] in valid)
        state["report"].update({key: report[key] for key in reports if key in report})
        next(stage for stage in state["stages"] if stage["id"] == name).update(completed[name])
        files.update({key: paths[key] for key in valid})
        reused.append(name)
    if reused:
        state["coordinates"] = {key: coordinates[key] for key in coordinate_keys}
        state["continued_from"] = str(checkpoint)
        state["reused_stages"] = reused
    return files


def run_pipeline(source: Path, output: Path, flow: str, options: dict,
                 *, prepare_only: bool = False, layout_only: bool = False, project_dir: Path = DEFAULT_PROJECT_DIR,
                 target_stage: str | None = None, checkpoint: Path | None = None) -> dict:
    """处理原文件副本、输出各阶段预览、颜色资产、体素和后端审计。"""
    options = validate_options(flow, options)
    if prepare_only and layout_only:
        raise ValueError("请选择几何预览或 LEGO 布局预览")
    if target_stage is not None and (target_stage not in {"mesh", "texture", "lego"}
                                     or (target_stage == "texture" and flow != "ply_color")
                                     or prepare_only or layout_only):
        raise ValueError("请选择当前路径可执行的转换阶段")
    if layout_only and options["duration_seconds"] is None:
        raise ValueError("快速布局接口需要指定运行时限")
    requested_studs = options["target_width_studs"]
    layout_studs = min(requested_studs, 24) if layout_only else requested_studs
    source, output = source.resolve(), output.resolve()
    if not source.is_file():
        raise ValueError(f"输入不存在：{source}")
    if source.suffix.lower() != (".stl" if flow == "stl" else ".ply"):
        raise ValueError("文件格式与所选转换路径不符")
    if output.exists() and any(output.iterdir()):
        raise ValueError(f"输出目录必须为空：{output}")
    if flow != "stl":
        with source.open("rb") as stream:
            header = stream.read(16384).split(b"end_header", 1)[0]
        if b"element face " in header and b"element face 0" not in header:
            raise ValueError("这份 PLY 是 Mesh，请选择点云 PLY；当前两条 PLY 路径用于点云重建")
    output.mkdir(parents=True, exist_ok=True)
    stages = [dict(id="source", label="原始 STL" if flow == "stl" else "原始点云", status="pending"),
              dict(id="mesh", label="网格清理" if flow == "stl" else "改进 Poisson 表面重建", status="pending")]
    if flow == "ply_color":
        stages.append(dict(id="texture", label="颜色传递与 UV 贴图", status="pending"))
    stages.extend([dict(id="voxel", label="定尺与彩色体素", status="pending"),
                   dict(id="lego", label="legolization 求解", status="pending"),
                   dict(id="assembly", label="装配步骤", status="pending")])
    state = dict(version=1, flow=flow, title=FLOWS[flow]["label"], source=str(source),
                 source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(), options=options,
                 status="running", started=time.time(), ended=None, stages=stages, assets=[],
                 report={}, output=str(output), message="读取输入", random_seed=0,
                 versions=dict(python=platform.python_version(), open3d=o3d.__version__, numpy=np.__version__))
    if target_stage:
        state["target_stage"] = target_stage
    is_color = flow == "ply_color"
    is_tiko = is_color and state["source_sha256"] in TIKO_COLOR_HASHES
    preset = archived_tiko_assets(Path(__file__).resolve().parents[3], state["source_sha256"], options) if is_tiko else None

    def save():
        atomic_json(output / "pipeline3d.json", state)

    def stage(key, status="running", **detail):
        row = next(s for s in stages if s["id"] == key)
        row.update(status=status, **detail)
        state["message"] = row["label"]
        save()
        print(f"[{key}] {status}: {row['label']}", flush=True)

    def asset(key, label, path, kind, stage_id, **detail):
        state["assets"].append(dict(id=key, label=label, path=str(path), kind=kind, stage=stage_id, **detail))
        save()

    def finish_stage(label: str) -> dict:
        state.update(status="stage_complete", ended=time.time(), message=label + "已完成")
        save()
        return state

    try:
        cached = _reuse_geometry(state, checkpoint, target_stage)
        raw = None
        if "source" in cached:
            original = cached["original"]
            transform_info = state["coordinates"]
            source_matrix = np.asarray(transform_info["source_to_processing"])
            atomic_json(output / "transform.json", transform_info)
        else:
            stage("source")
            original = output / "source" / ("original" + source.suffix.lower())
            original.parent.mkdir(parents=True)
            shutil.copy2(source, original)
            asset("original", "原文件下载", original, "file", "source")
            unit = options["source_unit_mm"]
            axis = options["source_up_axis"]
            orientation = {"selection_source": "user_manual", "selected_axis": axis}
            if flow == "stl":
                raw = read_mesh(original)
                if axis == "auto":
                    orientation = score_mesh_orientations(raw)
                    if orientation["ambiguous"]:
                        raise ValueError("无法可靠自动确定朝向，请手动选择源上轴")
                    axis = orientation["selected_axis"]
                    orientation["selection_source"] = "geometry_auto"
                source_matrix = orientation_matrix(axis)
                source_matrix[:3, :3] *= unit
                raw.transform(source_matrix)
                stats = mesh_stats(raw)
                preview = export_preview_glb(raw, output / "source" / "original_preview.glb")
                asset("source", "原始 STL", preview, "mesh", "source", stats=stats,
                      note="原始几何，仅换算单位和显示上轴；原文件独立保留")
            else:
                raw = o3d.io.read_point_cloud(str(original))
                stats = _cloud_stats(raw)
                if flow == "ply_color" and not raw.has_colors():
                    raise ValueError("有色 PLY 路径需要 RGB；这份点云没有颜色，请选择无色路径")
                source_matrix = orientation_matrix(axis)
                source_matrix[:3, :3] *= unit
                raw.transform(source_matrix)
                if flow == "ply_plain":
                    raw.colors = o3d.utility.Vector3dVector(np.empty((0, 3)))
                stats = {**_cloud_stats(raw), "source_has_colors": stats["has_colors"],
                         "color_policy": "preserve" if flow == "ply_color" else "ignore"}
                points_path = output / "source" / "points_mm.ply"
                if not o3d.io.write_point_cloud(str(points_path), raw):
                    raise RuntimeError("点云副本写出失败")
                asset("source", "原始彩色点云" if flow == "ply_color" else "原始点云（单色路径）",
                      points_path, "points", "source", stats=stats,
                      note="此路径忽略原文件 RGB" if flow == "ply_plain" and stats["source_has_colors"] else "保留输入 RGB" if flow == "ply_color" else "无色点云")
            state["report"]["source"] = stats
            if flow == "ply_color":
                extraction = source.with_suffix(".json")
                if extraction.is_file() and extraction.stat().st_size <= 16384:
                    try:
                        origin = json.loads(extraction.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        origin = None
                    if (isinstance(origin, dict) and origin.get("method") == "openmask3d"
                            and origin.get("path") == str(source) and origin.get("points") == stats["points"]):
                        state["report"]["instance_extraction"] = origin
            transform_info = dict(source_to_processing=source_matrix.tolist(), source_up_axis=axis,
                                  source_unit_mm=unit, unit="mm", up_axis="z", orientation=orientation,
                                  color_policy=stats.get("color_policy", "single"))
            state["coordinates"] = transform_info
            atomic_json(output / "transform.json", transform_info)
            stage("source", "complete", stats=stats)
        if "mesh_ply" in cached:
            mesh_path = cached["mesh_ply"]
            mesh = read_mesh(mesh_path)
        else:
            if raw is None:
                if flow == "stl":
                    raw = read_mesh(original)
                    raw.transform(source_matrix)
                else:
                    raw = o3d.io.read_point_cloud(str(cached["source"]))
            stage("mesh")
            mesh_dir = output / "mesh"
            mesh_dir.mkdir()
            mesh_path = mesh_dir / "reconstructed_mm.ply"
            if flow == "stl":
                mesh = o3d.geometry.TriangleMesh(raw)
                cleanup_mesh(mesh)
                write_mesh(mesh_path, mesh)
            else:
                if preset:
                    mesh, removed = archived_tiko_mesh(preset[0])
                    reconstruction = dict(method="saved-poisson", mesh_source=str(preset[0]), removed_faces=removed,
                                          poisson_depth=options["poisson_depth"], density_quantile=options["density_quantile"])
                else:
                    o3d.utility.random.seed(0)
                    mesh, reconstruction = reconstruct_poisson_local(
                        raw, poisson_depth=options["poisson_depth"], density_quantile=options["density_quantile"])
                    if is_color:
                        mesh = split_vertex_fans(cleanup_mesh(mesh))
                state["report"]["reconstruction"] = dict(reconstruction, profile=POINT_CLOUD_MESH_PROFILE)
                if is_color:
                    state["report"]["color_transfer"] = transfer_point_colors(mesh, raw)
                else:
                    mesh.vertex_colors = o3d.utility.Vector3dVector(np.empty((0, 3)))
                write_mesh(mesh_path, mesh)
            mesh_info = mesh_stats(mesh)
            mesh_view = export_preview_glb(mesh, mesh_dir / "mesh_preview.glb")
            write_mesh(mesh_dir / "mesh_mm.stl", mesh)
            asset("mesh", "彩色重建 Mesh" if flow == "ply_color" else "处理后 Mesh", mesh_view, "mesh", "mesh", stats=mesh_info)
            asset("mesh_ply", "Mesh PLY 下载", mesh_path, "file", "mesh")
            asset("mesh_stl", "Mesh STL 下载（不含颜色）", mesh_dir / "mesh_mm.stl", "file", "mesh")
            state["report"]["mesh"] = mesh_info
            stage("mesh", "complete", stats=mesh_info)
        if target_stage == "mesh":
            return finish_stage("Mesh")
        if is_color:
            if "atlas" in cached:
                texture_dir = cached["atlas"].parent
                texture_info = state["report"]["texture"]
            else:
                stage("texture")
                texture_dir = output / "texture"
                if preset:
                    texture_dir.mkdir()
                    for name in UV_BUNDLE_FILES:
                        shutil.copy2(preset[1] / name, texture_dir / name)
                    texture_info = uv_atlas_info(mesh, texture_dir)
                    texture_info["archived_from"] = str(preset[1])
                else:
                    texture_info = bake_uv_atlas(mesh, texture_dir)
                state["report"]["texture"] = texture_info
                asset("texture", "UV 贴图 Mesh", texture_dir / texture_info["glb"], "mesh", "texture",
                      note=texture_info["note"], stats={"atlas": texture_info["atlas_size"]})
                asset("atlas", "点云 RGB 烘焙贴图", texture_dir / texture_info["texture"], "image", "texture")
                asset("obj", "带贴图 OBJ 资源包", texture_dir / texture_info["archive"], "file", "texture")
                stage("texture", "complete", stats=texture_info)
            if target_stage == "texture":
                return finish_stage("贴图")
        if prepare_only:
            state.update(status="prepared", ended=time.time(), message="几何已准备，可开始求解 LEGO")
            save()
            return state
        stage("voxel")
        normalized, transform = normalize_mesh(mesh, layout_studs * STUD_PITCH_MM)
        write_mesh(output / "normalized_mesh.ply", normalized)
        if is_color:
            normalized.vertex_colors = o3d.utility.Vector3dVector()
        volume = mesh_to_voxel(normalized, BRICK_VOXEL_MM, fill="orthographic", source=str(mesh_path))
        colors = COMMON_LDRAW_COLORS
        if is_color:
            colors = TIKO_LDRAW_COLORS if is_tiko else TEXTURE_LDRAW_COLORS
            exposure = options["palette_exposure_stops"]
            if exposure is None:
                exposure = TIKO_EXPOSURE_STOPS if is_tiko else 0.
            volume = color_from_uv(volume, transform, texture_dir / texture_info["obj"], texture_dir / texture_info["texture"],
                                   colors, exposure, keep_largest=bool(preset))
            state["report"]["lego_color"] = dict(method="closest-face-barycentric-uv-bilinear-png", exposure_stops=exposure,
                                                  palette="tiko" if is_tiko else "general", interior="unconstrained")
        volume.save(output / "source_occupancy.npz")
        palette = {c.code: c.rgb for c in colors}
        visible = volume.occupancy & (volume.colors >= 0) if is_color else volume.occupancy
        occupied = np.argwhere(visible)
        occupied_cells = int(volume.occupancy.sum())
        codes = volume.colors[visible] if volume.colors is not None else np.full(len(occupied), options["color"])
        voxel_view = dict(centers=(np.asarray(volume.origin_mm) + (occupied + .5) * np.asarray(volume.voxel_size_mm)).tolist(),
                          size=list(volume.voxel_size_mm), colors=[palette.get(int(c), (160, 165, 169)) for c in codes])
        atomic_json(output / "voxel_preview.json", voxel_view)
        transform_info = dict(transform_info, source_to_normalized=(transform @ source_matrix).tolist(),
                              target_width_studs=layout_studs, voxel_size_mm=list(BRICK_VOXEL_MM))
        state["coordinates"] = transform_info
        atomic_json(output / "transform.json", transform_info)
        voxel_note = "预览从贴图取色的表面格，内部格由求解器自由配色" if is_color else "求解使用这些实体占用格"
        asset("voxel", "贴图取色体素" if is_color else "求解输入体素", output / "voxel_preview.json", "voxel", "voxel",
              stats={"占用格": occupied_cells, "预览格": len(occupied), "颜色数": len(np.unique(codes))}, note=voxel_note)
        asset("voxel_npz", "体素 NPZ 下载", output / "source_occupancy.npz", "file", "voxel")
        state["report"]["voxel"] = dict(shape=list(volume.occupancy.shape), occupied_cells=occupied_cells,
                                               color_count=len(np.unique(codes)), semantic=volume.semantic)
        stage("voxel", "complete", stats=state["report"]["voxel"])
        stage("lego")
        if layout_only:
            summary = run_layout_preview(volume, output / "solver", project_dir, options["duration_seconds"], options["color"])
            summary.update(requested_width_studs=requested_studs, preview_width_studs=layout_studs)
            state["report"]["legolization"] = summary
            asset("lego", f"快速布局预览 · {layout_studs} studs", Path(summary["model_path"]), "lego", "lego",
                  stats={"零件": summary["brick_count"], "连通块": summary["components"], "悬空件": summary["floating"]},
                  note="已生成砖块布局。稳定性与装配审计尚未执行。")
            stage("lego", "complete", stats=summary)
            stage("assembly", "skipped")
            state.update(status="preview", ended=time.time(), message=f"{layout_studs} studs 布局已生成，稳定性与装配尚未验证")
            save()
            return state
        summary = run_strict_backend(volume, output / "solver", quality=options["quality"], support_mode="table",
                                     hollow=False, project_dir=project_dir, duration_seconds=options["duration_seconds"],
                                     color=options["color"],
                                     placement_strategy="fast" if options["quality"] == "direct" else None,
                                     instruction_mode=options["instruction_mode"])
        state["report"]["legolization"] = summary
        if summary["model_path"]:
            model = Path(summary["model_path"])
            asset("lego", "legolization LEGO", model, "lego", "lego", stats={
                "零件": summary["brick_count"], "步骤": summary["instruction_step_count"]},
                note="装配判定以原始报告为准")
        else:
            candidates = list((output / "solver/legolization/work").glob("pending/*/model.ldr"))
            if candidates:
                candidate = candidates[0]
                asset("lego_candidate", "未发布候选（未认证）", candidate, "lego", "lego",
                      note="后端未发布合法成品；仅供检查，不代表可拼或稳定")
        asset("bundle", "后端原始报告", Path(summary["bundle_path"]), "file", "lego")
        for key, relative, label in (("bom", "bom/bom.json", "BOM 零件清单"),
                                     ("audit", "instructions/audit.json", "装配审计报告")):
            path = Path(summary["bundle_path"]).parent / relative
            if path.is_file():
                asset(key, label, path, "file", "assembly")
        stage("lego", "complete" if summary["bundle_status"] == "complete" else "partial", stats=summary)
        stage("assembly", "complete" if summary["instructions_status"] == "complete" and summary["instruction_audit_valid"] is True else "partial",
              stats={"steps": summary["instruction_step_count"], "audit_valid": summary["instruction_audit_valid"],
                     "instructions_status": summary["instructions_status"]})
        state.update(status="complete" if summary["bundle_status"] == "complete" else "partial",
                     ended=time.time(), message="求解完成" if summary["bundle_status"] == "complete" else "已有部分结果，请检查装配判定")
        save()
        return state
    except Exception as exc:
        for row in stages:
            if row["status"] == "running":
                row.update(status="failed", error=str(exc))
        state.update(status="failed", ended=time.time(), message=str(exc))
        save()
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--flow", choices=FLOWS, required=True)
    parser.add_argument("--options", default="{}")
    parser.add_argument("--project-dir", type=Path, default=DEFAULT_PROJECT_DIR)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--prepare-only", action="store_true")
    mode.add_argument("--layout-only", action="store_true")
    mode.add_argument("--target-stage", choices=("mesh", "texture", "lego"))
    parser.add_argument("--continue-from", type=Path)
    args = parser.parse_args()
    try:
        result = run_pipeline(args.source, args.output, args.flow, json.loads(args.options),
                              prepare_only=args.prepare_only, layout_only=args.layout_only, project_dir=args.project_dir,
                              target_stage=args.target_stage, checkpoint=args.continue_from)
        print(json.dumps(dict(status=result["status"], output=str(args.output)), ensure_ascii=False))
        return 0 if result["status"] in {"complete", "prepared", "preview", "stage_complete"} else int(result["report"].get("legolization", {}).get("exit_code", 3))
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
