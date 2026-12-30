"""Synthetic layer mutations in disposable copies. No EDA process or live board."""
from contextlib import redirect_stdout
from hashlib import sha256
from importlib.util import find_spec
from io import BytesIO, StringIO
import json
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

import emr
from emrgeo.intake import load
from exports import reconcile
from layers import LayerError, read_layer, read_native


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
GEO = find_spec("numpy") is not None and find_spec("shapely") is not None
KINDS = {"PAD", "COMPONENT", "ATTR", "STRING", "LINE", "FILL", "POLY"}


def read(path):
    return json.loads(path.read_bytes())


def write(path, data):
    path.write_bytes(json.dumps(data, ensure_ascii=False).encode())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def cli(*args):
    out = StringIO()
    with redirect_stdout(out):
        code = emr.main(list(map(str, args)))
    return code, json.loads(out.getvalue())


def edits(payload, transform):
    lines = payload.decode("utf-8-sig").splitlines()
    section = None
    for n, raw in enumerate(lines):
        prefix, suffix = raw.split("||", 1)
        head = json.loads(prefix)
        data = json.loads(suffix.removesuffix("|")) if suffix != "|" else None
        if head["type"] == "DOCHEAD":
            section = data["docType"]
        if section not in ("PCB", "FOOTPRINT") or data is None:
            continue
        if transform(head, data, n + 1):
            lines[n] = json.dumps(head) + "||" + json.dumps(data) + ("|" if suffix.endswith("|") else "")
    return "\n".join(lines).encode()


def relocate(source):
    def move(head, data, line):
        if head["type"] in KINDS:
            head["layerId"] = data["layerId"] if source == "both" else data.pop("layerId")
            return True
    return move


class SingleLayer(unittest.TestCase):
    def test_proposal_examples(self):
        table = {1: {"layerType": "TOP", "use": True}, 2: {"layerType": "BOTTOM", "use": True},
                 11: {"layerType": "OUTLINE", "use": True}, 15: {"layerType": "SIGNAL", "use": False}}
        doc = {"docType": "PCB", "uuid": "synthetic", "layerId": 1}
        one = {"layerId": 1}
        for head, body, source in ((one, {}, "header"), ({}, one, "body"), (one, one, "both")):
            self.assertEqual(read_layer(doc, "LINE", "L7", head, body, table), dict(layer=1, source=source))
        for head, body, code, status in (
                (one, {"layerId": 2}, "LAYER_CONFLICT", 1),
                ({}, {}, "LAYER_MISSING", 1), ({}, {"layerId": 0}, "LAYER_INACTIVE", 1),
                ({"layerId": 15}, {}, "LAYER_INACTIVE", 1),
                *[({"layerId": value}, one, "LAYER_TYPE", 2) for value in ("1", True, None, 1.0)]):
            with self.subTest(head=head, body=body):
                with self.assertRaises(LayerError) as caught:
                    read_layer(doc, "LINE", "L7", head, body, table)
                e = caught.exception
                self.assertEqual((e.issue["code"], e.issue["id"], e.exit_code), (code, "L7", status))
        self.assertEqual(read_layer(doc, "POLY", "P1", {"layerId": 11}, {}, table)["layer"], 11)
        self.assertEqual(read_layer(doc, "VIA", "V1", {}, {"viaType": "NORMAL", "unusedInnerLayers": []},
                                    table)["span"], [1, 2])

    def test_four_native_inputs_and_synthetic_layouts(self):
        total = 0
        for case in ("A", "M", "B", "M4"):
            root = EXAMPLES / case / "native"
            raw = next(root.rglob("*.epcb2")).read_bytes()
            active = read(root / "readback.json")["active"]["uuid"]
            real = read_native(raw, active)
            total += len(real.pcb.of("LINE"))
            expected = 762 if case == "M4" else 116
            self.assertEqual(real.receipt()["counts"]["body"], expected)
            self.assertEqual(len([r for r in real.records if r["source"] == "deleted"]),
                             17 if case in ("M", "B") else 0)
            if case == "M4":
                spans = [r["span"] for r in real.records if r["kind"] == "VIA"]
                self.assertEqual(spans, [[1, 15, 16, 2]] * 77)
            for source in ("header", "both"):
                other = read_native(edits(raw, relocate(source)), active)
                self.assertEqual(other.docs, real.docs)
                self.assertEqual(other.receipt()["counts"][source], expected)
                self.assertNotEqual(real.digest, other.digest)
        self.assertEqual(total, 286)


