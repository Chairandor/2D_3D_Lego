"""Resolve real LDraw part surfaces and export an instanced, detailed GLB."""
from __future__ import annotations

import json
import os
import re
import struct
from functools import lru_cache
from pathlib import Path

import numpy as np

from workbench.common.project_config import load_project_config


def _library_path() -> Path:
    root = Path(__file__).resolve().parents[1]
    load_project_config(root)
    if path := os.getenv('LDRAW_LIBRARY'):
        return Path(path).expanduser()
    from workbench.model_inputs.ui_3d_jobs import find_ldraw
    return find_ldraw(root)


LIBRARY = _library_path()


def has_part_library() -> bool:
    """Check the palette, a standard part and its primitive library before integration tests."""
    return all((LIBRARY / name).is_file() for name in ('LDConfig.ldr', 'parts/3001.dat', 'p/1-4cyli.dat'))


def palette() -> dict[int, tuple[str, tuple[int, int, int], int]]:
    colors = {}
    for line in (LIBRARY / 'LDConfig.ldr').read_text(encoding='utf-8', errors='replace').splitlines():
        match = re.match(r'0 !COLOUR (\S+)\s+CODE\s+(\d+)\s+VALUE #([0-9A-Fa-f]{6}).*', line)
        if match:
            name, code, rgb = match.groups()
            alpha = re.search(r'ALPHA\s+(\d+)', line)
            colors[int(code)] = (name, tuple(int(rgb[i:i+2], 16) for i in (0, 2, 4)),
                                 int(alpha[1]) if alpha else 255)
    return colors


@lru_cache(maxsize=None)
def resolve(name: str) -> Path:
    name = name.replace('\\', '/').lower()
    for directory in ('parts', 'p', 'parts/s', 'p/48'):
        path = LIBRARY / directory / name
        if path.exists():
            return path
    raise FileNotFoundError(name)


@lru_cache(maxsize=None)
def part_geometry(name: str) -> tuple[np.ndarray, np.ndarray]:
    """Return triangle vertices and per-triangle LDraw colours (16 inherits)."""
    triangles, colors = [], []
    ccw, invert = True, False
    for line in resolve(name).read_text(encoding='utf-8', errors='replace').splitlines():
        words = line.split()
        if not words:
            continue
        if words[0] == '0':
            if 'BFC' in words:
                if 'CCW' in words:
                    ccw = True
                elif 'CW' in words:
                    ccw = False
                if 'INVERTNEXT' in words:
                    invert = True
            continue
        kind = words[0]
        if kind not in {'1', '3', '4'}:
            continue
        code = int(words[1], 0) if words[1].lower().startswith('0x') else int(words[1])
        if kind == '1':
            values = np.array([float(x) for x in words[2:14]])
            transform = values[3:].reshape(3, 3)
            child_triangles, child_colors = part_geometry(' '.join(words[14:]))
            current = child_triangles @ transform.T + values[:3]
            if invert ^ (np.linalg.det(transform) < 0):
                current = current[:, [0, 2, 1]]
            triangles.append(current)
            colors.append(np.where(child_colors == 16, code, child_colors))
            invert = False
        else:
            vertices = np.array([float(x) for x in words[2:]]).reshape(-1, 3)
            indices = [[0, 1, 2]] if kind == '3' else [[0, 1, 2], [0, 2, 3]]
            current = vertices[np.array(indices)]
            if not ccw:
                current = current[:, [0, 2, 1]]
            triangles.append(current)
            colors.append(np.full(len(indices), code, dtype=np.int32))
    if not triangles:
        return np.empty((0, 3, 3)), np.empty(0, dtype=np.int32)
    return np.concatenate(triangles).astype(np.float32), np.concatenate(colors)


