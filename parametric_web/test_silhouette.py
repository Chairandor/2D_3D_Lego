import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from .silhouette import measure_silhouette


class SilhouetteTests(unittest.TestCase):
    def measure(self, image, name, **save_options):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / name
            image.save(path, **save_options)
            return measure_silhouette(path)

    @staticmethod
    def house(background):
        image = Image.new('RGBA', (220, 160), background)
        draw = ImageDraw.Draw(image)
        draw.polygon([(30, 125), (30, 68), (110, 46), (189, 68), (189, 125)], fill='#473930')
        draw.rectangle((4, 17, 8, 19), fill='black')
        return image

    def test_studio_and_transparent_backgrounds_exclude_detached_marks(self):
        for bg, name in [('white', 'a.jpg'), ('#e8eeeb', 'a.webp'), ((50, 15, 170, 0), 'a.png')]:
            with self.subTest(name=name):
                image = self.house(bg)
                result = self.measure(image if name.endswith('png') else image.convert('RGB'), name)
                self.assertAlmostEqual(result['projected_width_over_height'], 2., delta=.04)
                skyline = dict(result['skyline'])
                self.assertGreaterEqual(skyline[50], 98)
                self.assertGreater(skyline[50], skyline[5] + 15)

    def test_uses_display_orientation(self):
        image = self.house('white').convert('RGB')
        exif = Image.Exif()
        exif[274] = 6
        result = self.measure(image, 'rotated.jpg', exif=exif)
        self.assertAlmostEqual(result['projected_width_over_height'], .5, delta=.02)

    def test_rejects_cropped_multiple_or_natural_subjects(self):
        multiple = self.house('white')
        ImageDraw.Draw(multiple).rectangle((20, 2, 180, 25), fill='black')
        landscape = self.house('#dcefff')
        ImageDraw.Draw(landscape).rectangle((0, 110, 219, 159), fill='#538852')
        for image in (multiple, landscape, self.house('white').crop((45, 0, 220, 160))):
            self.assertIsNone(self.measure(image, 'scene.png'))
