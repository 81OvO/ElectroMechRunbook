"""Offline PAD edit on a temporary copy, with no editor calls."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import Mock

from build_eda import suppress

A = Path(__file__).resolve().parents[1]/"examples/blueprints/results/A"


class Suppression(unittest.TestCase):
    def test_record_boundaries(self):
        snapshot = json.loads((A/"reopen.json").read_bytes())
        for end in (b"", b"|\n", b"|\r\n"):
            with self.subTest(end=end), tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp)/"copy"
                shutil.copytree(A/"native/project", project)
                paths = [*project.rglob("*.epcb2"), *project.rglob("*.esch2")]
                for path in paths:
                    path.write_bytes(path.read_bytes().rstrip(b"|\r\n")+end)
                before = [p.read_bytes().splitlines(keepends=True) for p in paths]
                cli = Mock()
                cli.call.return_value = {"problems": []}
                suppress(project, ["C1"], cli, snapshot)
                for path, rows in zip(paths, before):
                    actual = path.read_bytes().splitlines(keepends=True)
                    self.assertEqual(actual[-1], rows[-1])
                    changed = [(a,b) for a,b in zip(rows,actual,strict=True) if a != b]
                    self.assertEqual(len(changed), 2)
                    for old, new in changed:
                        self.assertIn(b'"type":"PAD"', old)
                        self.assertIn(b'"topPasteExpansion":-', new)


    def test_post_clearance_in_cam(self):
        """Recompute the separate cross-layer hold, including pours."""
        import math
        import shapely as sh
        from emrgeo.discovery import discover

        records = json.loads((A.parents[1]/"post-clearance.json").read_bytes())
        seen, blocked = set(), set()
        for tag in ("A", "B", "Rev", "beam"):
            folder = A.parent/tag
            case = A.parents[2]/"active/case.json" if tag == "beam" else folder/"case.json"
            board = discover(folder/"native")
            for post in json.loads(case.read_bytes())["posts"]:
                xy = post["x"], post["y"]
                centre = sh.Point(xy)
                radius = max(post[k] for k in ("diameter", "flange", "bolt"))/2 + post["keepout"]
                diameter, = (d for a,b,d,plated in board.holes if not plated and a == b
                             and math.dist(a,xy) < .00001)
                for layer, plot in board.plots.items():
                    if not layer.startswith("L"):
                        continue
                    key = tag, post["hole"], layer
                    seen.add(key)
                    row, = (r for r in records if (r["case"], r["hole"], r["layer"]) == key)
                    self.assertEqual(row["centre"], list(xy))
                    self.assertEqual(row["nominal_npth"], diameter)
                    self.assertEqual(row["keepout_radius_mm"], radius)
                    copper = plot.image
                    flashes = [q for p,q,_ in plot.flashes if math.dist(p,xy) < .00001]
                    self.assertEqual(len(flashes), row["removed_isolated_npth_flash"])
                    if flashes:
                        shape, = flashes
                        self.assertTrue(shape.equals(shape.convex_hull))
                        self.assertLess(abs(shape.area - math.pi*(diameter/2)**2), .001)
                        self.assertTrue(all(math.dist(v,xy) <= diameter/2 + .000001
                                            for v in shape.exterior.coords))
                        self.assertTrue(any(shape.equals(s) for s in sh.get_parts(copper)))
                        copper = copper.difference(shape)
                    distance = centre.distance(copper)
                    self.assertGreater(distance, diameter/2)
                    self.assertAlmostEqual(distance, row["centre_distance_mm"], places=6)
                    self.assertAlmostEqual(distance-radius, row["gap_mm"], places=6)
                    area = centre.buffer(radius, quad_segs=512).intersection(copper).area
                    self.assertAlmostEqual(area, row["overlap_mm2"], places=6)
                    if distance < radius:
                        blocked.add(key)
        self.assertEqual(len(seen), len(records))
        self.assertEqual(len(records), 20)
        self.assertFalse(blocked)
