"""Run with python -m unittest parametric_web.test_workflow from the project root."""
from __future__ import annotations

import base64
import csv
import io
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from collections import Counter
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import requests
from PIL import Image, ImageChops, ImageDraw, ImageStat

from ._ldraw import has_part_library

PACKAGE = Path(__file__).resolve().parent
TEST_KEY = "local-test-placeholder"


@contextmanager
def vision_provider(parameters=None, *, reply_to=None):
    """Record actual wire requests. The first provider reply needs parameter repair."""
    requests_seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests_seen.append((self.path, self.headers.get("Authorization"), payload))
            observations = {"family":"louver_atrium", "view":"front",
                            "description":"Symmetric copper screens frame an inverted-trapezoid glass atrium.",
                            "masses":[], "details":[]}
            reply = (reply_to(payload) if reply_to else
                     [observations, {"family": "invalid"}, parameters][len(requests_seen) - 1])
            response = json.dumps({"choices": [{"message": {"content": json.dumps(reply)}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(response)))
            self.end_headers()
            self.wfile.write(response)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", requests_seen
        finally:
            server.shutdown()
            thread.join()


def write_settings(settings, endpoint, key):
    settings.write_text(f"PARAMETRIC_VISION_BASE_URL={endpoint}\n"
                        f"PARAMETRIC_VISION_MODEL=local-test-model\n"
                        f"PARAMETRIC_VISION_API_KEY={key}\n"
                        "PARAMETRIC_VISION_ENABLE_THINKING=false\n")


def facade_jpeg():
    image = Image.new("RGB", (160, 100), "#abcce1")
    drawing = ImageDraw.Draw(image)
    drawing.rectangle((0, 85, 160, 100), fill="#69865a")
    drawing.polygon([(16, 22), (144, 22), (123, 83), (37, 83)], fill="#6a483b")
    drawing.polygon([(60, 28), (100, 28), (90, 80), (70, 80)], fill="#758b96")
    stream = io.BytesIO()
    image.save(stream, "JPEG", quality=94)
    return stream.getvalue()


@contextmanager
def demo(directory, endpoint):
    """Start the production CLI on an ephemeral port and never use its normal .env."""
    directory.mkdir()
    settings = directory / "test.env"
    write_settings(settings, endpoint, "")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PARAMETRIC_")}
    env.update(NO_PROXY="127.0.0.1", no_proxy="127.0.0.1", PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    args = [sys.executable, "-m", "parametric_web.server", "--port", "0",
            "--env-file", str(settings), "--jobs-dir", str(directory / "jobs")]
    log = directory / "server.log"
    with log.open("wb") as stream, subprocess.Popen(args, cwd=PACKAGE.parent, env=env, stdout=stream,
                                                     stderr=subprocess.STDOUT) as process:
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                output = log.read_text(encoding="utf-8", errors="replace")
                match = re.search(r"http://127\.0\.0\.1:\d+/", output)
                if match:
                    yield match.group(0).rstrip("/")
                    return
                if process.poll() is not None:
                    break
                time.sleep(.05)
            raise RuntimeError("Could not start qyx demo:\n" + log.read_text(encoding="utf-8", errors="replace"))
        finally:
            process.terminate()
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


class UploadWorkflowTest(unittest.TestCase):
    def test_job_directory_lock_is_released(self):
        from .jobs import Jobs

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = Jobs(root)
            try:
                with self.assertRaisesRegex(RuntimeError, "另一个"):
                    Jobs(root)
            finally:
                first.close()
            Jobs(root).close()

    @unittest.skipUnless(has_part_library(), "Requires a complete LDraw parts library")
    def test_same_filename_uses_current_photo_design(self):
        def reply_to(payload):
            prompt = payload['messages'][0]['content']
            datum = payload['messages'][1]['content'][1]['image_url']['url'].split(',', 1)[1]
            with Image.open(io.BytesIO(base64.b64decode(datum))) as submitted:
                wide = submitted.width > submitted.height
            color = 70 if wide else 7
            if prompt.startswith('Visually compare'):
                self.assertEqual(len(payload['messages'][1]['content']), 3)
                return {'decision': 'accept', 'reason': '可见立面相符。'}
            if prompt.startswith('Observe the uploaded building'):
                return {'family': 'blocks', 'view': 'front', 'description': '宽矮木屋' if wide else '高石屋',
                        'details': [], 'masses': [{'name': '主楼', 'left': 0, 'right': 100, 'depth': 'middle',
                        'wall_color': color, 'floors': 1 if wide else 2, 'roof': 'flat', 'roof_color': 72}]}
            return {'family': 'blocks', 'volumes': [
                {'mass': 0, 'rect': [0, 0, 100, 42], 'eave': 25 if wide else 65,
                 'wall_color': color, 'roof': 'flat', 'windows': [30, 70]}]}

        with tempfile.TemporaryDirectory() as tmp, vision_provider(reply_to=reply_to) as (endpoint, calls), requests.Session() as client:
            client.trust_env = False
            directory = Path(tmp) / 'demo'
            with demo(directory, endpoint) as url:
                write_settings(directory / 'test.env', endpoint, TEST_KEY)
                jobs = url + '/api/architecture/jobs'
                results = []
                for size, tone in [((30, 12), '#633724'), ((16, 24), '#888888')]:
                    raw = io.BytesIO()
                    Image.new('RGB', size, tone).save(raw, 'PNG')
                    response = client.post(jobs, json={'name': 'house.png', 'data': base64.b64encode(raw.getvalue()).decode()}, timeout=5)
                    response.raise_for_status()
                    job = response.json()
                    self.assertEqual(job['source']['sha256'], hashlib.sha256(raw.getvalue()).hexdigest())
                    deadline = time.monotonic() + 90
                    while time.monotonic() < deadline and job['status'] not in ('done', 'failed'):
                        job = client.get(jobs + '/' + job['id'], timeout=5).json()
                        time.sleep(.1)
                    self.assertEqual(job['status'], 'done', job)
                    outputs = {key: client.get(url + job['files'][key], timeout=5).json()
                               for key in ('design', 'observations', 'parameters')}
                    self.assertEqual(outputs['design']['volumes'][0]['wall_color'], outputs['parameters']['blocks'][0]['wall'])
                    results.append((job, outputs))
        self.assertEqual(len(calls), 6)
        self.assertNotEqual(results[0][0]['id'], results[1][0]['id'])
        self.assertNotEqual(results[0][0]['source']['sha256'], results[1][0]['source']['sha256'])
        self.assertNotEqual(results[0][1]['parameters'], results[1][1]['parameters'])

    @unittest.skipUnless(has_part_library(), "Requires a complete LDraw parts library")
    def test_photo_to_downloads(self):
        parameters = json.loads((PACKAGE / "examples/library.json").read_text())
        # Changing the rib count distinguishes generated parameters from the demo fixture.
        parameters["ribs_per_wing"] -= 2
        photo = facade_jpeg()
        upload = {"name": "library.jpeg", "data": base64.b64encode(photo).decode()}
        with tempfile.TemporaryDirectory() as temporary, requests.Session() as client, vision_provider(parameters) as provider:
            client.trust_env = False
            endpoint, seen = provider
            directory = Path(temporary) / "demo"
            with demo(directory, endpoint) as url:
                self.assertFalse(client.get(url + "/api/architecture/config", timeout=5).json()["configured"])
                self.assertEqual(client.post(url + "/api/architecture/jobs", json=upload, timeout=5).status_code, 503)
                write_settings(directory / "test.env", endpoint, TEST_KEY)
                homepage = client.get(url + "/", timeout=5).text
                for element in ("mode2dButton", "mode3dButton", "modeSceneButton", "modeArButton", "arch-workspace"):
                    self.assertIn(f'id="{element}"', homepage)
                for asset in ("three-pipeline.js", "scene-lego.js", "aruco-panel.js"):
                    response = client.get(f"{url}/static/{asset}", timeout=5)
                    response.raise_for_status()
                    self.assertGreater(len(response.content), 100)
                client.get(url + "/api/3d/bootstrap", timeout=5).raise_for_status()
                self.assertTrue(client.get(url + "/api/architecture/config", timeout=5).json()["configured"])
                jobs = url + "/api/architecture/jobs"
                bad_upload = {"name": "bad.jpg", "data": base64.b64encode(b"not an image").decode()}
                self.assertEqual(client.post(jobs, json=bad_upload, timeout=5).status_code, 400)
                self.assertEqual(len(seen), 0)
                response = client.post(jobs, json=upload, timeout=5)
                self.assertEqual(response.status_code, 202, response.text)
                status_url = jobs + "/" + response.json()["id"]
                deadline = time.monotonic() + 150
                while time.monotonic() < deadline:
                    status = client.get(status_url, timeout=5).json()
                    if status["status"] in ("failed", "done"):
                        break
                    time.sleep(.2)
                if status["status"] != "done":
                    build_log = directory / "jobs" / status["id"] / "build.log"
                    log_tail = build_log.read_text()[-1200:] if build_log.is_file() else ""
                    self.fail(f"{status}\n{log_tail}")
                self.assertEqual(status["family"], "louver_atrium")
                self.assertEqual(status["source"], {"kind": "photo", "name": "library.jpeg",
                                                    "sha256": hashlib.sha256(photo).hexdigest()})
                observation = client.get(url + status["files"]["observations"], timeout=5).json()
                self.assertIn("copper", observation["description"])
                artifacts = {}
                for key in ("glb", "mpd", "parameters", "bom", "preview", "attribution"):
                    response = client.get(url + status["files"][key], timeout=20)
                    response.raise_for_status()
                    artifacts[key] = response.content

                validation_path = directory / "jobs" / status["id"] / "vision-validation-1.json"
                feedback = json.loads(validation_path.read_text())
                self.assertEqual(json.loads(feedback["model_output"]), {"family": "invalid"})
                self.assertIn("family", feedback["reason"])
                self.assertEqual(client.get(url + f'/api/architecture/jobs/{status["id"]}/files/vision-validation-1.json', timeout=5).status_code, 404)

        self.assertEqual(len(seen), 3)
        for path, authorization, payload in seen:
            self.assertEqual(path, "/v1/chat/completions")
            self.assertEqual(authorization, "Bearer " + TEST_KEY)
            self.assertEqual(payload["model"], "local-test-model")
            self.assertIs(payload["enable_thinking"], False)
        observation_call, initial, repaired = [item[2]["messages"] for item in seen]
        self.assertIn("copper", json.dumps(initial))
        self.assertNotIn('"blocks": [{', json.dumps(observation_call))
        self.assertEqual(repaired[:len(initial)], initial)
        self.assertEqual(json.loads(repaired[-2]["content"]), {"family": "invalid"})
        self.assertEqual(repaired[-1]["role"], "user")
        self.assertIn("family", repaired[-1]["content"])
        image_url = next(item["image_url"]["url"] for item in initial[1]["content"] if item["type"] == "image_url")
        prefix, encoded = image_url.split(",", 1)
        self.assertEqual(prefix, "data:image/jpeg;base64")
        with Image.open(io.BytesIO(base64.b64decode(encoded, validate=True))) as sent, Image.open(io.BytesIO(photo)) as original:
            self.assertEqual(sent.size, original.size)
            diff = ImageChops.difference(sent.convert("RGB"), original.convert("RGB"))
            self.assertLess(max(ImageStat.Stat(diff).mean), 5.0)

        self.assertEqual(json.loads(artifacts["parameters"]), parameters)
        self.assertIn(b"LDraw", artifacts["attribution"])
        with Image.open(io.BytesIO(artifacts["preview"])) as preview:
            self.assertEqual(preview.format, "PNG")
            self.assertGreater(min(preview.size), 100)
            self.assertGreater(max(ImageStat.Stat(preview.convert("RGB")).stddev), 5)
        mpd = Counter()
        for line in artifacts["mpd"].decode().splitlines():
            if line.startswith("1 "):
                values = line.split()
                mpd[values[-1].removesuffix(".dat"), values[1]] += 1
        bom = {(row["part"], row["color_code"]): int(row["quantity"])
               for row in csv.DictReader(io.StringIO(artifacts["bom"].decode()))}
        self.assertGreater(status["part_count"], 0)
        self.assertEqual(sum(mpd.values()), status["part_count"])
        self.assertEqual(mpd, bom)
        glb = artifacts["glb"]
        magic, version, total_size, json_size, chunk = struct.unpack_from("<4sIII4s", glb)
        self.assertEqual((magic, version, total_size, chunk), (b"glTF", 2, len(glb), b"JSON"))
        document = json.loads(glb[20:20 + json_size])
        mesh_parts = [tuple(mesh["name"].rsplit("_", 1)) for mesh in document["meshes"]]
        self.assertEqual(Counter(mesh_parts[node["mesh"]] for node in document["nodes"]), mpd)


if __name__ == "__main__":
    unittest.main()
