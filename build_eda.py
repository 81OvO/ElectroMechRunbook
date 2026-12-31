"""Serial CLI adapter. Operates on a fresh local copy only."""
from contextlib import contextmanager
from pathlib import Path
import hashlib
import math
import json
import os
import subprocess
import time

VERSION = "4.1.128.eafc08c8"


def write(path, obj):
    with path.open("x", encoding="utf8") as f:
        json.dump(obj, f, ensure_ascii=False, allow_nan=False, indent=2)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def blank(root):
    root.mkdir()
    path = root / "project.eprj3"
    profile = {k: {} for k in ("boards", "schematics", "sheets", "pcbs", "panels",
                                "blockSymbols", "owner", "simSchematics", "simulations")}
    write(path, dict(name="project", content="", archive=False, cbb_project=0,
                     thumb="", ticket=1, g_ticket=1, boards=[], block_symbol_attrs_groups={},
                     default_sheet="", branch_uuid="", pcb_count=0, format="folder",
                     config=dict(defaultSheet="", settings={}), profile=profile))
    return path


class Bridge:
    def __init__(self, directory):
        self.directory = directory.resolve()
        self.directory.mkdir()
        self.exe = Path(os.environ["ProgramFiles"]) / "lceda-pro" / "lceda-pro.exe"
        self.digest = hashlib.sha256(self.exe.read_bytes()).hexdigest()
        self.index = 0
        version = self.call("--help").strip().splitlines()[0].strip()
        require(version == "JLCEDA Pro " + VERSION, "不支持的专业版版本")
        require(self.call("mode", "query")["mode"] == "HALF_OFFLINE", "需要半离线本地工程模式")

    def call(self, *args):
        self.index += 1
        dest = self.directory / ("%03d-%s" % (self.index, args[0]))
        dest.mkdir()
        cmd = [str(self.exe), *args]
        write(dest/"call.json", dict(start=time.time(), command=cmd, exe_sha256=self.digest))
        try:
            p = subprocess.run(cmd, cwd=dest, stdin=subprocess.DEVNULL, capture_output=True,
                               timeout=160, creationflags=subprocess.CREATE_NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired) as e:
            write(dest/"failure.json", dict(error=str(e), end=time.time()))
            raise ValueError("CLI 未完成，核查会话与证据 " + dest.name) from e
        write(dest/"result.json", dict(exit=p.returncode, end=time.time(),
              stdout_sha256=hashlib.sha256(p.stdout).hexdigest()))
        (dest/"stderr").write_bytes(p.stderr)
        inventory = args == ("session", "list")
        if not inventory:
            (dest/"stdout").write_bytes(p.stdout)
        require(p.returncode == 0 and not p.stderr, "CLI 调用异常 " + dest.name)
        if args == ("--help",):
            return p.stdout.decode()
        data = json.loads(p.stdout)
        require(data["ok"] is True and not data.get("error") and not data.get("logs"),
                "CLI 错误或额外消息 " + dest.name)
        if inventory:
            write(dest/"sessions.json", [dict(id=s["sessionId"], status=s["status"],
                  origin=s["origin"], headless=s.get("headless")) for s in data["value"]])
        return data["value"]

    @contextmanager
    def session(self, path):
        target = path.resolve().as_posix()
        old = self.call("session", "list")
        require(not any(s.get("path") == target for s in old), "已有同路径会话")
        opened = self.call("open", "--headless", "--path", target)
        sid = str(opened["sessionId"])
        require(opened["path"] == target and opened["headless"] is True
                and not any(str(s["sessionId"]) == sid for s in old), "非新建独占会话")
        try:
            time.sleep(3)
            status = self.call("doctor")
            require(status.get("versionMatch") is True and status["bridgeVersion"] == VERSION,
                    "桥接版本不符")
            self.owned(sid, target)
            yield sid
        finally:
            self.owned(sid, target)
            result = self.call("session", "close", "--session", sid, "--destroy")
            end = self.call("session", "list")
            require(result["status"] == "closed" and not any(
                str(s["sessionId"]) == sid and s["status"] != "closed" for s in end),
                "未确认会话已关闭")

    def owned(self, sid, target):
        require(any(str(s["sessionId"]) == sid and s.get("path") == target and
                    s.get("origin") == "cli" and s.get("headless") is True
                    for s in self.call("session", "list")), "会话归属不符")

    def invoke(self, path, js, args):
        with self.session(path) as sid:
            return self.call("invoke", "--session", sid, "--timeout", "120000",
                             "--code-file", js.resolve().as_posix(), "--args", json.dumps(args))


