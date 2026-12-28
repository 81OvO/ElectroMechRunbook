"""JLCEDA Pro validation and explicit assembly data for the cost fixture."""

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("JSON 中有重复字段")
    return obj


def _object(text):
    try:
        obj = json.loads(text, object_pairs_hook=_unique)
        json.dumps(obj, allow_nan=False)  # Includes numeric overflow such as 1e999.
    except (ValueError, RecursionError) as exc:
        raise ValueError("JSON 无效或有重复字段") from exc
    if not isinstance(obj, dict):
        raise ValueError("应为 JSON 对象")
    return obj


def _run(cli, *args):
    try:
        result = subprocess.run(
            [cli, *args], stdin=subprocess.DEVNULL, capture_output=True,
            timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"嘉立创 EDA CLI {args[0]} 超时") from exc
    except OSError as exc:
        raise ValueError("无法启动嘉立创 EDA 专业版 CLI，请检查安装和路径") from exc
    if result.returncode or result.stderr.strip():
        raise ValueError(f"嘉立创 EDA CLI {args[0]} 异常，退出码 {result.returncode}")
    return result.stdout.decode("utf-8").strip()


def _expect(actual, expected, label):
    # JSON equality must distinguish false from 0 and true from 1.
    if json.dumps(actual, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise ValueError(f"format validate 的 {label} 与预期不符")


def _validate(path, raw, cli):
    help_text = _run(cli, "--help")
    version = re.match(r"JLCEDA Pro (\d+\.\d+\.\d+(?:\.[a-zA-Z0-9]+)?)(?:\r?\n|$)", help_text)
    if not version:
        raise ValueError("无法确认嘉立创 EDA 专业版 CLI 版本")
    report = _object(_run(cli, "format", "validate", "--file", str(path)))
    if report.keys() != {"ok", "value", "logs", "durationMs"}:
        raise ValueError("format validate 外层字段缺失或含未支持字段")
    if type(report["durationMs"]) not in (int, float) or report["durationMs"] < 0:
        raise ValueError("format validate 的 durationMs 无效")
    value = report.get("value")
    if report.get("ok") is not True or not isinstance(value, dict) or report.get("logs") != []:
        raise ValueError("format validate 调用失败或返回结构异常")
    if value.keys() != {"ok", "input", "docs", "summary", "problems"}:
        raise ValueError("format validate 的 value 字段缺失或含未支持字段")
    if value.get("ok") is not True:
        raise ValueError("format validate 文件校验未通过，请查看 CLI 的 problems")
    _expect(value.get("summary"), {"error": 0, "warning": 0, "info": 0, "byCode": {}}, "summary")
    _expect(value.get("problems"), [], "problems")
    count = raw.count(b"\n")
    _expect(value.get("input"), {
        "kind": "file", "path": str(path), "bytes": len(raw),
        "records": count, "bom": False, "crlf": False,
    }, "input")
    docs = value.get("docs")
    if not isinstance(docs, list) or len(docs) != 1 or not isinstance(docs[0], dict):
        raise ValueError("只支持一份 PCB 文档")
    uuid = docs[0].get("uuid")
    _expect(docs, [{
        "index": 0, "uuid": uuid, "docType": "PCB", "records": count,
        "atoms": count - 1, "deleted": False, "startLine": 1,
    }], "docs")
    return version.group(1), uuid


# Extra fields can carry history or assembly choices we cannot resolve.
_FIELDS = {
    "DOCHEAD": "docType uuid client",
    "CANVAS": ("originX originY unit gridXSize gridYSize snapXSize snapYSize "
               "altSnapXSize altSnapYSize gridType multiGridType highlightValue layerBrightness"),
    "META": "board parent title source zIndex",
    "COMPONENT": "groupId layerId locked zIndex x y angle attrs footprintPrimitives",
    "ATTR": ("locked zIndex layerId parentId x y key value keyVisible valueVisible fontFamily "
             "fontSize strokeWidth bold italic origin angle reverse expansion mirror"),
    "PAD_NET": "padNet padLen",
}
_ATTRS = {"Designator", "EMR_Part", "EMR_Fitted", "Add into BOM"}
_ID = re.compile(r"[0-9a-f]{16}")


def _read_parts(raw, uuid):
    if not raw.endswith(b"|\n") or b"\r" in raw:
        raise ValueError("记录必须以 | 和 LF 结束")
    lines = raw.decode("utf-8").split("\n")[:-1]
    if len(lines) < 9 or (len(lines) - 3) % 6:
        raise ValueError("空板或元件记录不完整")
    seen = set()

    def record(index, kind):
        line = lines[index]
        left, sep, right = line.partition("||")
        if not sep or not right.endswith("|"):
            raise ValueError(f"第 {index + 1} 行记录分隔符无效")
        head, data = _object(left), _object(right[:-1])
        keys = {"type", "ticket"} if kind == "DOCHEAD" else {"type", "ticket", "id"}
        if (head.keys() != keys or head["type"] != kind or type(head["ticket"]) is not int
                or head["ticket"] != index + 1 or data.keys() != set(_FIELDS[kind].split())):
            raise ValueError(f"第 {index + 1} 行不符合单版本 {kind} 记录约定")
        ident = head.get("id")
        if kind != "DOCHEAD":
            if not isinstance(ident, str) or not ident or ident in seen:
                raise ValueError(f"第 {index + 1} 行图元 id 缺失或重复")
            seen.add(ident)
        return ident, data

    _, doc = record(0, "DOCHEAD")
    if (doc["docType"] != "PCB" or doc["uuid"] != uuid
            or not all(isinstance(v, str) and _ID.fullmatch(v) for v in (uuid, doc["client"]))):
        raise ValueError("PCB 文档头错误或与 CLI 摘要不符")
    canvas_id, _ = record(1, "CANVAS")
    meta_id, meta = record(2, "META")
    if (canvas_id != "CANVAS" or meta_id != "META"
            or any(meta[k] != "" for k in ("parent", "board", "source"))):
        raise ValueError("只支持独立的单板夹具")

    parts = {}
    for i in range(3, len(lines), 6):
        cid, component = record(i, "COMPONENT")
        if (not _ID.fullmatch(cid) or type(component["groupId"]) is not int
                or component["groupId"] != 0 or type(component["layerId"]) is not int
                or component["layerId"] not in (1, 2)
                or component["attrs"] != {"DeviceName": "{}", "Devices": "[]", "Footprints": "[]"}):
            raise ValueError(f"第 {i + 1} 行元件分组、层或内嵌属性不受支持")
        attrs = {}
        for j in range(i + 1, i + 5):
            aid, attr = record(j, "ATTR")
            key, value = attr["key"], attr["value"]
            if (attr["parentId"] != cid or not re.fullmatch(cid + r"[0-9a-f]{6}", aid)
                    or not isinstance(key, str) or key not in _ATTRS or key in attrs
                    or not isinstance(value, str)):
                raise ValueError(f"第 {j + 1} 行属性归属、键或值无效")
            attrs[key] = value
        pid, pad = record(i + 5, "PAD_NET")
        if (pid != f'["PAD_NET","{cid}","1",""]' or pad["padNet"] != ""
                or type(pad["padLen"]) is not int or pad["padLen"] != 0):
            raise ValueError(f"第 {i + 6} 行焊盘映射不符合夹具约定")
        ref, part = attrs["Designator"], attrs["EMR_Part"]
        if not re.fullmatch(r"[A-Z]+[1-9][0-9]*", ref) or ref in parts:
            raise ValueError(f"第 {i + 1} 行元件的位号无效或重复")
        if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+/-]*", part)
                or part.upper() in {"DNP", "DNI", "DNL"}):
            raise ValueError(f"{ref} 缺少有效的 EMR_Part 料号")
        if attrs["EMR_Fitted"] != "yes" or attrs["Add into BOM"] != "yes":
            raise ValueError(f"{ref} 未明确声明实装并计入 BOM")
        parts[ref] = part
    return parts


def _stamp(path):
    info = path.stat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("需要普通 .epcb2 文件")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def read_board(path: Path, cli: str | None = None) -> dict:
    """Return parts, sha256 and cli_version for the subset in docs/eda.md."""
    if cli is None:
        cli = "lceda-pro.exe" if os.name == "nt" else "lceda-pro"
    if not isinstance(cli, str) or not cli.strip():
        raise ValueError("CLI 路径无效")
    if not isinstance(path, Path) or path.suffix != ".epcb2":
        raise ValueError("需要扩展名为 .epcb2 的 Path")
    try:
        path = path.absolute()
        stamp = _stamp(path)
        raw = path.read_bytes()
        version, uuid = _validate(path, raw, cli)
        parts = _read_parts(raw, uuid)
        if path.read_bytes() != raw or _stamp(path) != stamp:
            raise ValueError("校验期间 .epcb2 文件发生变化，请重新核对")
    except OSError as exc:
        raise ValueError("无法读取 .epcb2 文件或其状态") from exc
    return {"parts": parts, "sha256": hashlib.sha256(raw).hexdigest(), "cli_version": version}
