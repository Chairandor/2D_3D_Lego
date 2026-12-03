"""Measure the projected outline of a single subject on an isolated studio background."""
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageOps


def _largest_subject(mask):
    """Require one connected foreground, allowing small isolated labels or specks."""
    foreground = np.flatnonzero(mask)
    if foreground.size < 0.05 * mask.size:
        return None
    raster = Image.fromarray(mask.astype('uint8') * 255)
    # Sample foreground pixels across several rows in case the first falls on a label.
    for index in (len(foreground) // 2, len(foreground) // 4, 3 * len(foreground) // 4):
        y, x = divmod(int(foreground[index]), mask.shape[1])
        if raster.getpixel((x, y)) != 255:
            continue
        ImageDraw.floodfill(raster, (x, y), 128)
        subject = np.asarray(raster) == 128
        if subject.sum() >= 0.85 * foreground.size:
            return subject
        raster.paste(0, mask=Image.fromarray(subject))
    return None


def measure_silhouette(path: str | Path) -> dict | None:
    """Return image-plane proportions only when a single isolated subject is measurable."""
    with Image.open(path) as source:
        upright = ImageOps.exif_transpose(source)
        upright.thumbnail((480, 480), Image.Resampling.LANCZOS)
        rgba = np.asarray(upright.convert('RGBA'), dtype=np.int16)
    if min(rgba.shape[:2]) < 24:
        return None
    bands = [rgba[:2], rgba[-2:], rgba[:, :2], rgba[:, -2:]]
    if all(np.mean(edge[..., 3] <= 8) >= .98 for edge in bands):
        mask = rgba[..., 3] >= 100
    else:
        # Composite partial transparency on white, matching the pixels sent to vision.
        if np.any(rgba[..., 3] < 255):
            alpha = rgba[..., 3:] / 255.
            rgba[..., :3] = rgba[..., :3] * alpha + 255 * (1 - alpha)
        edges = [edge[..., :3].reshape(-1, 3) for edge in bands]
        background = np.median(np.concatenate(edges), axis=0)
        if min(background) < 173:
            return None
        for edge in edges:
            if np.mean(np.max(np.abs(edge - background), axis=1) <= 12) < .98:
                return None
        mask = np.max(np.abs(rgba[..., :3] - background), axis=2) > 28

    body = _largest_subject(mask)
    if body is None:
        return None
    ys, xs = np.nonzero(body)
    left, right, top, bottom = int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())
    width, height = right - left + 1, bottom - top + 1
    if min(left, top, body.shape[1] - right - 1, body.shape[0] - bottom - 1) < 1:
        return None
    if min(width, height) < 16 or body.sum() < .32 * width * height:
        return None

    cropped = body[top:bottom + 1, left:right + 1]
    roofs = cropped.argmax(axis=0)
    # A three-column median suppresses a single aerial, pixel or antialiasing spike.
    skyline = []
    for x_percent in range(5, 100, 5):
        x = round((width - 1) * x_percent / 100)
        roof_row = float(np.median(roofs[max(0, x-1):min(width, x+2)]))
        skyline.append([x_percent, round(100 * (height - 1 - roof_row) / (height - 1))])
    return {'projected_width_over_height': round(width / height, 3), 'skyline': skyline}