def suppress(root, refs, cli, snapshot):
    """Change only the copy's embedded footprint(s), never a library or CAM file."""
    if not refs:
        return
    from emrgeo.discovery import discover
    parent = discover(root)
    targets = {parent.refs[r]["native"][2]["Footprint"] for r in refs}
    require(all(r in refs or parent.refs[r]["native"][2]["Footprint"] not in targets
                for r in parent.poses), "封装仍为其他器件共用，拒绝整封装撤膏")
    expansion = {}
    for p in snapshot["pcb"]:
        if p["ref"] in refs:
            fp = parent.refs[p["ref"]]["native"][2]["Footprint"]
            for pin, _, _, _, actual in p["pins"]:
                pair = (actual["topSolderMask"], actual["bottomSolderMask"])
                require(all(type(v) in (int, float) for v in pair) and
                        expansion.setdefault((fp, pin), pair) == pair, "焊盘阻焊回读不一致")
    for path in [*root.rglob("*.epcb2"), *root.rglob("*.esch2")]:
        raw = path.read_bytes().decode("utf8")
        rows = []
        active = False
        count = 0
        for record in raw.splitlines(keepends=True):
            line = record.rstrip("\r\n")
            ending = record[len(line):]
            h, sep, text = line.partition("||")
            header = json.loads(h)
            body = json.loads(text.removesuffix("|") or "null")
            if header["type"] == "DOCHEAD":
                doc = body
                active = body["docType"] == "FOOTPRINT" and body["uuid"] in targets
            if active and body and header["type"] == "PAD":
                require(body["layerId"] == 1 and not body.get("hole"), "仅支持标准顶面贴片撤膏")
                top, bottom = expansion[doc["uuid"], body["num"]]
                if body["topSolderExpansion"] is None:
                    body["topSolderExpansion"] = top
                if body["bottomSolderExpansion"] is None:
                    body["bottomSolderExpansion"] = bottom
                body["topPasteExpansion"] = -max(body["defaultPad"]["width"], body["defaultPad"]["height"])
                body["bottomPasteExpansion"] = body["topPasteExpansion"]
                line = h + sep + json.dumps(body, ensure_ascii=False, separators=(",", ":")) + ("|" if text.endswith("|") else "")
                count += 1
            if active and body and body.get("layerId") == 7 and header["type"] not in ("LAYER", "LAYER_PHYS"):
                raise ValueError("独立膏图形需要人工处理")
            rows.append(line + ending)
        if count:
            def problems():
                data = cli.call("format", "validate", "--file", path.resolve().as_posix())
                return [(p["severity"], p["code"], p.get("field"), p.get("id"), p.get("docUuid"))
                        for p in data["problems"]]
            before = problems()
            path.write_bytes("".join(rows).encode())
            require(before == problems(), "撤膏导致格式校验报告变化")



FILES = {"JLCEDA.net", "Protel2.net", "default.csv", "bom.csv", "pnp.csv", "mil.csv", "gerber.zip"}


def run_stage(out, name, project, action, plan, bridge=None):
    b = bridge or Bridge(out/(name+"-log"))
    path, = project.glob("*.eprj3")
    js = out/(name+".js")
    body = Path(__file__).with_name("build_native.js").read_bytes()
    js.write_bytes(body)
    result = b.invoke(path, js, dict(project=path.resolve().as_posix(), action=action, plan=plan))
    files = result.pop("files")
    require(set(files) == FILES, "同版七导出缺失")
    result["sha256"] = {}
    for key, content in files.items():
        require(content, "空导出 " + key)
        with (project.parent/key).open("xb") as f:
            f.write(bytes(content))
        result["sha256"][key] = hashlib.sha256(bytes(content)).hexdigest()
    write(out/(name+".json"), result)
    return result


def strict(r):
    return (r["schStrict"] is True and r["pcbStrict"] is True
            and r["schDrc"] == r["drc"] == []
            and r["ratlines"] == {"total": 0, "hasMore": False, "items": []})


def check_routes(plan, draft, snapshot):
    """Cover every planned segment, including any split at a T junction."""
    tol = .000003  # mm, above rounding of a 0.0001 mil coordinate
    def index(stage):
        lines = {line["id"]: line for line in stage["lines"]}
        require(len(lines) == len(stage["lines"]), "重复线号")
        return lines

    def vector(line):
        return (*line["start"], *line["end"], line["width"])

    original, live = index(draft), index(snapshot)
    require(live.keys() == original.keys(), "原生线段增减或标识变化")
    for key, line in original.items():
        actual = live[key]
        require(all(line[k] == actual[k] for k in ("net", "layer", "locked"))
                and all(abs(a-b)*.0254 <= tol for a,b in zip(vector(line), vector(actual), strict=True)),
                "原生线段属性或几何变化 " + key)

    for track in plan["tracks"]:
        x, y = track["start"]
        u, v = track["end"]
        length = math.hypot(u-x, v-y)
        require(length > tol, "计划线过短")
        dx, dy = (u-x)/length, (v-y)/length
        intervals = []
        for line in live.values():
            if (line["net"] != track["net"] or line["layer"] != track["layer"]
                    or abs(line["width"]*.0254-track["width"]) > tol):
                continue
            points = [(a*.0254-x,b*.0254-y) for a,b in (line["start"],line["end"])]
            if all(abs(a*dy-b*dx) <= tol for a,b in points):
                intervals.append(sorted(a*dx+b*dy for a,b in points))
        end = 0.
        for lo, hi in sorted(intervals):
            if lo > end + tol:
                break
            end = max(end,hi)
        require(end + tol >= length, "布线未覆盖 " + track["id"])


