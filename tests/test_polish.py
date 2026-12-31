"""Offline reader, native metadata and board controls. No EDA session."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
import json

import blueprint
import circuit
import circuit_io as cio
import emr
from native_format import fill, finish

EX = Path(__file__).resolve().parents[1] / "examples"
AD = EX / "AD/native"
WP = EX / "WP/native"


def cmd(*args):
    out = StringIO()
    with redirect_stdout(out):
        rc = emr.main(list(map(str, args)))
    return rc, json.loads(out.getvalue())


def lines(*records):
    return "".join(json.dumps(dict(type=k,id=i,ticket=n)) + "||" +
                   (json.dumps(v) if v is not None else "") + "|\n"
                   for n,(k,i,v) in enumerate(records,1))


def head(kind, uid):
    return "DOCHEAD", "", dict(docType=kind,uuid=uid)


class Reader(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.protel = ("PROTEL NETLIST 2.0\n[\nDESIGNATOR\nU9\nFOOTPRINT\nS3\n"
                       "Group ID\n\nValue\nLDO\nEMR_Fitted\nyes\n\n*\n]\n"
                       "(\n3V3\nU9-2 REF-Vout Passive\n)\n(\nGND\nU9-1 REF-GND Passive\n)\n")

    def test_folder(self):
        self.assertEqual(cmd("circuit", AD/"project")[1]["status"], "pass")

    def test_index(self):
        self.assertEqual(circuit.run(AD/"project/project.eprj3"), circuit.run(AD/"project"))

    def test_folder_bom(self):
        self.assertEqual(circuit.run(AD/"project", AD/"bom.csv")["status"], "pass")

    def test_no_implicit_bom(self):
        data = circuit.run(AD/"project")
        self.assertEqual(set(data["sha256"]), {"netlist","sheet"})
        self.assertEqual(data["bom_source"], "sheet-only")
        self.assertFalse(data["release"])

    def test_explicit_bom_hash(self):
        self.assertIn("bom", circuit.run(AD/"project", AD/"bom.csv")["sha256"])

    def test_no_index(self):
        with self.assertRaisesRegex(ValueError, "索引"):
            circuit.run(self.root)

    def test_two_indices(self):
        for f in ("a.eprj3","b.EPRJ3"):
            (self.root/f).touch()
        with self.assertRaisesRegex(ValueError, "索引"):
            circuit.run(self.root)

    def test_netlist_requires_bom(self):
        self.assertEqual(cmd("circuit", AD/"JLCEDA.net")[0], 2)

    def test_protel_requires_bom(self):
        self.assertEqual(cmd("circuit", AD/"Protel2.net")[0], 2)

    def test_worklight_advisories(self):
        r = circuit.run(WP/"project")
        self.assertEqual(r["status"], "warn")
        self.assertEqual({i["net"] for i in r["issues"]}, {"KEY_N", "NRST"})

    def test_worklight_connected_pins(self):
        def pins(name):
            return {(part.ref,p.number,p.net) for part in cio.load(WP/name, WP/"bom.csv")[1]
                    for p in part.pins if p.net and not p.nc}
        self.assertEqual(pins("JLCEDA.net"), pins("project"))
        self.assertEqual(pins("Protel2.net"), pins("project"))

    def test_empty_value_alignment(self):
        u, = cio._protel(self.protel)
        self.assertEqual((u.value,u.footprint,u.fitted), ("LDO","S3",True))

    def test_named_pins(self):
        u, = cio._protel(self.protel)
        self.assertEqual([(p.number,p.name,p.net) for p in u.pins],
                         [("2","Vout","3V3"),("1","GND","GND")])

    def test_output_alone(self):
        r = circuit.Review(cio._protel(self.protel), None, 5)
        r.interfaces()
        self.assertIn("PIN_ROLES_UNKNOWN", [i["code"] for i in r.issues])

    def test_input_and_output(self):
        r = circuit.Review(cio._protel(self.protel+"(\n5V\nU9-3 REF-Vin Passive\n)\n"), None, 5)
        r.interfaces()
        self.assertNotIn("PIN_ROLES_UNKNOWN", [i["code"] for i in r.issues])

    def test_blank_key(self):
        with self.assertRaises(ValueError):
            cio._protel(self.protel.replace("Group ID",""))

    def test_missing_value(self):
        with self.assertRaises(ValueError):
            cio._protel(self.protel.replace("\n\nValue","\nValue"))

    def test_duplicate_attribute(self):
        with self.assertRaises(ValueError):
            cio._protel(self.protel.replace("Group ID","Value"))

    def test_bad_ref(self):
        with self.assertRaises(ValueError):
            cio._protel(self.protel.replace("U9-1","U8-1"))

    def test_tombstone(self):
        data = cio._docs(lines(head("SYMBOL","s"),("ATTR","old",None),("META","META",{"title":"test"})))
        self.assertNotIn("old",data["SYMBOL","s"]["ATTR"])

    def test_conflicting_tombstone(self):
        with self.assertRaises(ValueError):
            cio._docs(lines(head("SYMBOL","s"),("ATTR","a",{"value":1}),("ATTR","a",None)))

    def report(self, data, *args):
        src, dst = self.root/"c.json", self.root/"v.html"
        src.write_text(json.dumps(data),encoding="utf8")
        rc, _ = cmd("report","--circuit",src,"--output",dst,*args)
        return rc,dst.read_text(encoding="utf8") if dst.exists() else ""

    def test_scope_static(self):
        rc, html = self.report(circuit.run(AD/"project"))
        self.assertEqual(rc, 0)
        self.assertIn("未核独立 BOM", html)
        self.assertNotIn("<script", html)

    def test_scope_interactive(self):
        rc, html = self.report(circuit.run(AD/"project"),"--interactive")
        self.assertEqual(rc, 0)
        self.assertIn("未与独立 BOM 对账", html)

    def test_no_silent_missing_hash(self):
        data = circuit.run(AD/"project")
        del data["bom_source"]
        self.assertEqual(self.report(data)[0], 2)

    def test_wrong_format_without_bom(self):
        data = circuit.run(AD/"project")
        data["format"] = "Protel2"
        self.assertEqual(self.report(data)[0], 2)

    def test_mixed_sources(self):
        data = circuit.run(AD/"project",AD/"bom.csv")
        data["bom_source"] = "sheet-only"
        self.assertEqual(self.report(data)[0], 2)


class NativeFormat(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root/"index.eprj3"
        self.index = dict(default_sheet="dev0",config={"defaultSheet":"dev0"})
        self.sheet = self.root/"a.esch2"
        self.pcb = self.root/"a.epcb2"
        self.sheet.write_text(lines(
            head("SYMBOL","sym0"), ("META","META",dict(title="Drawing-Symbol_A4",docType=20)),
            ("OBJ","o",dict(content="blob:blob0")),head("DEVICE","dev0"),
            ("META","META",dict(title="Drawing-Symbol_A4",attributes={"Symbol":"sym0"})),
            head("BLOB","BLOB"), ("BLOB","blob0",dict(content="private-frame")),
            head("SCH_PAGE","page0"), ("META","META",dict(title="new")),
            ("COMPONENT","frame0",{"x":0}),
            ("ATTR","a",dict(parentId="frame0",key="Symbol",value="sym0")),
            ("ATTR","b",dict(parentId="frame0",key="Device",value="dev0")),
            ("COMPONENT","real",{"x":10})), encoding="utf8")
        self.pcb.write_text(lines(head("PCB","board0"),("PRIMITIVE","x",dict(color="123"))),encoding="utf8")

    def apply(self):
        self.path.write_text(json.dumps(self.index),encoding="utf8")
        finish(self.root)
        return self.sheet.read_text(encoding="utf8")

    def test_canvas(self):
        self.assertEqual(self.apply().count('"type":"CANVAS"'), 1)

    def test_remove_frame(self):
        value = self.apply()
        for key in ("frame0","dev0","sym0","blob0","private-frame","Drawing-Symbol_A4"):
            self.assertNotIn(key,value)

    def test_keep_part(self):
        self.assertIn('"real"',self.apply())

    def test_clear_default(self):
        self.apply()
        idx = json.loads(self.path.read_bytes())
        self.assertEqual((idx["default_sheet"], idx["config"]["defaultSheet"]), ("",""))

    def test_wrong_device(self):
        self.index["default_sheet"] = "other"
        with self.assertRaises(ValueError):
            self.apply()

    def test_unknown_template(self):
        self.sheet.write_bytes(self.sheet.read_bytes().replace(b"Drawing-Symbol_A4",b"custom"))
        with self.assertRaises(ValueError):
            self.apply()

    def test_dangling_frame_link(self):
        self.sheet.write_bytes(self.sheet.read_bytes()+lines(("OBJ","other",dict(content="blob:blob0"))).encode())
        with self.assertRaises(ValueError):
            self.apply()

    def test_style(self):
        d = {"bold":True}
        self.assertEqual(fill("FOOTPRINT","ATTR",d), {"italic"})
        self.assertEqual(d, {"bold":True,"italic":False})

    def test_pad(self):
        d = {"num":"1"}
        fill("FOOTPRINT","PAD",d)
        self.assertEqual(d, {"num":"1","padLen":0})

    def test_preserve_pad_length(self):
        d = {"padLen":12}
        self.assertFalse(fill("FOOTPRINT","PAD",d))
        self.assertEqual(d["padLen"], 12)

    def test_display(self):
        self.apply()
        self.assertIn('"display":true',self.pcb.read_text(encoding="utf8"))

    def test_preserve_hidden(self):
        d = {"display":False}
        fill("PCB","PRIMITIVE",d)
        self.assertFalse(d["display"])

    def test_preference(self):
        d = {}
        fill("PCB","PREFERENCE",d)
        self.assertEqual(d,{"preferenceConfig":{}})

    def test_other_document(self):
        self.assertFalse(fill("SYMBOL","ATTR",{}))

    def test_blank_option(self):
        plan = json.loads((EX/"active/beam.json").read_bytes())
        self.assertEqual(blueprint.compile_board(dict(plan,frame="blank"))["frame"],"blank")

    def test_unknown_option(self):
        plan = json.loads((EX/"active/beam.json").read_bytes())
        with self.assertRaises(ValueError):
            blueprint.compile_board(dict(plan,frame="custom"))

    def test_bare_last_record(self):
        self.assertTrue(self.apply().endswith('{"x": 10}'))
        self.assertTrue(self.pcb.read_bytes().endswith(b"}"))

    def test_tombstone_end(self):
        self.sheet.write_bytes(self.sheet.read_bytes()+b'{"type":"ATTR","id":"gone"}||')
        text = self.apply()
        self.assertTrue(text.endswith("||"))
        self.assertNotIn("gone", cio._docs(text)["SCH_PAGE","page0"]["ATTR"])


class Routes(TestCase):
    def setUp(self):
        self.plan = {"tracks":[dict(id="h",net="P",layer=1,start=[0,0],end=[25.4,0],width=.254)]}
        self.draft = {"lines":[dict(id=str(i),net="P",layer=1,locked=False,
                             start=[500*i,0],end=[500*(i+1),0],width=10) for i in range(2)]}

    def verify(self, snapshot=None):
        from build_eda import check_routes
        check_routes(self.plan, self.draft, snapshot or self.draft)

    def test_split(self):
        self.verify()

    def test_reverse(self):
        self.draft["lines"][0].update(start=[500,0],end=[0,0])
        self.verify()

    def test_gap(self):
        self.draft["lines"][1]["start"][0] += .01
        with self.assertRaises(ValueError):
            self.verify()

    def test_wrong_net(self):
        self.draft["lines"][0]["net"] = "GND"
        with self.assertRaises(ValueError):
            self.verify()

    def test_wrong_layer(self):
        self.draft["lines"][0]["layer"] = 2
        with self.assertRaises(ValueError):
            self.verify()

    def test_wrong_width(self):
        self.draft["lines"][0]["width"] = 5
        with self.assertRaises(ValueError):
            self.verify()

    def test_missing_trace(self):
        with self.assertRaises(ValueError):
            self.verify({"lines": self.draft["lines"][:1]})

    def test_unlock(self):
        changed = [dict(line,locked=True) for line in self.draft["lines"]]
        with self.assertRaises(ValueError):
            self.verify({"lines":changed})