def export_glb(placements: list[dict], output: Path) -> None:
    """Use the exact MPD part transforms, shared meshes, and real studs/windows."""
    colors = palette()
    document = {'asset': {'version': '2.0', 'generator': 'LDraw architectural reconstruction',
                          'copyright': 'Geometry from the LDraw Parts Library (ldraw.org); see ldraw-attribution.txt'},
                'scene': 0, 'scenes': [{'nodes': []}], 'nodes': [], 'meshes': [],
                'materials': [], 'bufferViews': [], 'accessors': [], 'buffers': []}
    binary = bytearray()
    material_ids, mesh_ids = {}, {}

    def accessor(array: np.ndarray, target: int, vector: str) -> int:
        while len(binary) % 4:
            binary.append(0)
        start = len(binary)
        binary.extend(array.tobytes())
        view = len(document['bufferViews'])
        document['bufferViews'].append({'buffer': 0, 'byteOffset': start,
                                      'byteLength': array.nbytes, 'target': target})
        item = {'bufferView': view, 'componentType': 5126, 'count': len(array), 'type': vector}
        if vector == 'VEC3':
            item.update(min=array.min(axis=0).tolist(), max=array.max(axis=0).tolist())
        document['accessors'].append(item)
        return len(document['accessors']) - 1

    def material(code: int) -> int:
        if code not in material_ids:
            name, rgb, alpha = colors.get(code, ('Direct', (160, 160, 160), 255))
            material_ids[code] = len(document['materials'])
            document['materials'].append({'name': f'{code}_{name}', 'doubleSided': True,
                'pbrMetallicRoughness': {'baseColorFactor': [v / 255 for v in rgb] + [alpha / 255],
                                        'metallicFactor': 0.0, 'roughnessFactor': 0.28},
                **({'alphaMode': 'BLEND'} if alpha < 255 else {})})
        return material_ids[code]

    for placement in placements:
        name, color = placement['part'], placement['color']
        key = name, color
        if key not in mesh_ids:
            triangles, face_colors = part_geometry(name + '.dat')
            face_colors = np.where(face_colors == 16, color, face_colors)
            primitives = []
            for code in np.unique(face_colors):
                vertices = triangles[face_colors == code]
                normals = np.cross(vertices[:, 1] - vertices[:, 0], vertices[:, 2] - vertices[:, 0])
                lengths = np.linalg.norm(normals, axis=1)
                valid = lengths > 1e-8
                vertices, normals = vertices[valid], normals[valid] / lengths[valid, None]
                if not len(vertices):
                    continue
                positions = accessor(vertices.reshape(-1, 3).astype('<f4'), 34962, 'VEC3')
                normal = accessor(np.repeat(normals, 3, axis=0).astype('<f4'), 34962, 'VEC3')
                primitives.append({'attributes': {'POSITION': positions, 'NORMAL': normal},
                                   'material': material(int(code))})
            mesh_ids[key] = len(document['meshes'])
            document['meshes'].append({'name': f'{name}_{color}', 'primitives': primitives})
        transform = np.eye(4)
        transform[:3, :3] = np.array(placement['matrix']).reshape(3, 3)
        transform[:3, 3] = placement['position']
        # LDraw uses Y-down; the house front is -Z. Convert to glTF Y-up.
        conversion = np.diag([1., -1., -1., 1.])
        transform = conversion @ transform
        transform[:3, :] *= 0.0004  # glTF uses metres; one LDraw unit = 0.4 mm
        node_id = len(document['nodes'])
        document['nodes'].append({'name': f'{placement["module"]}_{node_id}_{name}',
                                  'mesh': mesh_ids[key], 'matrix': transform.T.ravel().tolist()})
        document['scenes'][0]['nodes'].append(node_id)
    while len(binary) % 4:
        binary.append(0)
    document['buffers'].append({'byteLength': len(binary)})
    encoded = json.dumps(document, separators=(',', ':')).encode()
    encoded += b' ' * (-len(encoded) % 4)
    total = 12 + 8 + len(encoded) + 8 + len(binary)
    output.write_bytes(struct.pack('<III', 0x46546C67, 2, total) + struct.pack('<I4s', len(encoded), b'JSON')
                       + encoded + struct.pack('<I4s', len(binary), b'BIN\0') + binary)
    print(f'Detailed GLB: {len(placements)} parts, {len(mesh_ids)} shared meshes, {total:,} bytes', flush=True)
