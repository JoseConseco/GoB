"""Run with Blender: blender --background --factory-startup --python this_file.py"""

import sys
import unittest
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import bmesh
import bpy


ADDON_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ADDON_ROOT.parent))
geometry = import_module(f"{ADDON_ROOT.name}.geometry")


class ExportNgonTests(unittest.TestCase):
    def make_object(self, coords, faces):
        mesh = bpy.data.meshes.new("Source")
        self.addCleanup(bpy.data.meshes.remove, mesh)
        mesh.from_pydata(coords, [], faces)
        obj = bpy.data.objects.new("Test", mesh)
        self.addCleanup(bpy.data.objects.remove, obj, do_unlink=True)
        bpy.context.scene.collection.objects.link(obj)
        return obj

    def export(self, obj, rejoin):
        prefs = SimpleNamespace(
            performance_profiling=False, debug_output=False,
            export_modifiers="ONLY_EXPORT", export_ngon_quads=rejoin,
        )
        bpy.context.view_layer.update()
        with patch.object(geometry.utils, "prefs", return_value=prefs):
            mesh = geometry.apply_modifiers(obj)
        self.addCleanup(bpy.data.meshes.remove, mesh)
        return mesh

    def test_rejoin_respects_source_faces_and_data(self):
        faces = [(0, 1, 2, 3, 4), (3, 2, 5, 6, 7)]
        obj = self.make_object(
            [(-3, 1, 0), (-1, -3, 0), (0, 0, 0), (0, 4, 0),
             (-3, 8, 0), (1, -3, 0), (3, 1, 0), (1, 6, 0)], faces,
        )
        src = obj.data
        # An unrestricted join would remove the shared, unmarked edge (2, 3).
        for edge in src.edges:
            edge.use_seam = edge.key == (0, 1)
        geometry.set_sculpt_face_set_attribute(src, [11, 22])
        geometry._set_sculpt_mask_attribute(src, [i / 8 for i in range(8)])
        uv = src.uv_layers.new()
        for face in src.polygons:
            for loop in face.loop_indices:
                uv.data[loop].uv = (src.loops[loop].vertex_index / 8, face.index)

        triangles = self.export(obj, False)
        self.assertEqual([len(p.vertices) for p in triangles.polygons], [3] * 6)
        result = self.export(obj, True)
        self.assertEqual(sorted(len(p.vertices) for p in result.polygons), [3, 3, 4, 4])
        self.assertEqual([tuple(p.vertices) for p in src.polygons], faces)
        self.assertIn((2, 3), result.edge_keys)
        self.assertEqual([e.key for e in result.edges if e.use_seam], [(0, 1)])
        masks = result.attributes[".sculpt_mask"].data
        self.assertEqual([m.value for m in masks], [i / 8 for i in range(8)])
        sets = geometry.get_sculpt_face_set_attribute(result).data
        for face in result.polygons:
            source = {11: 0, 22: 1}[sets[face.index].value]
            self.assertTrue(set(face.vertices).issubset(faces[source]))
            for loop in face.loop_indices:
                actual = result.uv_layers.active.data[loop].uv
                self.assertEqual(tuple(actual), (result.loops[loop].vertex_index / 8, source))

    def test_concave_ngon_and_existing_quad(self):
        quad = (5, 6, 7, 8)
        obj = self.make_object(
            [(0, 0, 0), (3, 0, 0), (3, 3, 0), (1, 1, 0), (0, 3, 0),
             (4, 0, 0), (6, 0, 0), (4.5, 0.5, 0), (4, 2, 0)],
            [(0, 1, 2, 3, 4), quad],
        )
        result = self.export(obj, True)
        self.assertIn(quad, [tuple(p.vertices) for p in result.polygons])
        generated = [p for p in result.polygons if 5 not in p.vertices]
        self.assertAlmostEqual(sum(p.area for p in generated), 6.0)
        for face in generated:
            self.assertIn(len(face.vertices), (3, 4))
            self.assertGreater(face.normal.z, 0)
            if len(face.vertices) == 4:
                v = [result.vertices[i].co for i in face.vertices]
                for i in range(4):
                    self.assertGreater((v[i-1] - v[i-2]).cross(v[i] - v[i-1]).z, 0)

    def test_invalid_diagonal_is_never_left_for_zbrush(self):
        for tip in [(0.5, 0.5, 0), (1, 1, 2), (1, 1, 0)]:
            for shift in (0, 1):
                with self.subTest(tip=tip, shift=shift):
                    bm = bmesh.new()
                    self.addCleanup(bm.free)
                    verts = [bm.verts.new(co) for co in
                             [(0, 0, 0), (2, 0, 0), tip, (0, 2, 0)]]
                    face = bm.faces.new(verts[shift:] + verts[:shift])
                    geometry._split_unsafe_quad(face)
                    self.assertEqual(len(bm.faces), 2)
                    self.assertIsNotNone(bm.edges.get((verts[0], verts[2])))


if __name__ == "__main__":
    unittest.main(argv=[__file__])