def check_terminals(parts, netlist, pcb):
    """Verify the symbol names, all terminal nets and the physical pads independently."""
    exported = list(netlist["components"].values())
    for part in parts:
        if "terminals" not in part:
            continue
        ref = part["ref"]
        component, = (r for r in exported if r["props"]["Designator"] == ref)
        pins = list(component["pinInfoMap"].values())
        actual = {str(p["number"]): {"name": str(p["name"]), "net": p["net"]} for p in pins}
        require(len(actual) == len(pins) and actual == part["terminals"], "网表端子不符 " + ref)
        placed, = (r for r in pcb if r["ref"] == ref)
        pads = placed["pins"]
        require(len(pads) == len(actual) and {str(p[0]): p[1] for p in pads} == part["nets"],
                "实板端子不符 " + ref)


def check_library(project, plan, save, reopen):
    from emrgeo.discovery import discover
    b = discover(project)
    links = {}
    for p in project.rglob("*.epcb2"):
        for line in p.read_text(encoding="utf-8-sig").splitlines():
            h, body = line.split("||", 1)
            kind = json.loads(h)["type"]
            if kind == "DOCHEAD":
                doc = json.loads(body[:-1])
            if kind == "META":
                links[doc["docType"], doc["uuid"]] = json.loads(body[:-1]).get("source")
    sheet = {part["ref"]: part for part in reopen["sch"]}
    require(set(b.poses) == set(sheet) == {p["ref"] for p in plan["parts"]}, "图板位号不一致")
    for c in plan["parts"]:
        r = c["ref"]
        lib = save["library"][c["lcsc"]]
        attrs = b.refs[r]["native"][2]
        require("value" not in c or c["value"] == lib.get("value"), "标称值不符 " + r)
        require("footprint" not in c or c["footprint"] == sheet[r]["footprint"]["name"], "封装不符 " + r)
        require(abs(math.remainder(b.poses[r][2]-c["angle"], 360)) < .002, "角度不符 " + r)
        require(b.refs[r]["native"][3] == c["nets"], "脚网不符 " + r)
        for k in ("device", "symbol", "footprint"):
            uid = sheet[r][k]["uuid"]
            require(links[k.upper(), uid] == lib[k]+"|"+lib["library"], "真库来源不一致 "+k)
            if k != "symbol":
                require(attrs[k.title()] == uid, "图板库绑定不一致 "+r)
        require(b.poses[r][1] == ("T" if c["layer"] == 1 else "B")
                and all(abs(i-j) < .002 for i, j in zip(b.poses[r][0], c["at"])), "布局不符 "+r)
    require(len(b.stack) == plan["layers"], "层叠不符")
    require({p["layer"] for p in plan["pours"]} == {r[1] for r in reopen["regions"] if r[2]},
            "铺铜层不符")


