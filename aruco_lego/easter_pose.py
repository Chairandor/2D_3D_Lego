"""使用上半身关键点驱动画面中央的捧腹彩蛋。"""
from __future__ import annotations

import math
import numpy as np


class EasterPose:
    """跟随上身倾角，一手抬起、另一手收在身前并停稳后切换。"""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.model = 'long'
        self.baseline = None
        self.reference_width = None
        self.samples = []
        self.motion = []
        self.last_time = None
        self.angle = 0.0
        self.ready_since = None
        self.ready_samples = 0
        self.progress = 0.0
        self.source = ''
        self.tracking = False
        self.diagnostics = {}
        self.hint = '请面向相机，肩膀和双手入镜'

    def update(self, points: np.ndarray | None, world: np.ndarray | None, now: float) -> dict:
        """髋部离开画面时使用头肩深度差，支持坐姿和左右镜像。"""
        gap = self.last_time is None or now - self.last_time > 1.5
        dt = min(max(now - self.last_time, .001), .5) if self.last_time is not None else .1
        self.last_time = now
        valid = (points is not None and points.shape == (33, 4) and np.isfinite(points).all()
                 and (points[[11, 12], 3] > .35).all())
        self.tracking = bool(valid)
        if self.model == 'qishoushi':
            self.angle = 0.0
            self.progress = 1.0
            self.hint = '起手式！点击「再来一次」重新开始'
            return self.status()
        if not valid:
            self.ready_since = None
            self.ready_samples = 0
            self.progress = 0.0
            self.samples = []
            self.motion = []
            self.hint = '起手式！点击「再来一次」重新开始' if self.model == 'qishoushi' else '请让双肩入镜，面向相机'
            return self.status()
        shoulder = points[[11, 12], :3].mean(axis=0)
        width = max(abs(points[11, 0] - points[12, 0]), .08)
        hips_visible = (points[[23, 24], 3] > .35).all() and (points[[23, 24], 1] < 1.05).all()
        coordinates = world if world is not None and world.shape == (33, 3) and np.isfinite(world).all() else points[:, :3]
        if hips_visible and self.source != 'head':
            torso = coordinates[[11, 12]].mean(axis=0) - coordinates[[23, 24]].mean(axis=0)
            raw = math.degrees(math.atan2(-torso[2], max(-torso[1], .05)))
            source = 'torso'
        else:
            head = coordinates[0] - coordinates[[11, 12]].mean(axis=0)
            raw = math.degrees(math.atan2(-head[2], max(-head[1], .05)))
            source = 'head'
        if source != self.source:
            self.source = source
            self.baseline = None
            self.samples = []
            self.motion = []
            self.ready_since = None
        if self.baseline is None:
            if gap:
                self.samples = []
            self.samples.append((now, raw, width))
            self.hint = '正在记录姿态，请自然坐直或站直半秒'
            if len(self.samples) >= 3 and now - self.samples[0][0] >= .5:
                self.baseline = float(np.median([sample[1] for sample in self.samples]))
                self.reference_width = float(np.median([sample[2] for sample in self.samples]))
            return self.status()
        scale_tilt = math.degrees(math.atan((width / self.reference_width - 1) * 1.5)) if source == 'head' else 0.0
        target = (raw - self.baseline) * 1.5 + scale_tilt
        if target < 0:
            target *= 1.8
        target = float(np.clip(target, -70, 55))
        self.angle += (1 - math.exp(-dt / .14)) * (target - self.angle)
        if gap:
            self.motion = []
            self.ready_since = None
            self.ready_samples = 0
        self.motion.append((now, self.angle))
        self.motion = [(t, value) for t, value in self.motion if now - t <= .6]
        still = len(self.motion) >= 2 and np.ptp([value for _, value in self.motion]) < 8
        torso_length = max(width * 1.2, .15)
        if hips_visible:
            torso_length = max(np.linalg.norm(shoulder[:2] - points[[23, 24], :2].mean(axis=0)), torso_length)
        visible = [points[i, 3] > .35 and -.1 < points[i, 0] < 1.1 and -.1 < points[i, 1] < 1.1 for i in (15, 16)]
        near_body = [abs(points[i, 0] - shoulder[0]) < width * 1.1 and
                     shoulder[1] + torso_length * .1 < points[i, 1] < shoulder[1] + torso_length * 1.4 for i in (15, 16)]
        raised = [points[i, 1] < shoulder[1] + torso_length * .35 and
                  (abs(points[i, 0] - shoulder[0]) > width * .45 or
                   coordinates[i, 2] < coordinates[i - 4, 2] - width * .3) for i in (15, 16)]
        ready = all(visible) and ((raised[0] and near_body[1]) or (raised[1] and near_body[0]))
        self.diagnostics = dict(wrists_visible=list(map(bool, visible)), raised=list(map(bool, raised)),
                                near_body=list(map(bool, near_body)), still=bool(still),
                                shoulder_visibility=points[[11, 12], 3].round(2).tolist(),
                                shoulder_width=round(width, 3), scale_tilt=round(scale_tilt, 2),
                                wrist_xy=points[[15, 16], :2].round(3).tolist(),
                                shoulder_xy=shoulder[:2].round(3).tolist())
        if self.model == 'long':
            self.hint = '正在跟随前后倾动；一手抬起、另一手收在身前可切换'
            if not all(visible):
                self.hint = '倾动跟随中；请让双手入镜以识别起手式'
            if ready and still:
                if self.ready_since is None:
                    self.ready_since = now
                    self.ready_samples = 0
                self.ready_samples += 1
                self.progress = min((now - self.ready_since) / .65, 1.0)
                self.hint = '已识别起手式，请保持……'
                if self.progress >= 1 and self.ready_samples >= 3:
                    self.model = 'qishoushi'
                    self.angle = 0.0
            else:
                self.ready_since = None
                self.ready_samples = 0
                self.progress = 0.0
        if self.model == 'qishoushi':
            self.angle = 0.0
            self.hint = '起手式！点击「再来一次」重新开始'
        return self.status()

    def status(self) -> dict:
        """返回当前动作、进度和上半身识别结果。"""
        return dict(active_model=self.model, tilt_degrees=round(self.angle, 2),
                    calibrated=self.baseline is not None, tracking=self.tracking,
                    ready_progress=round(self.progress, 2), tracking_source=self.source,
                    diagnostics=self.diagnostics, hint=self.hint)

    def transform(self, center: np.ndarray) -> np.ndarray:
        """绕模型中心应用前后倾角。"""
        angle = math.radians(self.angle)
        c, s = math.cos(angle), math.sin(angle)
        result = np.eye(4)
        result[:3, :3] = [[1, 0, 0], [0, c, -s], [0, s, c]]
        result[:3, 3] = center - result[:3, :3] @ center
        return result


def centered_pose(center: np.ndarray, size: np.ndarray, intrinsics: np.ndarray,
                  width: int, height: int) -> np.ndarray:
    """把 Z-up 模型居中放在相机前，按画面大小自动取景。"""
    distance = max(intrinsics[1, 1] * size[2] / (height * .55),
                   intrinsics[0, 0] * max(size[0], size[1]) / (width * .55), .1)
    pose = np.eye(4)
    pose[:3, :3] = [[1, 0, 0], [0, 0, 1], [0, -1, 0]]
    pose[:3, 3] = np.array([0, 0, -distance]) - pose[:3, :3] @ center
    return pose