class Copies(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.case("M")
        copytree(EXAMPLES / "A/native/project", self.home / "original")
        copytree(EXAMPLES / "guard/snapshot/project", self.home / "backup")
        self.guard = self.home / "guard.json"
        self.cfg = dict(read(EXAMPLES / "guard/move.json"), baseline="original", current="original",
                        candidate="M/native/project", rollback="backup")
        write(self.guard, self.cfg)

    def case(self, case):
        self.root = copytree(EXAMPLES / case, self.home / case)
        self.spec = self.root / "inspect.json"
        self.native = self.root / "native"
        self.project = self.native / "project/project.eprj3"
        self.pcb = next(self.native.rglob("*.epcb2"))
        self.raw = self.pcb.read_bytes()
        self.proof = self.native / "proof.json"
        self.rb = self.native / "readback.json"
        self.zip = self.native / "gerber.zip"

    def refresh(self, path):
        proof = read(self.proof)
        key = path.relative_to(self.native).as_posix()
        proof["files"][key] = digest(path)
        if path == self.pcb:
            rel = key.removeprefix("project/")
            for stage in ("save", "reopen"):
                proof[stage]["project"][rel] = digest(path)
            proof["reopen"]["input_project"][rel] = digest(path)
            self.cfg["candidate_files"][rel] = digest(path)
            write(self.guard, self.cfg)
        if path == self.zip:
            rb = read(self.rb)
            item, = [row for row in rb["files"] if row["key"] == "gerber"]
            item.update(sha256=digest(path), size=path.stat().st_size, prefix=path.read_bytes()[:8].hex())
            write(self.rb, rb)
            proof["files"]["readback.json"] = digest(self.rb)
        write(self.proof, proof)
        write(self.spec, dict(read(self.spec), proof_sha256=digest(self.proof)))

    def change(self, kind, transform):
        changed = {}

        def first(h, d, line):
            if h["type"] == kind and not changed:
                transform(h, d)
                changed.update(line=line, id=h.get("id"))
                return True
        self.pcb.write_bytes(edits(self.raw, first))
        self.assertTrue(changed)
        self.refresh(self.pcb)
        return changed

    def alter_zip(self, func):
        with ZipFile(self.zip) as archive:
            items = {name: archive.read(name) for name in archive.namelist()}
        func(items)
        out = BytesIO()
        with ZipFile(out, "w") as archive:
            for name, data in items.items():
                archive.writestr(name, data)
        self.zip.write_bytes(out.getvalue())
        self.refresh(self.zip)

    def commands(self, *, guard=True):
        args = [("check", EXAMPLES / "plans/M.json", "--project", self.project)]
        if guard:
            args.append(("guard", self.guard))
        if GEO:
            args.extend((("inspect", self.spec, "--full"), ("compare", EXAMPLES / "A/inspect.json", self.spec)))
        return args

    def reject(self, why, status=1, *, guard=True, where=None):
        before = digest(self.pcb)
        for args in self.commands(guard=guard):
            with self.subTest(reason=why, command=args[0]):
                code, result = cli(*args)
                self.assertEqual(code, status, str(result)[:500])
                output = result.get("板图对账", result)
                self.assertFalse(output["release"])
                item = output["issues"][0]
                self.assertEqual(item["code"], why, item)
                if where:
                    self.assertEqual((item["id"], item["line"]), (where["id"], where["line"]))
                    self.assertEqual(item["file_sha256"], before)
                    self.assertEqual(item["raw"], self.pcb.read_text(encoding="utf-8").splitlines()[item["line"]-1])
                if status == 2:
                    self.assertIn(why, output["原因"])
                elif args[0] == "compare":
                    self.assertIsNone(result["changes"])
                    self.assertFalse(result["comparable"])
        self.assertEqual(before, digest(self.pcb))

    def test_head_only_and_both_on_all_paths(self):
        baseline = {}
        for source in ("body", "header", "both"):
            if source != "body":
                self.pcb.write_bytes(edits(self.raw, relocate(source)))
                self.refresh(self.pcb)
            for args in self.commands():
                with self.subTest(source=source, command=args[0]):
                    code, result = cli(*args)
                    self.assertEqual(code, 0, str(result)[:500])
                    if args[0] == "check":
                        r = result["板图对账"]
                        evidence = r["layers"]
                        measure = r["派装"], r["坐标"]
                    elif args[0] == "guard":
                        evidence = result["details"]["layers"]["candidate"]
                        measure = result["details"]["moved"], result["summary"]
                    elif args[0] == "inspect":
                        evidence = result["stages"]["intake"]["layers"]
                        measure = [item["summary"] for item in result["stages"].values()]
                    else:
                        evidence = result["after"]["stages"]["intake"]["layers"]
                        measure = result["changes"]
                    self.assertEqual(evidence["counts"], {source: 116, "deleted": 17})
                    self.assertEqual(evidence["sha256"], digest(self.pcb))
                    self.assertEqual(baseline.setdefault(args[0], measure), measure)

    def test_conflicting_missing_and_deactivated(self):
        where = self.change("LINE", lambda h, d: h.update(layerId=2))
        self.reject("LAYER_CONFLICT", where=where)
        info = cli("guard", self.guard)[1]["issues"][0]
        self.assertEqual((info["header"], info["body"]), (2, 1))
        where = self.change("LINE", lambda h, d: d.pop("layerId"))
        self.reject("LAYER_MISSING", where=where)
        for v in (0, 15):
            where = self.change("LINE", lambda h, d: d.update(layerId=v))
            self.reject("LAYER_INACTIVE", where=where)

    def test_bool_null_float_string_and_invalid_declaration(self):
        for v in (True, None, 1.0, "1"):
            where = self.change("LINE", lambda h, d: h.update(layerId=v))
            self.reject("LAYER_TYPE", 2, where=where)
        where = self.change("LAYER", lambda h, d: d.update(layerId=True))
        self.reject("LAYER_TYPE", 2, where=where)
        where = self.change("LAYER", lambda h, d: (d.update(layerId=1), h.update(layerId=2)))
        self.reject("LAYER_CONFLICT", where=where)

    def test_reject_wrong_legal_copper_against_readback(self):
        where = self.change("LINE", lambda h, d: d.update(layerId=2))
        self.reject("LAYER_MISMATCH", guard=False, where=where)
        self.assertEqual(cli("guard", self.guard)[0], 1)

    def test_footprint_table_role_and_hole(self):
        where = self.change("PAD", lambda h, d: h.update(layerId=12))
        self.reject("LAYER_CONFLICT", where=where)
        where = self.change("PAD", lambda h, d: d.update(hole={"holeType": "unknown"}))
        self.reject("LAYER_SPAN", where=where)
        where = self.change("POLY", lambda h, d: d.update(layerId=1))
        self.reject("LAYER_ROLE", where=where)
        where = self.change("LAYER", lambda h, d: d.update(layerType="BOTTOM"))
        self.reject("LAYER_TABLE", where=where)
        self.change("LAYER", lambda h, d: d.update(use=False))
        self.reject("LAYER_INACTIVE")

    def test_duplicate_id_cross_kind_and_duplicate_key(self):
        line = next(row for row in self.raw.splitlines() if row.startswith(b'{"type":"LINE"') and not row.endswith(b"|||"))
        self.pcb.write_bytes(self.raw + b"|\n" + line)
        self.refresh(self.pcb)
        self.reject("DUPLICATE_ID")
        self.pcb.write_bytes(self.raw + b"|\n" + line.replace(b'"LINE"', b'"FILL"', 1))
        self.refresh(self.pcb)
        self.reject("DUPLICATE_ID")
        self.pcb.write_bytes(self.raw.replace(line, line.replace(b'"layerId":1', b'"layerId":1,"layerId":1'), 1))
        self.refresh(self.pcb)
        self.reject("DUPLICATE_KEY", 2)

    def test_unknown_version_object_and_changed_lock(self):
        self.change("DOCHEAD", lambda h, d: d.update(editVersion="4.1.129"))
        self.reject("NATIVE_VERSION")
        self.change("LINE", lambda h, d: h.update(type="UNSUPPORTED_ARC"))
        self.reject("LAYER_OBJECT")
        self.change("COMPONENT", lambda h, d: (h.update(layerId=d.pop("layerId")), d.update(locked=False)))
        code, report = cli("guard", self.guard)
        self.assertEqual((code, report["issues"][0]["code"]), (1, "LOCKED_CHANGED"))

    def test_zero_holes_needs_inventory(self):
        report = cli(*self.commands()[0])[1]["板图对账"]["layers"]
        self.assertTrue(report["cam"]["zero_holes"])
        self.assertEqual((report["holes"]["total"], report["cam"]["drills"]), (0, {}))
        rb = read(self.rb)
        del rb["viaCount"]
        write(self.rb, rb)
        self.refresh(self.rb)
        self.reject("HOLE_INVENTORY", guard=False)

    def test_rehashed_save_and_reopen_cannot_invent_bores(self):
        saved = self.native / "evidence/save.json"
        original = {path: path.read_bytes() for path in (self.rb, saved)}
        for name, inject in (
                ("pad", lambda d: d["detail"][0].update(hole=["ROUND", 12, 12])),
                ("drill", lambda d: d["detail"][0].update(drillDiameter=10)),
                ("locator", lambda d: d["after"][0].update(locators=[dict(id="unexpected", plated=False)])),
                ("extra slot", lambda d: d.update(slots=[dict(holeType="SLOT", width=12, height=35)])),
                ("count type", lambda d: d.update(viaCount=False))):
            with self.subTest(case=name):
                for path, payload in original.items():
                    state = json.loads(payload)
                    inject(state)
                    write(path, state)
                    self.refresh(path)
                self.reject("HOLE_INVENTORY", guard=False)

    def test_disabled_process_layers_and_unused_blank_plot(self):
        def disable(number):
            rows = self.raw.decode().splitlines()
            for i in range(len(rows)-1, -1, -1):
                left, right = rows[i].split("||", 1)
                h = json.loads(left)
                if h["type"] == "LAYER" and json.loads(h["id"])[1] == number:
                    rows[i] = left + "||" + json.dumps(dict(json.loads(right[:-1]), use=False)) + "|"
                    self.pcb.write_bytes("\n".join(rows).encode())
                    self.refresh(self.pcb)
                    return
            self.fail("missing native layer")
        for number in (3, 5, 7, 11):
            with self.subTest(layer=number):
                disable(number)
                self.reject("LAYER_INACTIVE", guard=False)
        # The planar board exports a bottom mask file with no drawing operations.
        disable(6)
        for args in self.commands(guard=False):
            self.assertEqual(cli(*args)[0], 0)
        def draw(files):
            key = "Gerber_BottomSolderMaskLayer.GBS"
            files[key] = files[key].replace(b"M02*", b"G01X101000Y120000D03*\nM02*")
        self.alter_zip(draw)
        self.reject("LAYER_INACTIVE", guard=False)

    def test_local_footprint_cannot_disable_needed_mask_or_paste(self):
        for layer in (5, 7):
            with self.subTest(layer=layer):
                lines = self.raw.decode().splitlines()
                for i, line in enumerate(lines):
                    left, right = line.split("||", 1)
                    h = json.loads(left)
                    if h["type"] == "LAYER" and json.loads(h["id"])[1] == layer:
                        lines[i] = left + "||" + json.dumps(dict(json.loads(right[:-1]), use=False)) + "|"
                        break
                self.pcb.write_bytes("\n".join(lines).encode())
                self.refresh(self.pcb)
                self.reject("LAYER_INACTIVE", guard=False)

    def test_missing_expected_paste(self):
        self.alter_zip(lambda files: files.pop("Gerber_TopPasteMaskLayer.GTP"))
        self.reject("PASTE_MISSING", guard=False)

    def test_copper_swap_after_rehash(self):
        def swap(files):
            a, b = "Gerber_TopLayer.GTL", "Gerber_BottomLayer.GBL"
            files[a], files[b] = files[b], files[a]
        self.alter_zip(swap)
        self.reject("CAM_LAYER", guard=False)

    def test_mixed_paste_batch_after_rehash(self):
        key = "Gerber_TopPasteMaskLayer.GTP"
        with ZipFile(EXAMPLES / "B/native/gerber.zip") as foreign:
            self.alter_zip(lambda files: files.update({key: foreign.read(key)}))
        self.reject("CAM_MIX", guard=False)

    def test_foreign_drill_table_on_planar_board(self):
        key = "Drill_PTH_Through.DRL"
        with ZipFile(EXAMPLES / "M4/native/gerber.zip") as foreign:
            self.alter_zip(lambda files: files.update({key: foreign.read(key)}))
        self.reject("DRILL_MISMATCH", guard=False)

    def test_same_geometry_wrong_drill_batch(self):
        self.case("M4")
        key = "Drill_PTH_Through.DRL"
        self.alter_zip(lambda files: files.update({key: files[key].replace(b"12:17:29", b"12:17:30")}))
        bom = {c["ref"]: c["mpn"] for c in read(self.native / "plan.json")["parts"] if c["fit"]}
        self.assertEqual(reconcile(bom, self.project)["issues"][0]["code"], "CAM_MIX")
        if GEO:
            self.assertEqual(load(self.spec)[1]["findings"][0]["code"], "CAM_MIX")

    def test_current_stamp_wrong_drill_coordinates(self):
        self.case("M4")
        key = "Drill_PTH_Through.DRL"
        self.alter_zip(lambda files: files.update({key: files[key].replace(b"X4.5Y21.2", b"X4.6Y21.2")}))
        bom = {c["ref"]: c["mpn"] for c in read(self.native / "plan.json")["parts"] if c["fit"]}
        self.assertEqual(reconcile(bom, self.project)["issues"][0]["code"], "DRILL_MISMATCH")
        if GEO:
            code, report = cli("inspect", self.spec)
            self.assertEqual(code, 1)
            self.assertIn("drill", str(report["stages"]["metal"]["findings"]))
            self.assertIn("metal", {item["stage_name"] for item in report["issues"]})

    def test_unknown_or_inconsistent_physical_stack(self):
        self.case("M4")
        self.change("LAYER_PHYS", lambda h, d: d.update(zIndex=100000))
        bom = {c["ref"]: c["mpn"] for c in read(self.native / "plan.json")["parts"] if c["fit"]}
        self.assertEqual(reconcile(bom, self.project)["issues"][0]["code"], "LAYER_TABLE")
        if GEO:
            self.assertEqual(load(self.spec)[1]["findings"][0]["code"], "LAYER_TABLE")

    def test_unknown_via_and_false_single_layer(self):
        self.case("M4")
        bom = {c["ref"]: c["mpn"] for c in read(self.native / "plan.json")["parts"] if c["fit"]}
        for edit in (lambda h, d: d.update(viaType="BLIND"), lambda h, d: h.update(layerId=1),
                     lambda h, d: d.update(layer=1), lambda h, d: d.update(startLayer=1, endLayer=15)):
            self.change("VIA", edit)
            self.assertEqual(reconcile(bom, self.project)["issues"][0]["code"], "LAYER_SPAN")
            if GEO:
                self.assertEqual(load(self.spec)[1]["findings"][0]["code"], "LAYER_SPAN")

    def test_only_adjacent_tracks_can_have_single_layers_on_via_readback(self):
        self.case("M4")
        before = {path: path.read_bytes() for path in (self.rb, self.native / "evidence/save.json")}
        bom = {c["ref"]: c["mpn"] for c in read(self.native / "plan.json")["parts"] if c["fit"]}
        self.assertEqual(read(self.rb)["vias"][0]["adjacent"][0]["layer"], 1)
        self.assertEqual(reconcile(bom, self.project)["判定"], "通过")
        for extra in ({"layer": 1}, {"layerId": 1}, {"startLayer": 1, "endLayer": 15},
                      {"startLayerId": 1, "endLayerId": 15}, {"span": [1, 15]}):
            with self.subTest(extra=extra):
                for path, payload in before.items():
                    state = json.loads(payload)
                    state["vias"][0].update(extra)
                    write(path, state)
                    self.refresh(path)
                self.assertEqual(reconcile(bom, self.project)["issues"][0]["code"], "LAYER_SPAN")
                if GEO:
                    code, result = cli("inspect", self.spec, "--full")
                    self.assertEqual((code, result["issues"][0]["code"]), (1, "LAYER_SPAN"))
                    self.assertEqual(result["issues"][0]["fields"], sorted(extra))


if __name__ == "__main__":
    unittest.main()