def produce(out, source, plan, result):
    import shutil
    from emr import _args, _dispatch
    from native_format import finish, validate
    from emrgeo.discovery import discover
    edit = out/"saved"/"project"
    edit.parent.mkdir()
    stages = {}
    if source:
        parent = out/"parent"
        shutil.copytree(source, parent/"project")
        stages["parent"] = run_stage(out, "parent", parent/"project", "capture", {})
        require(strict(stages["parent"]), "原版严检未过，停止改版")
        shutil.copytree(parent/"project", edit)
        bridge = Bridge(out/"save-log")
        formatter = Bridge(out/"format-log")
        result["format"] = {"parent": validate(parent/"project", formatter)}
        suppress(edit, plan["dnp"], bridge, stages["parent"])
        locks = plan["locks"]
    else:
        parent = edit.parent
        blank(edit)
        bridge = None
    if source:
        save = stages["save"] = run_stage(out, "save", edit, result["action"], plan, bridge)
    else:
        raw = out/"raw"/"project"
        raw.parent.mkdir()
        edit.rename(raw)
        draft = stages["raw"] = run_stage(out, "raw", raw, result["action"], plan)
        require(strict(draft), "原始建板严检未过")
        formatter = Bridge(out/"format-log")
        for path in (*raw.rglob("*.epcb2"), *raw.rglob("*.esch2")):
            formatter.call("format", "validate", "--file", path.resolve().as_posix())
        shutil.copytree(raw, edit)
        finish(edit)
        result["format"] = {"before_sync": validate(edit, formatter)}
        save = stages["save"] = run_stage(out, "save", edit, "sync", {})
        locks = dict(refs=[c["ref"] for c in plan["parts"]],
                     tracks=[draft["routes"][k] for k in plan["locks"]["tracks"]])
        original = discover(edit)
        require(not original.issues, "保存副本解析不完整")
        locks["tracks"] = sorted(set(locks["tracks"]) | {k for k,t in original.tracks.items() if t["source"].get("locked")})
    result["format"]["saved"] = validate(edit, formatter)
    write(out/"locks.json", locks)
    native = out/"native"
    shutil.copytree(edit, native/"project")
    reopen = stages["reopen"] = run_stage(out, "reopen", native/"project", "capture", {})
    result["format"]["native"] = validate(native/"project", formatter)
    target = discover(native/"project")
    verdicts = {}
    for cmd in (["inspect", native], ["circuit", native/"JLCEDA.net", "--bom", native/"bom.csv"],
                ["guard", parent, native, "--locks", out/"locks.json"], ["compare", parent, native]):
        report, code = _dispatch(_args(list(map(str, cmd))))
        write(out/(cmd[0]+".json"), report)
        verdicts[cmd[0]] = report["status"]
    if not source:
        for snapshot in (draft, save, reopen):
            check_routes(plan, draft, snapshot)
        for directory, snapshot in ((parent, save), (native, reopen)):
            check_terminals(plan["parts"], json.loads((directory/"JLCEDA.net").read_bytes()), snapshot["pcb"])
        check_library(native/"project", plan, draft, reopen)
        require(all(any(p["id"] == k and p["locked"] for p in reopen["lines"]) for k in locks["tracks"])
                and all(any(p["ref"] == k and p["locked"] for p in reopen["pcb"]) for k in plan["locks"]["refs"]),
                "锁定未落盘")
    else:
        write(out/"apertures.json", review_windows(parent, native, plan))
        for r, pos in plan["move"].items():
            require(all(abs(i-j) < .002 for i, j in zip(target.poses[r][0], pos)), "移位未落盘")
        for k, points in plan["reroute"].items():
            actual = target.tracks[k]["points"]
            require(all(abs(i-j) < .002 for a, b in zip(actual, points) for i,j in zip(a,b)), "改线未落盘")
        for r in plan["dnp"]:
            for doc in ("pcb", "sch"):
                found = [p["bom"] for p in reopen[doc] if p["ref"] == r]
                require(found == [False], "撤装未落盘 "+r)
    result.update(strict={k: strict(v) for k, v in stages.items()}, reviews=verdicts)
    ok = all(result["strict"].values()) and all(v in ("pass", "warn") for v in verdicts.values())
    result["status"] = "pass" if ok else "fail"
    write(out/"result.json", result)
    return result, int(not ok)



def review_windows(parent, child, plan):
    """Compare actual apertures. Ignore only export-grid rounding of moved polygons."""
    import shapely as sh
    from shapely.affinity import translate
    from emrgeo.discovery import discover
    a, b = discover(parent), discover(child)
    report = {}
    for tag in ("maskT", "maskB", "pasteT", "pasteB"):
        pieces = []
        for shape in sh.get_parts(a.plots[tag].image):
            owners = {r for (r, _), (xy, face, _) in a.pads.items()
                      if face in (tag[-1], "*") and shape.covers(sh.Point(xy))}
            if owners & set(plan["dnp"]) and tag == "pasteT":
                require(owners <= set(plan["dnp"]), "撤装膏窗与实装件重叠")
                continue
            if owners & plan["move"].keys():
                require(len(owners) == 1, "移动件与其他器件共用窗口")
                r, = owners
                delta = [round(y-x, 4) for x,y in zip(a.poses[r][0], b.poses[r][0])]
                shape = translate(shape, *delta)
            pieces.append(shape)
        expected = sh.union_all(pieces)
        actual = b.plots[tag].image
        xor = actual.symmetric_difference(expected).area
        distance = 0 if expected.is_empty and actual.is_empty else actual.hausdorff_distance(expected)
        report[tag] = dict(xor_mm2=xor, hausdorff_mm=distance,
                           before_mm2=a.plots[tag].image.area, after_mm2=actual.area)
        require(xor <= .00002 and distance <= .00002, "撤装或移位窗口不符 "+tag)
    return report

