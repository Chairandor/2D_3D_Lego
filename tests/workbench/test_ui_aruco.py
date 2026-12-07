"""验证 AR 参数、文件边界与源文件保护，不用 mock 代替摄像头测试。"""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

import workbench.web.pipeline_ui as pipeline_ui
from workbench.interaction.ui_aruco import ArucoService, validate_camera_options


class ArucoInputTests(unittest.TestCase):
    def test_return_from_easter_restores_running_marker_model_and_options(self) -> None:
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            models = root / 'aruco_lego/easter_models'
            models.mkdir(parents=True)
            for name in ('long', 'qishoushi'):
                (models / (name + '.glb')).write_bytes(name.encode())
            normal = root / 'normal.mpd'
            normal.write_bytes(b'normal')
            preview = root / 'normal-preview'
            preview.mkdir()
            (preview / 'preview.glb').write_bytes(b'preview')
            (preview / 'model.json').write_text(json.dumps({'source_sha256': hashlib.sha256(b'normal').hexdigest()}))
            service = ArucoService(root)
            service.model, service.preview_dir = normal, preview
            service.options = validate_camera_options({'marker_id': 7, 'marker_size_cm': 8, 'actual_size': True})
            service.phase = 'running'
            service.process = Mock()
            service.process.poll.return_value = None
            def stop():
                service.process = None
            with patch.object(service, 'stop', side_effect=stop), patch.object(service, '_launch') as launch, patch.object(service, '_dependency_args', return_value=[]):
                service.select_easter()
                self.assertTrue(service.easter_mode)
                service.exit_easter()
                self.assertFalse(service.easter_mode)
                self.assertEqual(service.model, normal)
                self.assertEqual(service.preview_dir, preview)
                command = launch.call_args.args[0]
                self.assertNotIn('--easter-ready', command)
                self.assertEqual(command[command.index('--marker-id') + 1], '7')
                self.assertEqual(command[command.index('--marker-size') + 1], '0.08')
                self.assertIn('--actual-size', command)

    def test_return_without_previous_model_clears_easter_model(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            service = ArucoService(Path(directory))
            service.easter_mode = True
            service.model = Path(directory) / 'long.glb'
            state = service.exit_easter()
            self.assertFalse(state['easter_mode'])
            self.assertEqual(state['model_name'], '')
            self.assertEqual(state['preview_url'], '')

    def test_easter_prepares_both_models_and_switches_preview_with_camera(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            models = root / 'aruco_lego/easter_models'
            models.mkdir(parents=True)
            for name in ('long', 'qishoushi'):
                (models / (name + '.glb')).write_bytes(name.encode())
            service = ArucoService(root)
            with patch.object(service, '_launch') as launch, patch.object(service, '_dependency_args', return_value=[]):
                service.select_easter()
                self.assertIn('--easter-ready', launch.call_args.args[0])
                self.assertTrue(service.easter_mode)
                for name, folder in [('long', service.preview_dir), ('qishoushi', service.preview_dir / 'qishoushi')]:
                    folder.mkdir(parents=True, exist_ok=True)
                    (folder / 'preview.glb').write_bytes(name.encode())
                    (folder / 'model.json').write_text(json.dumps({'source_sha256': hashlib.sha256(name.encode()).hexdigest()}))
                service.start({'gestures': False, 'actual_size': True})
                command = launch.call_args.args[0]
                self.assertIn('--easter-ready', command)
                self.assertIn('--gestures', command)
                self.assertNotIn('--actual-size', command)
                service.live_dir.mkdir(parents=True)
                (service.live_dir / 'status.json').write_text(json.dumps({'easter': {'active_model': 'qishoushi'}}))
                self.assertEqual(service.asset('preview').read_bytes(), b'qishoushi')
                self.assertEqual(service.status()['model_name'], 'qishoushi.glb')
                self.assertEqual(service.asset('model'), models / 'qishoushi.glb')

    def test_reject_non_finite_and_fractional_camera_options(self) -> None:
        for key, value in [('marker_size_cm', 'nan'), ('fit_width_cm', 'inf'),
                           ('marker_size_cm', 0), ('camera', 0.5), ('marker_id', 50),
                           ('gesture_speed', float('nan')), ('gesture_speed', 181), ('gestures', 'false'),
                           ('camera_source', 'astra')]:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                validate_camera_options({key: value})

    def test_gesture_options_and_reset_require_live_session(self) -> None:
        options = validate_camera_options({'gestures': False, 'show_skeleton': False, 'gesture_angle': 45})
        self.assertFalse(options['gestures'])
        self.assertFalse(options['show_skeleton'])
        self.assertEqual(options['gesture_speed'], 45)
        self.assertEqual(validate_camera_options({})['gesture_speed'], 60)
        self.assertEqual(validate_camera_options({'gesture_speed':120})['gesture_speed'], 120)
        self.assertEqual(options['camera_source'], 'gemini')
        self.assertEqual(validate_camera_options({'camera_source':'opencv'})['camera_source'], 'opencv')
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, '启动摄像头'):
                ArucoService(Path(directory)).reset_rotation()

    def test_upload_rejects_bad_extension_and_encoding_without_writes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service = ArucoService(root)
            for name, raw in [('model.exe', b'0 model'), ('bad.ldr', b'\xff'), ('empty.ldr', b'')]:
                with self.subTest(name=name), self.assertRaises(ValueError):
                    service.upload(name, raw)
            self.assertFalse((root / 'ui_uploads').exists())

    def test_cannot_start_camera_without_prepared_model(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            service = ArucoService(Path(directory))
            with self.assertRaisesRegex(ValueError, '选择模型'):
                service.start({})
            self.assertIsNone(service.process)

    def test_camera_uses_actual_scale_or_custom_width(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            service = ArucoService(root)
            service.model = root / 'model.mpd'
            service.model.write_text('0 fixture', encoding='utf-8')
            service.preview_dir = root
            (root / 'model.json').write_text(json.dumps({
                'source_sha256': hashlib.sha256(service.model.read_bytes()).hexdigest(),
            }), encoding='utf-8')
            with patch.object(service, '_launch') as launch, patch.object(service, '_dependency_args', return_value=[]):
                service.start({'actual_size': True})
                command = launch.call_args.args[0]
                self.assertIn('--actual-size', command)
                self.assertNotIn('--fit-width', command)
                service.start({'fit_width_cm': 12})
                command = launch.call_args.args[0]
                self.assertNotIn('--actual-size', command)
                self.assertEqual(command[command.index('--fit-width') + 1], '0.12')
        with self.assertRaises(ValueError):
            validate_camera_options({'actual_size': 'true'})

    def test_board_accepts_two_models_and_uses_a_five_centimetre_marker(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            service = ArucoService(root)
            model = root / 'model.mpd'
            model.write_text('0 fixture', encoding='utf-8')
            with patch.object(service, '_launch') as launch, patch.object(service, '_dependency_args', return_value=[]):
                state = service.start_board({})
            command = launch.call_args.args[0]
            self.assertIn('--board', command)
            self.assertNotIn('--model', command)
            self.assertEqual(command[command.index('--marker-size') + 1], '0.05')
            self.assertTrue(state['board_mode'])
            service.phase = 'running'
            service.live_dir.mkdir(parents=True)
            with patch.object(service, '_busy', return_value=True):
                service.place_on_board(model, '第一份', {'x_cm': -2, 'y_cm': 5, 'angle': 90})
                service.place_on_board(model, '第二份', {'x_cm': 3, 'y_cm': 6, 'angle': -15})
                with self.assertRaises(ValueError):
                    service.place_on_board(model, '错误输入', {'x_cm': 'nan', 'y_cm': 5, 'angle': 0})
            entries = json.loads((service.live_dir / 'control.json').read_text(encoding='utf-8'))['placements']
            self.assertEqual([(p['x_cm'], p['y_cm'], p['angle']) for p in entries], [(-2, 5, 90), (3, 6, 345)])
            self.assertNotEqual(entries[0]['id'], entries[1]['id'])

    def test_board_only_accepts_lego_cards_from_the_active_run(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = (Path(directory) / 'test.mpd').resolve()
            path.touch()
            url = '/file?' + urlencode({'path': str(path)})
            status = {'artifact_groups': [{'original': {'studs': 8, 'label': 'LEGO', 'url': url}}]}
            with patch.object(pipeline_ui.CONTROLLER, 'status', return_value=status), \
                    patch.object(pipeline_ui, 'downloadable_file', return_value=True):
                self.assertEqual(pipeline_ui.board_model(url), (path, 'LEGO'))
                with self.assertRaises(ValueError):
                    pipeline_ui.board_model('/file?path=previous.mpd')

    def test_assets_do_not_accept_disk_paths(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            service = ArucoService(Path(directory))
            self.assertIsNone(service.asset('../../config.local.json'))
            self.assertIsNone(service.asset('model'))
            service.stop()  # Stopping an idle task must not affect other jobs.


if __name__ == '__main__':
    unittest.main()
