"""Synthetic display form and capture checks. No licensed mesh or real image required."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import cv2
import trimesh

from body_sheet import mannequin_mask
import mannequin_sweep as turn
from reference_views import save


class TurnTests(unittest.TestCase):
    def test_reuse_requires_matching_mannequin_guides_scale_and_sections(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            template = root/"likeness"
            form = dict(mannequin_source="draft",height_cm=160,body_guides={"floor":550})
            self.assertIsNone(turn.fitted_surface(template,form,.32))
            sections = {"Chest":{"width_cm":28.3}}
            pose = {"arms_down_deg":3.4}
            surface = {"vertices":[[0,0,1]],"delta":[[0,1,0]]}
            for name,data in (
                    ("config.resolved", {"input":form}),
                    ("body_measurements",dict(height_cm=160,sections=sections)),
                    ("surface_fit",{"studio_pose":pose}),
                    ("silhouette_fit",dict(cm_per_pixel=.32,hand_scale=.86)),
                    ("surface_delta",surface)):
                (root/(name+".json")).write_text(json.dumps(data))
            for updates in ({"height_cm":158},{"mannequin_source":"older"},{"body_guides":{"floor":545}}):
                self.assertIsNone(turn.fitted_surface(template,{**form,**updates},.32))
            self.assertIsNone(turn.fitted_surface(template,form,.34))
            with patch.object(turn,"measure",return_value=({}, {}, {})):
                self.assertIsNone(turn.fitted_surface(template,form,.32))
            with patch.object(turn,"measure",return_value=(sections,{},{})):
                self.assertEqual(turn.fitted_surface(template,form,.32),(pose,.86,surface))

    def test_surface_template_must_match_in_bind_space(self):
        surface = {"vertices":[[0,0,1]],"delta":[[0,1,0]]}
        with patch("body_skin.Skin") as skin:
            skin.return_value.vertices = np.array([[0.,.1,1.]])
            with self.assertRaisesRegex(ValueError,"different GLB template"):
                turn.template(Path("."),{},1.,surface)
            skin.return_value.with_delta.assert_not_called()

    def test_connected_floor_shadow_does_not_fill_leg_gap(self):
        image = np.full((550,290,3),60,np.uint8)
        image[15:290,87:203] = 176
        image[260:525,87:132] = image[260:525,158:203] = 176
        image[516:522,130:161] = 140
        mask = mannequin_mask(image)
        self.assertTrue(mask[320,101] and mask[180,145])
        self.assertFalse(mask[320,145] or mask[518,145])

    def test_bands_keep_arms_separate(self):
        m = np.zeros((500,300),bool)
        m[:250,106:194] = True
        m[110:275,52:82] = m[110:275,218:248] = True
        m[250:,110:144] = m[250:,156:190] = True
        w,gap,outer,inner,end,front,rear = turn.sections(dict(front=m,side=m,back=m),0,500)
        self.assertAlmostEqual(w[160]*500,44)
        self.assertAlmostEqual(gap[360]*500,6)
        self.assertAlmostEqual((end[160]-inner[160])*500,30)
        self.assertTrue(np.isnan(end[360]))

    def test_cap_closes_original_neck_and_has_one_apex(self):
        cylinder = trimesh.creation.cylinder(4,136,sections=32)
        cylinder.apply_translation([0,0,68])
        cylinder.update_faces(cylinder.face_normals[:,2]<.8)
        cylinder.remove_unreferenced_vertices()
        rim = np.flatnonzero(cylinder.vertices[:,2]>135.)
        r = cylinder.vertices[rim]
        rim = rim[np.argsort(np.arctan2(r[:,1],r[:,0]))]
        rows = np.zeros((7,500))
        rows[0] = .04
        rows[5],rows[6] = -.045,.051
        result = turn.blank_head(cylinder,rim,rows,160)
        self.assertTrue(result.is_volume)
        self.assertEqual(sum(result.vertices[:,2]==160),1)
        self.assertEqual(result.body_count,1)
        # Crown rounds continuously, with no cylindrical upper block.
        def width(z):
            points = result.vertices
            return np.ptp(points[np.abs(points[:,2]-z)<.23,0])
        self.assertLess(width(158),width(155))
        self.assertLess(width(155),width(152))

    def test_all_angles_and_bad_frames(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder/"mesh.npz").write_bytes(b"fixture")
            for angle in range(0,181,10):
                img = np.zeros((1000,512,4),np.uint8)
                img[50:950,200:300+angle//10] = (120,120,120,255)
                save(folder/f"frame_{angle:03d}.png",img)
            def encode(out,data,half_turn):
                self.assertTrue(half_turn)
                self.assertEqual(len(data),19)
                path = out/"video.mp4"
                path.write_bytes(b"test")
                return path
            with patch.object(turn.studio_sweep,"_loop",side_effect=encode):
                self.assertTrue(turn.review(folder,"draft",160,"Test").exists())
            report = json.loads((folder/"turn.json").read_text())
            self.assertEqual([s["angle_deg"] for s in report["sweep"]],list(range(0,181,10)))
            with np.load(folder/"silhouettes.npz") as masks:
                self.assertEqual(len(masks),19)
                self.assertEqual(masks["deg_000"].sum(),90000)
            save(folder/"frame_000.png",img)
            with self.assertRaisesRegex(ValueError,"Duplicate"):
                turn.review(folder,"draft",160,"Test")
            img[:5,205:210] = 255
            with self.assertRaisesRegex(ValueError,"clipped"):
                turn.inspect_frame(img,0)
