"""Regression checks for image-specific planning; no external API access."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from ._ldraw import has_part_library
from .grounding import check_grounding, validate_observations
from .photo_plan import compile_photo_plan
from .schema import agent_contract, validate_parameters
from .vision import VisionError, VisionSettings, _apply_visual_revision, generate_parameters


def observed_mass(name, left, right, depth, floors, wall, roof):
    return dict(name=name, left=left, right=right, depth=depth, floors=floors,
                wall_color=wall, roof_color=72, roof=roof)


def survey():
    return dict(family='blocks', view='front', description='前低后高，两座屋身的水平轮廓重叠。前廊横贯多数立面。',
                masses=[observed_mass('后部主楼', 0, 100, 'rear', 2, 70, 'side_gable'),
                        observed_mass('前部山墙', 10, 50, 'front', 1, 308, 'front_gable')],
                details=['covered_porch'], porch_span=[0, 100])


def plan():
    return dict(family='blocks', size=[48, 44], blocks=[
        dict(rect=[4, 16, 40, 24], floors=2, wall=70, roof='gable', roof_axis='y'),
        dict(rect=[8, 6, 16, 10], wall=308, roof='gable45', roof_axis='x', gable_window_width=4)],
        features=[dict(kind='shed_roof', rect=[4, 3, 40, 3], top=22, color=72),
                  dict(kind='columns', rect=[4, 3, 40, 1], bottom=6, top=20)])


class GroundingTests(unittest.TestCase):
    @unittest.skipUnless(has_part_library(), 'Requires the LDraw parts library to render the review.')
    def test_resumed_design_is_reviewed_again_against_image(self):
        observed = survey()
        design = dict(family='blocks', volumes=[
            dict(mass=0, rect=[0, 26, 100, 80], eave=45),
            dict(mass=1, rect=[10, 15, 50, 36], eave=25)],
            porch=dict(span=[0, 100], front=4, back=16, eave=20, sloped=True, entry=55))
        with tempfile.TemporaryDirectory() as temp, patch.object(VisionSettings, 'from_environment', return_value=None), \
                patch('parametric_web.vision._completion', return_value='{"decision":"accept","reason":"前廊可见"}') as api:
            path = Path(temp) / 'house.png'
            Image.new('RGB', (10, 8), '#888888').save(path)
            actual = generate_parameters(path, prior_observations=observed, prior_design=design)
            self.assertEqual(actual, compile_photo_plan(design, observed))
        self.assertEqual(api.call_count, 1)
        messages = api.call_args.args[1]
        self.assertEqual(len(messages[1]['content']), 3)
        self.assertTrue(messages[0]['content'].startswith('Visually compare'))

    def test_reviewed_roof_direction_and_color_reach_compiler(self):
        observed = survey()
        design = {'family': 'blocks', 'volumes': [
            {'mass': 0, 'rect': [0, 20, 100, 80], 'eave': 45, 'roof_color': 72},
            {'mass': 1, 'rect': [10, 10, 50, 35], 'eave': 25}],
            'porch': {'span': [0, 100], 'front': 0, 'back': 15, 'eave': 20}}
        review = {'decision': 'revise', 'reason': '主楼山墙的三角面朝前，表面是棕色屋瓦。',
                  'updates': [{'mass': 0, 'set': {'roof': 'front_gable', 'roof_color': 308}}]}
        revised = _apply_visual_revision(design, review, observed)
        compiled = compile_photo_plan(revised, observed)
        self.assertEqual(compiled['blocks'][0]['roof_axis'], 'x')
        self.assertEqual(compiled['blocks'][0]['roof_color'], 308)
        self.assertEqual(revised['volumes'][1], design['volumes'][1])
        self.assertEqual(design['volumes'][0]['roof_color'], 72)

    @unittest.skipUnless(has_part_library(), 'Requires the LDraw parts library to render the review.')
    def test_independent_survey_then_build_and_repair_from_the_same_image(self):
        obs = survey()
        design = dict(family='blocks', volumes=[
            dict(mass=0, rect=[0, 26, 100, 80], eave=45, windows=[20, 75]),
            dict(mass=1, rect=[10, 15, 50, 36], eave=25, windows=[40])],
            porch=dict(span=[0, 100], front=4, back=16, eave=20, sloped=True, entry=55))
        corrected = copy.deepcopy(design)
        corrected['porch']['post_color'] = 28
        expected = compile_photo_plan(corrected, obs)
        review = {'decision': 'revise', 'reason': '廊柱需改为石色，与照片可见柱身一致。'}
        confirmation = {'decision': 'accept', 'reason': '已核对修正后的廊柱。'}
        replies = iter([obs, {'family': 'blocks', 'volumes': []}, design, dict(review, design=corrected), confirmation])
        requests, failures, observed, designs, reviews = [], [], [], [], []

        def complete(config, messages):
            requests.append(copy.deepcopy(messages))
            return json.dumps(next(replies))

        config = VisionSettings('https://example.invalid', 'test', 'mock', 5)
        with tempfile.TemporaryDirectory() as tmp, patch.object(VisionSettings, 'from_environment', return_value=config), \
                patch('parametric_web.vision._completion', side_effect=complete):
            path = Path(tmp) / 'building.png'
            Image.new('RGB', (8, 8), '#735544').save(path)
            self.assertEqual(generate_parameters(path, on_observations=observed.append, on_design=designs.append, on_review=reviews.append,
                                                 on_invalid=lambda *issue: failures.append(issue)), expected)
        self.assertEqual(observed, [obs])
        self.assertEqual(len(failures), 1)
        self.assertEqual(designs[-1], corrected)
        self.assertEqual(reviews, [dict(confirmation, revised=True, changes=[review['reason']])])
        self.assertIn(failures[0][1], requests[2][-1]['content'])
        self.assertEqual([b['wall'] for b in expected['blocks']], [70, 308])
        self.assertTrue(requests[0][0]['content'].startswith('Observe the uploaded building'))
        self.assertNotIn('Executable parameter contract', requests[0][0]['content'])
        self.assertIn(obs['description'], requests[1][1]['content'][0]['text'])
        datum = requests[0][1]['content'][1]
        self.assertTrue(datum['image_url']['url'].startswith('data:image/jpeg;base64,'))
        self.assertEqual([r[1]['content'][1] for r in requests], [datum] * 5)
        rendered = requests[-1][1]['content'][2]['image_url']['url']
        self.assertTrue(rendered.startswith('data:image/jpeg;base64,'))
        self.assertNotEqual(rendered, requests[-2][1]['content'][2]['image_url']['url'])
        self.assertNotEqual(rendered, datum['image_url']['url'])
        self.assertNotIn('examples', agent_contract())

    def test_refuse_template_in_place_of_unrepresentable_subject(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(VisionSettings, 'from_environment', return_value=None), \
                patch('parametric_web.vision._completion', return_value='{"error":"unsupported_building"}') as provider:
            path = Path(tmp) / 'image.png'
            Image.new('RGB', (4, 4)).save(path)
            with self.assertRaises(VisionError) as fault:
                generate_parameters(path)
            self.assertEqual(fault.exception.code, 'unsupported_building')
            self.assertEqual(provider.call_count, 1)

    def test_setbacks_overlap_and_porch_are_checked(self):
        p, obs = plan(), survey()
        validate_parameters(p)
        validate_observations(obs)
        check_grounding(p, obs)
        p['blocks'][1]['rect'] = [44, 16, 16, 10]
        p['features'].clear()
        p['blocks'][1]['bays'] = [[1, 8, 12]]
        with self.assertRaises(ValueError) as fault:
            check_grounding(p, obs)
        for field in ('setback', 'overlap', 'covered porch', 'garage_door'):
            self.assertIn(field, str(fault.exception))

    def test_grounding_does_not_restrict_hand_authored_parameters(self):
        p = plan()
        p['blocks'][0]['wall'] = 19
        self.assertEqual(p, validate_parameters(p))
        with self.assertRaisesRegex(ValueError, 'observed color'):
            check_grounding(p, survey())

    def test_gable_window_shed_roof_and_color_are_checked(self):
        p = plan()
        p['blocks'][1]['gable_window_width'] = 12
        p['features'][0]['rect'] = [4, 3, 39, 4]
        with self.assertRaises(ValueError) as fault:
            validate_parameters(p)
        self.assertIn('gable_window_width', str(fault.exception))
        self.assertIn('shed_roof', str(fault.exception))
        p = plan()
        p['blocks'][1]['ground_wall'] = 19
        with self.assertRaisesRegex(ValueError, 'ground_wall'):
            check_grounding(p, survey())
