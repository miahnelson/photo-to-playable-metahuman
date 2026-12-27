"""Synthetic multi-view constraints and reference redraw measurements."""
from importlib.util import find_spec
import unittest

import numpy as np


@unittest.skipUnless(all(find_spec(d) for d in ("scipy","cv2")), "Install turnaround requirements")
class SurfaceTests(unittest.TestCase):
    def test_mirrored_runs_and_matching_direction(self):
        from silhouette_refine import edges,observations
        original = np.zeros((12,16),bool)
        original[3:10,4:12] = True
        moved = np.roll(original,2,axis=1)
        a,b = [edges(m,1,8,12,.5) for m in (original,moved)]
        rhs,w = observations(np.array([[-2,2.],[2.,2.]]),a,b,.5)
        np.testing.assert_allclose(rhs/w,1.,atol=.001)
        c = edges(moved[:,::-1],-1,8,12,.5)
        self.assertEqual(sorted(map(tuple,c)),sorted(map(tuple,b)))

    def test_face_projection_keeps_anchors_and_welds_uv_copies(self):
        from silhouette_refine import graph,project_faces
        v = np.array([[0.,0.,0.],[1.,0.,0.],[0.,1.,0.],[0.,1.,0.]],float)
        f = np.array([[0,1,2]])
        ids,lap = graph(v,f)
        self.assertEqual(lap.shape,(3,3))
        hold = np.ones(3,bool)
        hold[ids[2]] = False
        delta = np.zeros((3,3))
        delta[:,1] = -3.
        d = project_faces(v,f,ids,delta,hold)
        np.testing.assert_array_equal(d[:2],0.)
        np.testing.assert_allclose(d[2],d[3])
        self.assertGreaterEqual(1+d[2,1],.1)
        self.assertLess(d[2,1],0.)

    def test_redraw_displacement_is_not_aligned_away(self):
        from mannequin_precision import compare_panels
        source = np.full((400,175,3),50,np.uint8)
        source[25:375,48:128] = 174
        result,_ = compare_panels(source,np.roll(source,4,axis=0),.4)
        self.assertEqual(result["crown_shift_px"],4)
        self.assertEqual(result["floor_shift_px"],4)
        self.assertLess(result["iou"],1)
        self.assertGreater(result["mean_edge_cm"],0.)

    def test_crop_guides_on_original_canvas(self):
        from mannequin_precision import canvas_rows
        self.assertEqual(canvas_rows([[0,20,60,140],[60,10,140,150]],10,110),(30,130))
        with self.assertRaisesRegex(ValueError,"ordered row"):
            canvas_rows([[0,20,60,140],[60,40,140,150]],10,110)

    def test_precision_template(self):
        from reference_package import precision_prompt
        prompt = precision_prompt({},160,50,850,900,[0,40,90,140,180])
        for text in ("seamless flat grey mannequin","0, 40, 90, 140, 180","row 50","row 850",
                     "fixed level orthographic", "broad soft key 40 degrees", "160 cm"):
            self.assertIn(text,prompt)
        with self.assertRaises(ValueError):
            precision_prompt({},160,850,50,900,[0,40,90,140,180])
