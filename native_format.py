"""Finish a newly generated local folder project once the writer has closed."""
import json


def records(path):
    docs = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        left, right = raw.split("||", 1)
        header = json.loads(left)
        body = json.loads(right.removesuffix("|") or "null")
        if header["type"] == "DOCHEAD":
            docs.append([])
        docs[-1].append((header, body, left + "||" + right.removesuffix("|")))
    return docs


def fill(doc, kind, body):
    defaults = {
        ("FOOTPRINT", "ATTR"): {"bold": False, "italic": False},
        ("FOOTPRINT", "PAD"): {"padLen": 0},
        ("PCB", "PRIMITIVE"): {"display": True},
        ("PCB", "PREFERENCE"): {"preferenceConfig": {}},
    }
    missing = defaults.get((doc, kind), {}).keys() - body.keys()
    for key in sorted(missing):
        body[key] = defaults[doc, kind][key]
    return missing


def frame(docs, index):
    # Resolve the actual default device, symbol and page instance. Refuse ambiguity.
    device = index["default_sheet"]
    if not device or device != index["config"]["defaultSheet"]:
        raise ValueError("新建工程默认图框不明确")
    def meta(doc):
        result, = (b for h,b,_ in doc if h["type"] == "META" and b)
        if result["title"] != "Drawing-Symbol_A4":
            raise ValueError("非默认图框")
        return result
    def single(kind, uid=None):
        d, = (d for d in docs if d[0][1]["docType"] == kind
              and (not uid or d[0][1]["uuid"] == uid))
        return d
    symbol = meta(single("DEVICE", device))["attributes"]["Symbol"]
    drawing = single("SYMBOL", symbol)
    if not symbol or meta(drawing)["docType"] != 20:
        raise ValueError("非图框符号")
    blobs = {b["content"][5:] for h,b,_ in drawing if h["type"] == "OBJ" and b
             and b.get("content", "").startswith("blob:")}
    page = single("SCH_PAGE")
    def owner(key, value):
        pid, = (b["parentId"] for h,b,_ in page if h["type"] == "ATTR" and b
                and b["key"] == key and b["value"] == value)
        return pid
    pid = owner("Device", device)
    if not pid or pid != owner("Symbol", symbol) or not any(
            h["type"] == "COMPONENT" and h["id"] == pid and b for h,b,_ in page):
        raise ValueError("图框引用不完整")
    index["default_sheet"] = index["config"]["defaultSheet"] = ""
    return {device, symbol}, blobs, pid


def finish(root):
    index_path, = root.glob("*.eprj3")
    index = json.loads(index_path.read_bytes())
    sheet, = root.rglob("*.esch2")
    pcb, = root.rglob("*.epcb2")
    pages = records(sheet)
    omit, blobs, pid = frame(pages, index)
    output = {index_path: json.dumps(index, ensure_ascii=False, indent=2)}
    for file, docs in ((sheet, pages), (pcb, records(pcb))):
        lines = []
        for doc in docs:
            info = doc[0][1]
            kind = info["docType"]
            if info["uuid"] in omit:
                continue
            if kind == "BLOB" and all(h["id"] in blobs for h,_,_ in doc[1:]):
                continue
            canvas = any(h["type"] == "CANVAS" and b for h,b,_ in doc)
            for h, b, raw in doc:
                t = h["type"]
                if kind == "SCH_PAGE" and ((t == "COMPONENT" and h["id"] == pid)
                        or (t == "ATTR" and b and b.get("parentId") == pid)):
                    continue
                if kind == "BLOB" and t == "BLOB" and h["id"] in blobs:
                    continue
                if b is not None and fill(kind, t, b):
                    raw = raw.split("||", 1)[0] + "||" + json.dumps(
                        b, ensure_ascii=False, separators=(",", ":"))
                lines.append(raw)
                if t == "DOCHEAD" and kind == "SCH_PAGE" and not canvas:
                    lines.append('{"type":"CANVAS","ticket":1,"id":"CANVAS"}||'
                                 '{"originX":0,"originY":0,"yAxisDirection":"up"}')
        # A bare final record followed by a newline can vanish on reopen.
        output[file] = "|\n".join(lines)
    for text in output.values():
        if any(x in text for x in omit | blobs | {pid, "Drawing-Symbol_A4"}):
            raise ValueError("图框资源仍被引用")
    for file, text in output.items():
        file.write_bytes(text.encode("utf8"))


def validate(root, bridge):
    index, = root.glob("*.eprj3")
    profile = json.loads(index.read_bytes())["profile"]
    result = {}
    for ext, key, table in (("epcb2", "board", "boards"), ("esch2", "schematic", "schematics")):
        path, = root.rglob("*."+ext)
        data = bridge.call("format", "validate", "--file", path.resolve().as_posix())
        result[ext] = data["summary"]
        for p in data["problems"]:
            if (p["severity"] != "info" or p["code"] != "REF_UNVERIFIABLE"
                    or p.get("field") != key or p.get("value") not in profile[table]):
                raise ValueError("原生格式待核 " + ext)
    return result
