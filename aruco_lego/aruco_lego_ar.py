"""Marker-based Lego AR: OpenCV ArUco + Trimesh + Pyrender.

Quick start:
  pip install opencv-contrib-python numpy trimesh pyrender 'pyglet<2'
  python aruco_lego_ar.py
  python aruco_lego_ar.py --model lego.glb --up-axis y

Print aruco_id0.png and measure its outer black-square edge. By default
it should be 0.06 m (6 cm). Use --marker-size to specify actual size.

Optional calibration.npz must contain K (3x3) and dist (distortion).
It should be calibrated for the same video resolution/focus setting.
"""
import argparse
import json
import os
import time
from pathlib import Path

import cv2
import numpy as np
import trimesh

# In Ubuntu/headless environments, set PYOPENGL_PLATFORM=egl BEFORE import pyrender.
import pyrender
from board_scene import BoardScene, board_lighting
from ldraw_mesh import load_ldraw
from gesture_control import ModelRotation, SkeletonGestureTracker
from easter_pose import EasterPose, centered_pose
from camera_source import open_camera

ARUCO_DICT = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
CV_TO_GL = np.diag([1.0, -1.0, -1.0, 1.0])
LDU_METERS = 0.0004


def create_marker(path: Path):
    marker = cv2.aruco.generateImageMarker(ARUCO_DICT, 0, 600)
    marker = cv2.copyMakeBorder(marker, 75, 75, 75, 75,
                                cv2.BORDER_CONSTANT, value=255)
    cv2.imwrite(str(path), marker)


def demo_brick():
    # Simple 2x4 brick in METERS, resting on z=0.
    body = trimesh.creation.box(extents=(0.08, 0.04, 0.018))
    body.apply_translation([0, 0, 0.009])
    meshes = [body]
    for x in (-0.03, -0.01, 0.01, 0.03):
        for y in (-0.01, 0.01):
            stud = trimesh.creation.cylinder(radius=0.006, height=0.004, sections=24)
            stud.apply_translation([x, y, 0.020])
            meshes.append(stud)
    for mesh in meshes:
        mesh.visual.vertex_colors = np.array([210, 45, 50, 255], dtype=np.uint8)
    return meshes


def load_lego_meshes(path: str, up_axis: str, fit_width: float | None, ldraw_dir: str = '', studio_colors: str = '') -> list[trimesh.Trimesh]:
    """Load colored geometry with its footprint centered at the marker plane."""
    if not path:
        return demo_brick()

    # Load entire scene, including sub-model node transforms and materials.
    meshes = []
    up_transform = np.eye(4)
    if up_axis == 'y':  # glTF/GLB usually uses +Y up; make local +Z up.
        up_transform[:3, :3] = np.array([
            [1.0, 0.0, 0.0],
            [0.0, 0.0, -1.0],
            [0.0, 1.0, 0.0]
        ])

    is_ldraw = Path(path).suffix.lower() in ('.ldr', '.mpd')
    if is_ldraw:
        meshes = load_ldraw(path, ldraw_dir, studio_colors)  # Already converted from LDraw -Y to +Z.
    else:
        if fit_width is None:
            raise ValueError('实际尺寸摆放需要 LDraw 模型。')
        source = trimesh.load(path, force='scene')
        for node_name in source.graph.nodes_geometry:
            transform, geometry_name = source.graph[node_name]
            mesh = source.geometry[geometry_name].copy()
            if not isinstance(mesh, trimesh.Trimesh) or len(mesh.vertices) == 0:
                continue
            mesh.apply_transform(transform)
            mesh.apply_transform(up_transform)
            meshes.append(mesh)
    if not meshes:
        raise ValueError('Model contains no triangle meshes; export to GLB/OBJ/STL first.')

    all_vertices = np.concatenate([m.vertices for m in meshes], axis=0)
    min_corner = all_vertices.min(axis=0)
    max_corner = all_vertices.max(axis=0)
    # Center x/y over ArUco. Make the bottom touch marker plane (z=0).
    origin = np.array([(min_corner[0] + max_corner[0]) * .5,
                       (min_corner[1] + max_corner[1]) * .5,
                       min_corner[2]])
    horizontal_extent = max(max_corner[0] - min_corner[0],
                            max_corner[1] - min_corner[1])
    if horizontal_extent <= 0:
        raise ValueError('Model is degenerate (zero horizontal extent).')
    scale = LDU_METERS if fit_width is None else fit_width / horizontal_extent
    for mesh in meshes:
        mesh.vertices = (mesh.vertices - origin) * scale
    return meshes


