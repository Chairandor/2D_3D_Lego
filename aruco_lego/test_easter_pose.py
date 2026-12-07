"""彩蛋姿态的时间门槛、跟踪丢失及镜像动作回归。"""
import unittest
import numpy as np
from easter_pose import EasterPose, centered_pose


def body(angle=0., ready=False, mirrored=False):
    points = np.zeros((33, 4))
    points[:, 3] = 1
    points[11, :2], points[12, :2] = [.4, .3], [.6, .3]
    points[23, :2], points[24, :2] = [.44, .6], [.56, .6]
    points[15, :2], points[16, :2] = [.46, .52], [.54, .52]
    points[27, :2], points[28, :2] = [.3, .9], [.7, .9]
    if ready:
        points[15, :2] = [.22, .28]
    if mirrored:
        points[:, 0] = 1 - points[:, 0]
    world = points[:, :3].copy()
    world[[11, 12], 2] = -.3 * np.tan(np.radians(angle))
    return points, world


class EasterPoseTests(unittest.TestCase):
    def calibrated(self):
        pose = EasterPose()
        for t in np.arange(0, 1.3, .1):
            pose.update(*body(), float(t))
        self.assertIsNotNone(pose.baseline)
        return pose

    def test_belly_tilt_tracks_both_directions_and_keeps_center(self):
        pose = self.calibrated()
        for t in np.arange(1.3, 2., .1):
            pose.update(*body(25), float(t))
        self.assertGreater(pose.angle, 20)
        self.assertLess(pose.transform(np.zeros(3))[1, 2], 0)
        for t in np.arange(2., 3., .1):
            pose.update(*body(-25), float(t))
        self.assertLess(pose.angle, -20)
        center = np.array([.02, -.03, .05])
        np.testing.assert_allclose((pose.transform(center) @ [*center, 1])[:3], center)

    def test_switch_requires_stillness_and_pose_hold_in_both_mirrors(self):
        for mirrored in (False, True):
            pose = self.calibrated()
            for t in np.arange(1.3, 1.8, .1):
                pose.update(*body(ready=True, mirrored=mirrored), float(t))
            self.assertEqual(pose.model, 'long')
            for t in np.arange(1.8, 3., .1):
                pose.update(*body(ready=True, mirrored=mirrored), float(t))
            self.assertEqual(pose.model, 'qishoushi')
            pose.reset()
            self.assertEqual(pose.model, 'long')
            self.assertIsNone(pose.baseline)

    def test_lost_tracking_or_wrists_does_not_trigger_switch(self):
        pose = self.calibrated()
        points, world = body(ready=True)
        points[[15, 16], 3] = .1
        for t in np.arange(1.3, 4., .1):
            pose.update(points, world, float(t))
        self.assertEqual(pose.model, 'long')
        pose.update(None, None, 4.)
        self.assertIsNone(pose.ready_since)

    def test_upper_body_stance_works_without_legs_or_hip_tracking(self):
        pose = EasterPose()
        points, world = body()
        points[[23, 24, 25, 26, 27, 28], 3] = .1
        points[0, :3] = [.5, .15, -.1]
        world[0] = [.5, .15, -.1]
        for t in np.arange(0, 1., .2):
            pose.update(points, world, float(t))
        self.assertIsNotNone(pose.baseline)
        points[15, :2] = [.22, .28]
        for t in np.arange(1., 2.5, .2):
            pose.update(points, world, float(t))
        self.assertEqual(pose.model, 'qishoushi')

    def test_tilt_follows_without_belly_hand_gate(self):
        pose = self.calibrated()
        points, world = body(25)
        points[[15, 16], 3] = .1
        for t in np.arange(1.3, 2.5, .1):
            pose.update(points, world, float(t))
        self.assertGreater(pose.angle, 20)

    def test_screen_pose_projects_center_to_middle_without_marker(self):
        center = np.array([.03, -.02, .06])
        intrinsics = np.array([[576., 0, 320], [0, 576., 240], [0, 0, 1]])
        pose = centered_pose(center, np.array([.1, .06, .12]), intrinsics, 640, 480)
        projected = (pose @ [*center, 1])[:3]
        self.assertLess(projected[2], 0)
        np.testing.assert_allclose(projected[:2], [0, 0], atol=1e-12)

    def test_upper_body_approaching_camera_responds_to_shoulder_scale(self):
        pose = EasterPose()
        points, world = body()
        points[[23, 24], 3] = .1
        for t in np.arange(0, 1., .2):
            pose.update(points, world, float(t))
        points[11, 0], points[12, 0] = .37, .63
        for t in np.arange(1., 2., .1):
            pose.update(points, world, float(t))
        self.assertGreater(pose.angle, 20)

    def test_backward_motion_has_larger_display_range(self):
        angles = []
        for angle in (15, -15):
            pose = self.calibrated()
            for t in np.arange(1.3, 2.5, .1):
                pose.update(*body(angle), float(t))
            angles.append(pose.angle)
        self.assertGreater(abs(angles[1]), angles[0] * 1.7)

    def test_moving_stance_does_not_switch(self):
        pose = self.calibrated()
        for i, t in enumerate(np.arange(1.3, 4., .1)):
            pose.update(*body(20 if i % 2 else -20, ready=True), float(t))
        self.assertEqual(pose.model, 'long')


if __name__ == '__main__':
    unittest.main()
