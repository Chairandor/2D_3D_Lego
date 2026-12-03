"""Render a small orthographic elevation from the same LDraw parts as the MPD."""
from functools import lru_cache
from itertools import product
from pathlib import Path
import math

import numpy as np
from PIL import Image, ImageDraw

from ._ldraw import palette, part_geometry


def render_facade_view(parts, view, output):
    """Show the front and the photographed side, with the camera near street level."""
    if view == 'front':
        render_front(parts, output)
        return
    yaw = math.radians(-24 if view == 'front_left' else 24)
    pitch = math.radians(7)
    c, s = math.cos(yaw), math.sin(yaw)
    cp, sp = math.cos(pitch), math.sin(pitch)
    rotation = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]]) @ np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    poses = [dict(part, position=rotation @ part['position'],
                  matrix=(rotation @ np.reshape(part['matrix'], (3, 3))).ravel()) for part in parts]
    render_front(poses, output)


def render_front(parts: list[dict], output: Path) -> None:
    # LDraw Y increases downwards and the front of the building points towards -Z.
    # Cache the small orthographic image of each repeated part and orientation.
    # Only a single part mesh is expanded at a time, even for a 25,000-piece model.
    colors = palette()

    @lru_cache(maxsize=128)
    def extents(number, rotation):
        points, _ = part_geometry(number + '.dat')
        vertices = points.reshape(-1, 3)
        corners = np.array(list(product(*zip(vertices.min(0), vertices.max(0)))))
        transformed = corners @ np.reshape(rotation, (3, 3)).T
        return transformed.min(0), transformed.max(0)

    placed = []
    low = np.full(2, np.inf)
    high = -low
    for part in parts:
        number, rotation = part['part'], tuple(part['matrix'])
        position = np.asarray(part['position'])
        corner, opposite = extents(number, rotation)
        low = np.minimum(low, position[:2] + corner[:2])
        high = np.maximum(high, position[:2] + opposite[:2])
        depth = position[2] + (corner[2] + opposite[2]) * .5
        placed.append((depth, number, rotation, part['color'], position[:2]))

    width, height = 1400, 760
    extent = np.maximum(1., high - low)
    scale = min((width-80)/extent[0], (height-80)/extent[1])
    origin = .5 * (np.array([width, height]) - extent * scale) - low * scale
    background = Image.new('RGB', (width, height), '#ebece6')
    lamp = np.array([-.3, -.5, -.81])

    @lru_cache(maxsize=128)
    def sprite(number, rotation, color):
        triangles, codes = part_geometry(number + '.dat')
        mesh = triangles @ np.reshape(rotation, (3, 3)).T
        xy = mesh[:, :, :2] * scale
        left = np.floor(xy.min(axis=(0, 1))).astype(int) - 1
        dimensions = np.ceil(xy.max(axis=(0, 1))).astype(int) - left + 2
        image = Image.new('RGBA', tuple(dimensions), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        xy = np.rint(xy - left).astype(int)
        normals = np.cross(mesh[:, 1]-mesh[:, 0], mesh[:, 2]-mesh[:, 0])
        lengths = np.linalg.norm(normals, axis=1)
        # Handle double-sided LDraw faces as in the GLB exporter.
        normals *= np.where(normals[:, 2] > 0, -1., 1.)[:, None]
        intensity = .67 + .33 * np.maximum(0., normals @ lamp / np.maximum(1e-8, lengths))
        rgb = np.empty((len(mesh), 3))
        for code in np.unique(codes):
            _, values, alpha = colors.get(color if code == 16 else int(code), colors[color])
            # Simulate the darker interior visible through facade glazing.
            rgb[codes == code] = np.array(values) * (.6 if alpha < 255 else 1.)
        rgb = np.clip(rgb * intensity[:, None], 0, 255).astype('uint8')
        visible = np.flatnonzero(np.abs(normals[:, 2]) * scale**2 > .3)
        for i in visible[np.argsort(mesh[visible, :, 2].mean(1))[::-1]]:
            draw.polygon(xy[i].ravel().tolist(), fill=tuple(rgb[i]))
        return image, left

    for _, number, rotation, color, pos in sorted(placed, key=lambda item: item[0], reverse=True):
        surface, offset = sprite(number, rotation, color)
        location = np.rint(pos * scale + origin + offset).astype(int)
        background.paste(surface, tuple(location), surface)
    background.resize((1050, 570), Image.Resampling.LANCZOS).save(output)
