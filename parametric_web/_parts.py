"""Standard LDraw part packing from build_ranch_architectural, using job-local state."""
import math

import numpy as np

from ._ldraw import resolve

# Tuple = width in X, depth in Z, real LDraw part number.
BRICKS = [(8, 2, '3007'), (6, 2, '2456'), (4, 2, '3001'), (3, 2, '3002'),
          (2, 2, '3003'), (8, 1, '3008'), (6, 1, '3009'), (4, 1, '3010'),
          (3, 1, '3622'), (2, 1, '3004'), (1, 1, '3005')]
PLATES = [(16, 16, '91405'), (16, 8, '92438'), (12, 6, '3028'), (8, 6, '3036'),
          (12, 4, '3029'), (8, 4, '3035'), (6, 4, '3032'), (4, 4, '3031'),
          (8, 2, '3034'), (6, 2, '3795'), (4, 2, '3020'), (3, 2, '3021'),
          (2, 2, '3022'), (8, 1, '3460'), (6, 1, '3666'), (4, 1, '3710'),
          (3, 1, '3623'), (2, 1, '3023'), (1, 1, '3024')]


def yaw(angle: float) -> np.ndarray:
    value = math.radians(angle)
    c, s = round(math.cos(value), 9), round(math.sin(value), 9)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


class Parts:
    def __init__(self):
        self.parts = []

    def add(self, part: str, color: int, x: float, y: float, top: float,
            module: str, angle: float = 0, matrix: np.ndarray | None = None) -> None:
        if len(self.parts) >= 25_000:
            raise ValueError("The model exceeds the interactive limit of 25,000 parts.")
        resolve(part + '.dat')
        self.parts.append({'part': part, 'color': color, 'position': [20*x, -8*top, 20*y],
                      'matrix': (yaw(angle) if matrix is None else matrix).ravel().tolist(),
                      'module': module})


    def cover(self, layer: np.ndarray, z: float, height: int, module: str,
              catalog: list | None = None, xoff: int = 0, yoff: int = 0) -> None:
        """Tile a coloured horizontal mask exactly, without overlap or scaled parts."""
        catalog = catalog or (BRICKS if height == 3 else PLATES)
        options = []
        for width, depth, number in catalog:
            options.append((width, depth, number, 0))
            if width != depth:
                options.append((depth, width, number, 90))
        options.sort(key=lambda p: p[0]*p[1], reverse=True)
        working = layer.copy()
        seeds = np.argwhere(working >= 0)
        if int(z) % 2:
            seeds = seeds[::-1]
        for seed_x, seed_y in seeds:
            code = int(working[seed_x, seed_y])
            if code < 0:
                continue
            for width, depth, number, angle in options:
                # Alternating traversal also alternates the anchoring corner.
                x = int(seed_x - width + 1) if int(z) % 2 else int(seed_x)
                y = int(seed_y - depth + 1) if int(z) % 2 else int(seed_y)
                if x < 0 or y < 0 or x+width > working.shape[0] or y+depth > working.shape[1]:
                    continue
                block = working[x:x+width, y:y+depth]
                if np.all(block == code):
                    self.add(number, code, xoff+x+width/2, yoff+y+depth/2, z+height, module, angle)
                    working[x:x+width, y:y+depth] = -1
                    break
            else:
                raise ValueError(f'Cannot cover {seed_x}, {seed_y}, {z}')
        assert np.all(working == -1)
