"""Silhouette registration tests on synthetic occupancies and known rotations."""
from importlib.util import find_spec
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import match_stage
from run import height_cm


class Height(unittest.TestCase):
    def test_cache_depends_on_sheet_and_rig(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root/"sheet.png"
            src.write_bytes(b"source")
            cfg = dict(conform=dict(match_silhouette=True), input=dict(body_sheet=str(src)),
                       paths=dict(ue_project=str(root/"Test.uproject")))
            paths = dict(work=tmp,rig_pkg="/Game/Rig",char_name="Demo")
            record = dict(signature=match_stage.signature(cfg,paths), files={},
                          settings=dict(play={},studio_pose={"arms_down_deg":3.}))
            (root/"match_record.json").write_text(json.dumps(record))
            self.assertTrue(match_stage.restore(cfg,paths))
            self.assertEqual(cfg["snapshot"]["studio_pose"]["arms_down_deg"],3.)
            src.write_bytes(b"changed")
            self.assertFalse(match_stage.restore(cfg,paths))
            src.write_bytes(b"source")
            (root/"Content/Rig").mkdir(parents=True)
            (root/"Content/Rig/Demo_Body.uasset").touch()
            self.assertFalse(match_stage.restore(cfg,paths))

    def test_units(self):
        for value in ("5ft 2in", "5'2\"", "157.48 cm", "5′2″", 157.48):
            self.assertEqual(height_cm(value), 157.48)
        for bad in ("NaN", "5ft12in", "0 cm", "5.2ft", "170m"):
            with self.assertRaises(ValueError):
                height_cm(bad)


@unittest.skipUnless(all(find_spec(x) for x in ("cv2","numpy","scipy")), "Install turnaround requirements")
class Alignment(unittest.TestCase):
    def test_opposite_reference_consistency(self):
        import numpy as np
        from silhouette_fit import reference_consistency
        mask = np.zeros((50,30),bool)
        mask[6:45,5:20] = True
        other = np.pad(mask[:,::-1], ((0,0),(8,0)))
        self.assertEqual(reference_consistency(mask,other,12,26,5,.2)["iou"],1.)
        other[10,20] = False
        self.assertEqual(reference_consistency(mask,other,12,26,5,.2)["different_pixels"],1)

    def test_project_at_risk_faces_only(self):
        import numpy as np
        from silhouette_surface import constrain_depth, relax, limits
        v = np.array([[0.,0.,0.],[1.,0.,0.],[0.,1.,0.],[0.,1.,0.],[0.,2.,0.]])
        f = np.array([[0,1,2]])
        free = np.array([False,False,True,True,True])
        dy = np.array([0.,0.,-2.,-2.,3.])
        change = constrain_depth(v,f,dy,free)
        np.testing.assert_allclose(change, [0.,0.,-.82,-.82,3.], atol=1.e-5)
        smooth = relax(v,f,dy,free)
        self.assertEqual(smooth[2],smooth[3])
        np.testing.assert_allclose(smooth[:2],0.)
        mask = np.array([[0,1,1,0,0],[0,0,0,0,0]],bool)
        np.testing.assert_allclose(limits(mask,[0],2.,1,.1), [[-.05,.05]])
        with self.assertRaises(ValueError):
            limits(mask,[1],2.,1,.1)

    def test_width_alone_misses_translation(self):
        import numpy as np
        from silhouette_fit import contour_stats
        mask = np.zeros((100,100),bool)
        mask[10:90,30:70] = True
        self.assertEqual(contour_stats(mask,mask,.1)["iou"],1.)
        shifted = np.roll(mask,10,axis=1)
        stats = contour_stats(mask,shifted,.1)
        self.assertAlmostEqual(stats["iou"], .6)
        self.assertAlmostEqual(stats["p95_edge_cm"],1.)
        self.assertEqual(stats,contour_stats(shifted,mask,.1))

    def test_bounded_shared_fit(self):
        from silhouette_fit import minimize_views
        def cost(params):
            return (params["arm"]-3)**2 + (params["leg"]-12)**2
        best,h = minimize_views(cost,dict(arm=(-5,5),leg=(0.,7.)),dict(arm=0.,leg=0.))
        self.assertAlmostEqual(best["arm"],3.,delta=.1)
        self.assertTrue(6.9 < best["leg"] <= 7)
        self.assertTrue(all(a>=b for a,b in zip(h,h[1:])))