def camera_matrix_for_frame(width, height, calib_path):
    if calib_path:
        data = np.load(calib_path)
        K = data['K'].astype(np.float64)
        dist = data['dist'].astype(np.float64)
        if 'size' in data and not np.array_equal(np.asarray(data['size']), [width, height]):
            print('WARNING: calibration size differs from current frame resolution.')
        return K, dist, True
    # Approximate focal length: enough for a demo, NOT for accurate AR.
    f = 0.9 * max(width, height)
    K = np.array([[f, 0.0, width / 2.0],
                  [0.0, f, height / 2.0],
                  [0.0, 0.0, 1.0]], dtype=np.float64)
    return K, np.zeros(5), False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', default='', help='LDR/MPD/GLB/OBJ/STL path; empty = red demo brick')
    parser.add_argument('--ldraw-dir', default='', help='Local LDraw library (parts, p, LDConfig.ldr)')
    parser.add_argument('--studio-colors', default='', help='Optional StudioColorDefinition.txt for Studio-only colors')
    parser.add_argument('--up-axis', choices=['y', 'z'], default='y',
                        help='Model original up-axis: GLB usually y, OBJ usually z')
    parser.add_argument('--marker-size', type=float, default=0.06,
                        help='Measured outside black square edge, meters')
    scaling = parser.add_mutually_exclusive_group()
    scaling.add_argument('--fit-width', type=float, default=0.09,
                        help='Target model maximum horizontal extent in meters')
    scaling.add_argument('--actual-size', action='store_true',
                         help='Display LDR/MPD at real LEGO scale (0.4 mm per LDraw unit)')
    parser.add_argument('--calibration', default='', help='Optional calibration.npz with K and dist')
    parser.add_argument('--camera', type=int, default=0, help='OpenCV camera index')
    parser.add_argument('--camera-source', choices=['gemini', 'opencv'], default='gemini', help='Gemini SDK color stream, or explicit ordinary camera')
    parser.add_argument('--orbbec-sdk', default='', help='Orbbec SDK 1.x folder or OrbbecSDK.dll')
    parser.add_argument('--width', type=int, default=640)
    parser.add_argument('--height', type=int, default=480)
    parser.add_argument('--marker-id', type=int, default=0, help='Target ID in DICT_4X4_50')
    parser.add_argument('--camera-api', choices=['auto', 'dshow', 'msmf'], default='auto')
    parser.add_argument('--log-dir', type=Path, help='Save run status and first successful AR frame locally')
    parser.add_argument('--max-seconds', type=float, default=0, help='Optional timed camera test; 0 = until q')
    parser.add_argument('--no-window', action='store_true', help='Stream to the integrated web UI without an OpenCV window')
    parser.add_argument('--frame-output', type=Path, help='Atomically update a local JPEG for the web UI')
    parser.add_argument('--stop-file', type=Path, help='Stop and release the camera when this file exists')
    parser.add_argument('--gestures', action='store_true', help='Enable body skeleton, hands and index-finger pointing')
    parser.add_argument('--gesture-speed', '--gesture-angle', dest='gesture_speed', type=float, default=60,
                        help='Continuous pointing rotation speed in degrees/second (5 to 180)')
    parser.add_argument('--no-skeleton', action='store_true', help='Track gestures without drawing skeleton lines')
    parser.add_argument('--control-file', type=Path, help='Web UI rotation-reset commands')
    parser.add_argument('--board', action='store_true', help='Read on-board LDraw placements from the control file')
    parser.add_argument('--easter-ready', type=Path, help='起手式模型，启用捧腹彩蛋')
    args = parser.parse_args()
    if args.marker_size <= 0 or args.fit_width <= 0 or not 0 <= args.marker_id < 50:
        parser.error('marker-size 和 fit-width 必须为正数；marker-id 范围为 0–49。')
    if args.actual_size and Path(args.model).suffix.lower() not in ('.ldr', '.mpd'):
        parser.error('--actual-size 需要 LDR / MPD 模型。')
    if not np.isfinite(args.gesture_speed) or not 5 <= args.gesture_speed <= 180:
        parser.error('gesture-speed 必须在 5–180 度/秒之间。')
    if args.board and args.control_file is None:
        parser.error('--board 需要 --control-file。')
    if args.easter_ready and args.board:
        parser.error('彩蛋请从 ArUco 页面启动。')
    if args.log_dir:
        args.log_dir.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    status = dict(model=str(Path(args.model).resolve()) if args.model else 'demo',
                  marker_id=args.marker_id, marker_size_m=args.marker_size,
                  camera=args.camera, camera_source=args.camera_source, camera_api=args.camera_api,
                  camera_opened=False, frames=0, detected_frames=0, rendered_frames=0,
                  detected_ids=[], current_ids=[], overlay_pixels=0, error=None,
                  overlay_mode='centered' if args.easter_ready else 'marker')

    def save_status() -> None:
        if args.log_dir:
            status['elapsed_seconds'] = round(time.monotonic() - started, 2)
            if status.get('easter'):
                with (args.log_dir / 'pose_events.jsonl').open('a', encoding='utf-8') as stream:
                    stream.write(json.dumps(dict(elapsed_seconds=status['elapsed_seconds'], **status['easter']), ensure_ascii=False) + '\n')
            temporary = args.log_dir / 'status.tmp'
            temporary.write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding='utf-8')
            try:
                temporary.replace(args.log_dir / 'status.json')
            except PermissionError:
                pass  # The Windows UI can still be reading the preceding status.

    marker_path = Path(__file__).resolve().parent / 'aruco_id0.png'
    if not args.easter_ready and not marker_path.exists():
        create_marker(marker_path)
        print(f'Created {marker_path}. Print it and measure the BLACK square width.')

    # Load before taking control of the camera, so missing parts fail promptly.
    try:
        fit_width = None if args.actual_size else args.fit_width
        mesh_list = [] if args.board else load_lego_meshes(
            args.model, args.up_axis, fit_width, args.ldraw_dir, args.studio_colors)
        ready_meshes = load_lego_meshes(str(args.easter_ready), args.up_axis, fit_width,
                                      args.ldraw_dir, args.studio_colors) if args.easter_ready else None
        if args.easter_ready:
            for mesh in mesh_list + ready_meshes:
                mesh.apply_transform(np.diag([-1., -1., 1., 1.]))
    except Exception as error:
        status['error'] = str(error)
        save_status()
        raise
    rotation = None
    if mesh_list:
        bounds = np.stack([mesh.bounds for mesh in mesh_list])
        center = (bounds[:, 0].min(axis=0) + bounds[:, 1].max(axis=0)) / 2
        rotation = ModelRotation(center, args.gesture_speed)
        status['gesture'] = dict(enabled=args.gestures, show_skeleton=not args.no_skeleton, **rotation.status())
    cap = None
    frame = None
    try:
        cap = open_camera(args.camera_source, args.camera, args.width, args.height, args.camera_api, args.orbbec_sdk)
        for _ in range(8):
            ok, frame = cap.read()
            if ok:
                break
        if frame is None:
            raise RuntimeError('相机已打开但未输出彩色帧，请检查 USB3 连接、相机占用和 SDK 流配置。')
    except Exception as error:
        if cap is not None:
            cap.release()
        status['error'] = str(error)
        save_status()
        raise
    status['camera_opened'] = True
    status['camera_device'] = cap.info
    status['camera_api'] = cap.info['backend']
    print(f'Camera {args.camera}: {status["camera_api"]}, {frame.shape[1]}x{frame.shape[0]}', flush=True)
    height, width = frame.shape[:2]

    try:
        factory = cap.intrinsics() if not args.calibration else None
        if factory is not None:
            K, dist = factory
            calibrated = True
            status['intrinsics_source'] = 'gemini-color-factory'
        else:
            K, dist, calibrated = camera_matrix_for_frame(width, height, args.calibration)
            status['intrinsics_source'] = 'calibration-file' if calibrated else 'estimated'
        status['intrinsics'] = dict(K=K.tolist(), dist=dist.tolist(), size=[width, height])
    except Exception as error:
        cap.release()
        status['error'] = str(error)
        save_status()
        raise
    if not calibrated:
        print('WARNING: Using estimated camera intrinsics. For stable/accurate AR, calibrate camera.')

    detector_parameters = cv2.aruco.DetectorParameters()
    detector_parameters.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    detector = cv2.aruco.ArucoDetector(ARUCO_DICT, detector_parameters)

    s = args.marker_size
    marker_corners_3d = np.array([
        [-s / 2, +s / 2, 0],
        [+s / 2, +s / 2, 0],
        [+s / 2, -s / 2, 0],
        [-s / 2, -s / 2, 0]
    ], dtype=np.float32)

    scene = pyrender.Scene(bg_color=[0.0, 0.0, 0.0, 0.0],
                           ambient_light=[0.35, 0.35, 0.35])
    board = None
    model_node = None
    easter = EasterPose() if args.easter_ready else None
    easter_nodes = {}
    easter_centers = {}
    easter_sizes = {}
    if args.board:
        board = BoardScene(scene, args.control_file, lambda path: load_lego_meshes(
            path, 'z', None, args.ldraw_dir, args.studio_colors))
    else:
        # One mesh with multiple primitives can retain materials from separate parts.
        model = pyrender.Mesh.from_trimesh(mesh_list, smooth=False)
        for primitive in model.primitives:
            primitive.material.doubleSided = True
        model_node = scene.add(model, pose=np.eye(4))
        if easter:
            easter_nodes['long'] = model_node
            easter_centers['long'] = rotation.center
            bounds = np.stack([mesh.bounds for mesh in mesh_list])
            easter_sizes['long'] = bounds[:, 1].max(axis=0) - bounds[:, 0].min(axis=0)
            ready_model = pyrender.Mesh.from_trimesh(ready_meshes, smooth=False)
            for primitive in ready_model.primitives:
                primitive.material.doubleSided = True
            easter_nodes['qishoushi'] = pyrender.Node(mesh=ready_model, matrix=np.eye(4))
            bounds = np.stack([mesh.bounds for mesh in ready_meshes])
            easter_centers['qishoushi'] = (bounds[:, 0].min(axis=0) + bounds[:, 1].max(axis=0)) / 2
            easter_sizes['qishoushi'] = bounds[:, 1].max(axis=0) - bounds[:, 0].min(axis=0)

    camera = pyrender.IntrinsicsCamera(K[0, 0], K[1, 1], K[0, 2], K[1, 2],
                                       znear=0.005, zfar=20.0)
    scene.add(camera, pose=np.eye(4))
    if board:
        board_lighting(scene)
    else:
        scene.add(pyrender.DirectionalLight(color=np.ones(3), intensity=3.0), pose=np.eye(4))
    renderer = None
    last_saved = 0.0
    last_frame_saved = 0.0
    tracker = None
    control_mtime = 0
    try:
        if (args.gestures or easter) and rotation:
            tracker = SkeletonGestureTracker()
            print('CONTINUOUS POINTING READY: hold direction to rotate; release to stop; left=CW, right=CCW, up=back, down=forward', flush=True)
        renderer = pyrender.OffscreenRenderer(viewport_width=width, viewport_height=height)
        print(f'Point camera at marker ID {args.marker_id}. Press q or ESC to exit.', flush=True)
        while True:
            if args.stop_file and args.stop_file.exists():
                break
            if args.max_seconds and time.monotonic() - started >= args.max_seconds:
                break
            ok, frame = cap.read()
            if not ok:
                raise RuntimeError('摄像头视频流中断，请检查连接或是否被其他程序占用。')
            status['frames'] += 1
            # Render and detect on rectified image. This matches pyrender's
            # pinhole camera, which does not model lens distortion.
            frame = cv2.undistort(frame, K, dist) if calibrated else frame
            now = time.monotonic()
            if board:
                board.update()
                status['placed_models'] = len(board.nodes)
                status['placement_errors'] = list(board.errors.values())
            elif rotation and args.control_file and args.control_file.is_file():
                modified = args.control_file.stat().st_mtime_ns
                if modified != control_mtime:
                    try:
                        command = json.loads(args.control_file.read_text(encoding='utf-8'))
                        if command.get('reset_rotation'):
                            rotation.reset()
                            if easter:
                                easter.reset()
                            if tracker:
                                tracker.recognizer.reset()
                            print('GESTURE ROTATION RESET', flush=True)
                        control_mtime = modified
                    except (OSError, ValueError):
                        pass
            if rotation:
                direction = tracker.process(frame, now) if tracker else None
                if easter:
                    direction = None
                if rotation.drive(direction, now):
                    event = dict(direction=direction, elapsed_seconds=round(now - started, 3), **rotation.status())
                    print('GESTURE: ' + json.dumps(event, ensure_ascii=False), flush=True)
                    if args.log_dir:
                        with (args.log_dir / 'gestures.jsonl').open('a', encoding='utf-8') as stream:
                            stream.write(json.dumps(event, ensure_ascii=False) + '\n')
                model_transform = rotation.advance(now)
                status['gesture'].update(rotation.status())
            if tracker:
                status['gesture'].update(tracker.info)
            if easter and tracker:
                pose = tracker.pose_result
                points = np.array([[p.x, p.y, p.z, p.visibility] for p in pose.pose_landmarks.landmark]) if pose.pose_landmarks else None
                world = np.array([[p.x, p.y, p.z] for p in pose.pose_world_landmarks.landmark]) if pose.pose_world_landmarks else None
                status['easter'] = easter.update(points, world, now)
                node = easter_nodes[easter.model]
                if node is not model_node:
                    scene.remove_node(model_node)
                    scene.add_node(node)
                    model_node = node
                rotation.drive(None, now)
                model_transform = easter.transform(easter_centers[easter.model])
                status['gesture'].update(is_rotating=False, active_direction='',
                                         rotation_ar=model_transform[:3, :3].round(8).tolist())
            corners, ids = [], None
            if not easter:
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                corners, ids, _ = detector.detectMarkers(gray)
            visible_pixels = 0
            status['marker_tracked'] = False
            status['current_ids'] = list(map(int, ids.flatten())) if ids is not None else []
            if ids is not None:
                status['detected_ids'] = sorted(set(status['detected_ids']) | set(map(int, ids.flatten())))
                cv2.aruco.drawDetectedMarkers(frame, corners, ids)

            if ids is not None and args.marker_id in ids.flatten():
                status['detected_frames'] += 1
                idx = int(np.where(ids.flatten() == args.marker_id)[0][0])
                image_pts = corners[idx].reshape(4, 2).astype(np.float32)
                found, rvec, tvec = cv2.solvePnP(
                    marker_corners_3d, image_pts, K, np.zeros(5),
                    flags=cv2.SOLVEPNP_ITERATIVE)
                if found:
                    R, _ = cv2.Rodrigues(rvec)
                    T_marker_to_cv = np.eye(4)
                    T_marker_to_cv[:3, :3] = R
                    T_marker_to_cv[:3, 3] = tvec.reshape(3)
                    # Convert camera axes OpenCV (+x right,+y down,+z forward)
                    # to OpenGL (+x right,+y up,-z forward).
                    T_marker_to_gl = CV_TO_GL @ T_marker_to_cv
                    status['marker_tracked'] = True
                    if board:
                        board.set_pose(T_marker_to_gl)
                    else:
                        scene.set_pose(model_node, pose=T_marker_to_gl @ model_transform)

            if easter:
                pose = centered_pose(easter_centers[easter.model], easter_sizes[easter.model], K, width, height)
                scene.set_pose(model_node, pose=pose @ model_transform)
                status['overlay_mode'] = 'centered'
            if easter or (status['marker_tracked'] and (not board or board.nodes)):
                color_rgb, depth = renderer.render(scene)
                visible = depth > 0
                visible_pixels = int(visible.sum())
                if visible_pixels:
                    status['rendered_frames'] += 1
                    if not easter and status['rendered_frames'] == 1:
                        print(f'AR SUCCESS: detected ID {args.marker_id}, overlay={visible_pixels} pixels', flush=True)
                color_bgr = cv2.cvtColor(color_rgb, cv2.COLOR_RGB2BGR)
                frame[visible] = color_bgr[visible]
            if not easter and status['marker_tracked']:
                cv2.drawFrameAxes(frame, K, np.zeros(5), rvec, tvec, s * 0.6, 2)

            if tracker and not args.no_skeleton:
                tracker.draw(frame)
            if tracker and not easter:
                direction = rotation.last_direction or '-'
                current = tracker.info.get('current_direction') or '-'
                progress = int(tracker.info.get('hold_progress', 0) * 100)
                cv2.putText(frame, f'Hands: {tracker.info["hands_detected"]} | Point: {current} {progress}% | Last: {direction}',
                            (15, height - 16), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (40, 200, 250), 2)
            label = (f'Easter: {easter.model} | tilt {easter.angle:.0f} deg | ready {easter.progress:.0%}' if easter else
                     f'ID {args.marker_id}: ' + ('AR OK' if status['marker_tracked'] else 'searching'))
            status['overlay_pixels'] = visible_pixels
            cv2.putText(frame, f'ArUco LEGO AR | {label}' + (' | q: quit' if not args.no_window else ''), (15, 27),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255, 255, 255), 2)
            if args.log_dir and visible_pixels and status['rendered_frames'] == 1:
                cv2.imwrite(str(args.log_dir / 'first_ar_frame.png'), frame)
            if time.monotonic() - last_saved >= (0.5 if args.no_window else 2):
                save_status()
                last_saved = time.monotonic()
            if args.frame_output and time.monotonic() - last_frame_saved >= 0.1:
                temporary = args.frame_output.with_suffix('.tmp')
                encoded, jpeg = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
                if encoded:
                    temporary.write_bytes(jpeg.tobytes())
                    try:
                        temporary.replace(args.frame_output)
                    except PermissionError:
                        pass  # A Windows HTTP reader may still have the preceding frame open.
                last_frame_saved = time.monotonic()
            if not args.no_window:
                cv2.imshow('LEGO AR', frame)
                key = cv2.waitKey(1) & 0xFF
                if key in (ord('q'), 27):
                    break
                if cv2.getWindowProperty('LEGO AR', cv2.WND_PROP_VISIBLE) < 1:
                    break
    except Exception as error:
        status['error'] = str(error)
        raise
    finally:
        save_status()
        if renderer is not None:
            renderer.delete()
        if tracker is not None:
            tracker.close()
        cap.release()
        cv2.destroyAllWindows()


if __name__ == '__main__':
    main()
