import copy
import unittest

from .grounding import validate_observations
from .photo_plan import compile_photo_plan, survey_mass_indices
from .test_grounding import survey, observed_mass


def layout():
    return dict(family="blocks", volumes=[
        dict(mass=0, rect=[0, 12, 100, 63], eave=33, pitch="normal", windows=[16, 50, 86], entry=50,
             ground_wall=7, gable_color=70),
        dict(mass=1, rect=[10, -3, 50, 12], eave=18, pitch="steep", attic_window=True, windows=[40, 64]),
        dict(evidence="右坡独立屋面窗突出", rect=[75, 14, 93, 24], bottom=27, eave=35,
             wall_color=70, roof="flat", windows=[45])],
        porch=dict(span=[0, 100], front=-15, back=-3, eave=15, entry=55, steps=True, rail=True,
                   posts=[0, 22, 48, 70, 100], sloped=True, roof_color=72, base_color=7, post_color=19),
        masonry_colors=[7], masonry_accents=[28,71])


class PhotoPlanTests(unittest.TestCase):
    def test_photo_layout_compiles_to_real_grid_and_preserves_distinguishing_details(self):
        obs, plan = survey(), layout()
        original = copy.deepcopy(plan)
        result = compile_photo_plan(plan, validate_observations(obs))
        self.assertEqual(plan, original)
        main, left, right = result['blocks']
        self.assertEqual((main['roof_axis'], left['roof_axis']), ('y', 'x'))
        self.assertEqual((main['wall'],left['wall']), (70,308))
        self.assertGreater(left['gable_window_width'], 0)
        self.assertEqual(right['roof'], 'flat')
        self.assertGreater(right['bottom'], left['bottom'] + sum(left['heights']))
        self.assertLess(left['rect'][1], main['rect'][1])
        self.assertTrue(all(b['rect'][1]>=0 for b in result['blocks'] + result['features']))
        self.assertEqual(result['masonry_accents'], [28,71])
        features = result['features']
        roof = next(f for f in features if f['kind']=='shed_roof')
        self.assertEqual((roof['rect'][2]%2, roof['rect'][3]%3), (0,0))
        self.assertTrue({19, 7}.issubset({f.get('color') for f in features}))
        self.assertTrue(any(f['kind']=='steps' for f in features))
        self.assertEqual(len(main['front']), 2)

    def test_observed_porch_survives_agent_omission(self):
        obs, plan = survey(), layout()
        del plan['porch']
        result = compile_photo_plan(plan, obs)
        roof = next(f for f in result['features'] if f['kind'] == 'canopy')
        self.assertAlmostEqual(roof['rect'][2] / result['blocks'][0]['rect'][2], 1.0, delta=.1)
        del obs['porch_span']
        with self.assertRaisesRegex(ValueError, 'covered porch'):
            compile_photo_plan(plan, obs)

    def test_reject_extra_major_volume_and_missing_observed_mass(self):
        obs, plan = survey(), layout()
        plan['volumes'].pop(0)
        with self.assertRaisesRegex(ValueError, 'every observed mass'):
            compile_photo_plan(plan, obs)
        plan = layout()
        del plan['volumes'][-1]['evidence']
        with self.assertRaisesRegex(ValueError, 'photo evidence'):
            compile_photo_plan(plan, obs)

    def test_glass_tower_survives_normalization_without_residential_details(self):
        obs = dict(family="blocks", view="front", description="一栋玻璃平顶塔楼", details=[], masses=[
            observed_mass('塔楼',0,100,'middle',12,272,'flat')])
        p = dict(family="blocks", volumes=[dict(mass=0,rect=[0,0,100,70],eave=285,style='glass',
                                               windows=[10,26,40,60,74,90], side_windows=[20,40,60,80])])
        result = compile_photo_plan(p, obs)
        only = result['blocks'][0]
        self.assertEqual((only['roof'],only['wall'],len(only['heights'])), ('flat',272,12))
        self.assertEqual(result['features'], [])
        self.assertEqual(len(only['front']),6)

    def test_incompatible_storey_scale_does_not_collapse_a_measured_volume(self):
        obs, plan = survey(), layout()
        obs['masses'][0]['floors'] = 24
        plan['volumes'][0]['eave'] = 5
        with self.assertRaisesRegex(ValueError, '24 storeys'):
            compile_photo_plan(plan, obs)

    def test_dormer_contacts_host_roof_and_orphan_is_rejected(self):
        obs, p = survey(), layout()
        extra = p['volumes'][-1]
        extra['bottom'], extra['eave'] = 90, 98
        result = compile_photo_plan(p, obs)
        host, _, dormer = result['blocks']
        self.assertGreaterEqual(dormer['bottom'], host['bottom']+sum(host['heights']))
        self.assertLessEqual(dormer['bottom'], host['bottom']+sum(host['heights'])+3+host['rect'][3]*.75)
        self.assertEqual(len(dormer['front']), 1)
        extra['rect'] = [75,-30,93,-25]
        with self.assertRaisesRegex(ValueError,'supporting footprint'):
            compile_photo_plan(p, obs)

    def test_preserve_independent_colonnade_only_and_apply_evidenced_corrections(self):
        obs, p = survey(), layout()
        p['details'] = [dict(kind='columns',rect=[0,-15,100,-3],bottom=0,top=15),
                        dict(kind='columns',rect=[70,60,100,63],bottom=0,top=18)]
        p['survey_corrections'] = [dict(mass=1, evidence='三角端朝向侧墙，檐口连贯。', roof='side_gable',wall_color=70)]
        p['volumes'][1].update(wall_color=19, gable_color=19)
        result = compile_photo_plan(p, obs)
        self.assertEqual(len([d for d in result['features'] if d['kind']=='columns']), 1)
        self.assertEqual(result['blocks'][1]['roof_axis'],'y')
        self.assertEqual(result['blocks'][1]['gable_color'],70)
        self.assertEqual(obs['masses'][1]['wall_color'],308)

    def test_disjoint_ground_mass_needs_an_observed_annex(self):
        obs, p = survey(), layout()
        p['volumes'][0]['rect'][1:] = [42,100,63]
        with self.assertRaisesRegex(ValueError, 'disconnected|supporting footprint'):
            compile_photo_plan(p, obs)

    def test_visible_wings_leave_host_wall_and_porch_leads_to_real_door(self):
        obs = dict(family='blocks', view='front_right', details=['covered_porch', 'steps'],
                   porch_span=[0, 79], porch_roof='sloped',
                   silhouette={'projected_width_over_height': 1.6},
                   masses=[observed_mass('主楼', 0, 100, 'middle', 2, 70, 'side_gable'),
                           observed_mass('前山墙', 4, 40, 'front', 2, 7, 'front_gable')])
        obs['masses'][0]['peak_height'], obs['masses'][1]['peak_height'] = 100, 76
        design = dict(family='blocks', volumes=[
            dict(mass=0, rect=[0,0,100,80], eave=95),
            dict(mass=1, rect=[4,10,40,50], eave=91, windows=[50], window_width=50)],
            porch=dict(span=[0,79], front=-20, back=3, entry=22, eave=40, steps=True))
        spec = compile_photo_plan(design, obs)
        outside, left = spec['blocks']
        steps = next(f for f in spec['features'] if f['kind'] == 'steps')
        self.assertLess(left['rect'][1], outside['rect'][1])
        self.assertGreater(left['rect'][1]+left['rect'][3], outside['rect'][1])
        self.assertEqual(steps['rect'][0]+steps['rect'][2]//2, left['rect'][0]+left['doors'][0]+2)
        self.assertTrue(any(f['kind']=='shed_roof' for f in spec['features']))
        self.assertGreater(left['front'][0][1], 4)
        self.assertLess(sum(left['heights']), sum(outside['heights']))
        # A taller isolated silhouette given the same design must retain extra height.
        obs['silhouette']['projected_width_over_height'] = 1.1
        taller = compile_photo_plan(design,obs)['blocks'][0]
        self.assertGreater(sum(taller['heights'])/taller['rect'][2],sum(outside['heights'])/outside['rect'][2])

    def test_open_porch_is_a_feature_and_sunroom_remains_enclosed(self):
        obs, plan = survey(), layout()
        m = observed_mass('Porch Area',0,100,'front',1,7,'flat')
        obs['masses'].append(m)
        plan['volumes'].append(dict(mass=2, rect=[0,-15,100,-3], eave=16))
        result = compile_photo_plan(plan, obs)
        self.assertEqual(len(result['blocks']),3)
        self.assertEqual(sum(f['kind']=='shed_roof' for f in result['features']),1)
        m.update(role='open_porch')
        plan['volumes'].pop()
        self.assertEqual(compile_photo_plan(plan,obs),result)
        m.update(role='enclosed', name='Enclosed porch sunroom')
        plan['volumes'].append(dict(mass=2, rect=[0,-15,100,-3], eave=16))
        self.assertEqual(len(compile_photo_plan(plan,obs)['blocks']),4)

    def test_masonry_under_timber_gable_and_windowed_roof_projection(self):
        obs, plan = survey(), layout()
        obs['masses'][1].update(roof='gable',wall_color=70)
        plan['volumes'][1].update(roof='front_gable',wall_color=7,ground_wall=7,gable_color=70,trim=308)
        raised=plan['volumes'][-1]
        raised.pop('bottom')
        raised.update(mount='roof', eave=50)
        result=compile_photo_plan(plan,obs)
        _, stone, dormer=result['blocks']
        self.assertEqual((stone['roof_axis'],stone['wall'],stone['gable_color'],stone['band']),('x',7,70,308))
        self.assertGreater(dormer['bottom'],6)

    def test_only_single_unindexed_dormer_can_claim_missing_survey_dormer(self):
        obs,p = survey(),layout()
        dormer = observed_mass('屋面窗',75,93,'middle',1,70,'flat')
        dormer['role'] = 'dormer'
        obs['masses'].append(dormer)
        p['volumes'][-1].update(rect=[75,2,93,12],mount='roof')
        self.assertEqual(survey_mass_indices(p,obs),[0,1,2])
        result = compile_photo_plan(p,obs)
        parent,_,window = result['blocks']
        self.assertGreater(window['rect'][1]+window['rect'][3],parent['rect'][1])
        self.assertGreater(window['bottom'],sum(parent['heights']))
        dormer['role'] = 'enclosed'
        with self.assertRaisesRegex(ValueError, 'observed mass'):
            compile_photo_plan(p,obs)

    def test_chimney_needs_photo_evidence(self):
        obs,p = survey(),layout()
        chimney=dict(kind='chimney', rect=[28,45,35,51], bottom=33, top=56)
        p['details']=[chimney]
        self.assertNotIn('chimney',[f['kind'] for f in compile_photo_plan(p,obs)['features']])
        chimney['evidence']='Two red brick courses with a black cap at the left end of the ridge.'
        self.assertIn('chimney',[f['kind'] for f in compile_photo_plan(p,obs)['features']])
        del chimney['evidence']
        obs['details'].append('chimney')
        self.assertIn('chimney',[f['kind'] for f in compile_photo_plan(p,obs)['features']])
