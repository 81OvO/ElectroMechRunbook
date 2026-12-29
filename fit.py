"""Read-only, optional rectangular openings, flat lids and mounting patterns."""

from decimal import Decimal, localcontext
from hashlib import sha256
import json
from pathlib import Path


def _need(ok, message):
    if not ok:
        raise ValueError(message)


def _unique(pairs):
    obj = {}
    for key, value in pairs:
        _need(key not in obj, f"重复的 JSON 字段 {key}")
        obj[key] = value
    return obj


def _invalid(token):
    raise ValueError(f"非法数字 {token}")


def _read(path, digest=None):
    raw = path.read_bytes()
    if digest is not None:
        _need(sha256(raw).hexdigest() == digest, f"{path.name} 与预期 SHA-256 不符")
    obj = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique,
                     parse_float=Decimal, parse_constant=_invalid)
    _need(isinstance(obj, dict), f"{path.name} 应为 JSON 对象")
    return obj


def _fields(obj, required, optional=""):
    _need(isinstance(obj, dict), "需要对象")
    missing = set(required.split()) - obj.keys()
    extra = obj.keys() - set((required + " " + optional).split())
    _need(not missing, f"缺少字段 {sorted(missing)}")
    _need(not extra, f"不支持的字段 {sorted(extra)}")


def _text(s):
    _need(isinstance(s, str) and s and s == s.strip() and s.isprintable(), "标识应为非空可打印文本")
    return s


def _number(x):
    _need(type(x) in (int, Decimal) and -100000 <= x <= 100000, "只接受有限的尺寸或坐标")
    value = Decimal(x)
    _need(value.as_tuple().exponent >= -6, "数值最多支持六位小数")
    return value


def _size(x, *, allow_zero=False):
    value = _number(x)
    _need(value > 0 or (allow_zero and value == 0), "尺寸须为正，留隙及公差须非负")
    return value


def _vector(items, length=2, *, size=False):
    _need(isinstance(items, list) and len(items) == length, f"需要 {length} 个数值")
    return [(_size if size else _number)(x) for x in items]


def _index(rows, key):
    _need(isinstance(rows, list) and rows, f"缺少 {key} 列表")
    result = {}
    for row in rows:
        name = _text(row[key])
        _need(name not in result, f"重复的 {key} {name}")
        result[name] = row
    return result


def _frame(obj):
    _fields(obj, "origin rotation")
    angle = obj["rotation"]
    _need(type(angle) is int and angle in (0, 90, 180, 270), "仅支持 0、90、180、270 度")
    return _vector(obj["origin"], 3), angle // 90


def _rotate(x, y, turns):
    return ((x, y), (-y, x), (-x, -y), (y, -x))[turns % 4]


def _place(frame, xy):
    (x0, y0, _), turns = frame
    x, y = _rotate(*xy, turns)
    return [x0 + x, y0 + y]


def _delta(a, b):
    return [x - y for x, y in zip(a, b, strict=True)]


def _radial(point, target, tolerance):
    delta = _delta(point, target)
    square = sum(d * d for d in delta)
    offset = square.sqrt()
    margin = tolerance - offset
    # Compare the squared distances before rounding for display.
    return dict(delta=delta, offset=offset, tolerance=tolerance,
                aligned=square <= tolerance * tolerance,
                offset_margin=margin, offset_shortfall=max(0, -margin))


def _finish(row, reasons):
    return dict(row, reasons=reasons, status="fail" if reasons else "pass")


def _opening_at(point, window, envelope, size, tolerance, clearance):
    row = _radial(point, window, tolerance)
    gaps = [(w - e) / 2 - abs(d) for w, e, d in zip(size, envelope, row["delta"])]
    margin = min(gaps) - clearance
    row.update(projected=point, window=window, gaps=gaps, gap=min(gaps),
               clearance=clearance, margin=margin, shortfall=max(0, -margin),
               suggest_window=point, suggest_size=[s + 2 * clearance for s in envelope])
    reasons = [] if row["aligned"] else ["offset"]
    if margin < 0:
        reasons.append("clearance")
    return _finish(row, reasons)


def _opening(root, frame, data):
    _fields(data, "ref panel normal envelope size old_window window tolerance clearance",
            "direction before after native")
    ref, panel = _text(data["ref"]), _text(data["panel"])
    direction, normal = data.get("direction"), data["normal"]
    sides = ("+X", "+Y", "-X", "-Y")
    _need(direction in sides + ("+Z", None) and normal in sides + ("+Z",), "未知接口或面板方向")
    aperture = _vector(data["size"], size=True)
    envelope = _vector(data["envelope"], size=True)
    old, window = _vector(data["old_window"]), _vector(data["window"])
    tolerance = _size(data["tolerance"], allow_zero=True)
    clearance = _size(data["clearance"], allow_zero=True)
    row = dict(kind="opening", ref=ref, panel=panel, normal=normal, direction=direction)
    if "native" in data:
        _need("before" not in data and "after" not in data, "不能以手填坐标覆盖回读")
        _need(direction in ("+Z", None), "裸触点仅支持顶面检具")
        before, after, row["evidence"] = _native_move(root, data["native"], ref)
    else:
        before, after = _vector(data["before"], 3), _vector(data["after"], 3)

    origin, turns = frame
    old_xyz, xyz = [_place(frame, p[:2]) + [origin[2] + p[2]] for p in (before, after)]
    row.update(before_xyz=old_xyz, after_xyz=xyz, board_shift=_delta(after, before),
               window_shift=_delta(window, old))
    if direction is None:
        return dict(row, status="unknown", reasons=["unknown_direction"])
    actual = "+Z" if direction == "+Z" else sides[(sides.index(direction) + turns) % 4]
    if actual != normal:
        return _finish(dict(row, actual=actual), ["direction_mismatch"])

    axes = (0, 1) if normal == "+Z" else (1, 2) if normal.endswith("X") else (0, 2)
    if normal == "+Z" and turns % 2:
        envelope.reverse()
    row.update(axes="".join("XYZ"[i] for i in axes), envelope=envelope, size=aperture)
    params = (envelope, aperture, tolerance, clearance)
    previous, current = ([p[i] for i in axes] for p in (old_xyz, xyz))
    row["before"] = _opening_at(previous, old, *params)
    row["reuse"] = _opening_at(current, old, *params)
    row.update(_opening_at(current, window, *params))
    return row


def _lid(frame, data):
    _fields(data, "z clearance parts")
    z = _number(data["z"])
    clearance = _size(data["clearance"], allow_zero=True)
    limit = z - frame[0][2] - clearance
    rows = []
    for ref, part in _index(data["parts"], "ref").items():
        _fields(part, "ref xy", "height")
        row = dict(kind="lid", ref=ref, xy=_place(frame, _vector(part["xy"])),
                   max_height=limit, clearance=clearance, lid_z=z)
        if part.get("height") is None:
            rows.append(dict(row, status="unknown", reasons=["unknown_height"],
                             height=None, top=None, gap=None, margin=None, shortfall=None))
            continue
        height = _size(part["height"])
        top = frame[0][2] + height
        margin = limit - height
        row.update(height=height, top=top, gap=z - top, margin=margin, shortfall=max(0, -margin))
        rows.append(_finish(row, ["clearance"] if margin < 0 else []))
    known = [r for r in rows if r["gap"] is not None]
    minimum = min((r["gap"] for r in known), default=None)
    return rows, dict(complete=len(known) == len(rows), gap=minimum,
                      refs=[r["ref"] for r in known if r["gap"] == minimum])


def _relative(root, name, *, native=False):
    name = _text(name)
    parts = name.split("/")
    _need("\\" not in name and ":" not in name and "" not in parts and "." not in parts,
          "引用须使用相对路径和正斜线")
    if native:
        _need(parts[-1] == "native" and ".." not in parts[1:], "未识别的原生资料目录")
        boundary = root.parent
    else:
        _need(".." not in parts and name.endswith(".json"), "基准文件须在输入目录内")
        boundary = root
    path = (root / name).resolve()
    _need(path.is_relative_to(boundary), "引用超出数据目录")
    return path


def _mounts(root, frame, data):
    _fields(data, "reference pairs")
    source = data["reference"]
    _fields(source, "path sha256")
    base = _read(_relative(root, source["path"]), _text(source["sha256"]))
    _fields(base, "schema unit frame pairs")
    _need(base["schema"] == "mount-reference-v1" and base["unit"] == "mm", "孔柱基准格式错误")
    baseline = _frame(base["frame"])
    old = _index(base["pairs"], "hole")
    pairs = _index(data["pairs"], "hole")
    _index(base["pairs"], "post")
    _index(data["pairs"], "post")
    _need(old.keys() == pairs.keys(), "孔位集合与基准不一致")
    for hole, pair in pairs.items():
        _fields(pair, "hole post xy post_xy")
        ref = old[hole]
        _fields(ref, "hole post xy post_xy tolerance locked")
        post, locked = ref["post"], ref["locked"]
        _need(pair["post"] == post and type(locked) is bool, f"{hole} 配对或锁定声明不符")
        tolerance = _size(ref["tolerance"], allow_zero=True)
        anchor = _vector(ref["post_xy"])
        original = _place(baseline, _vector(ref["xy"]))
        _need(_radial(original, anchor, tolerance)["aligned"], f"{hole} 基准本身超差")
        point = _place(frame, _vector(pair["xy"]))
        target = _vector(pair["post_xy"])
        row = _radial(point, target, tolerance)
        lock_delta = _delta(target, anchor) if locked else None
        reasons = [] if row["aligned"] else ["offset"]
        if locked and any(lock_delta):
            reasons.append("lock")
        fixed = anchor if locked else target
        board_xy = _rotate(*_delta(fixed, frame[0][:2]), -frame[1])
        row.update(kind="mount", hole=hole, post=post, xy=point, post_xy=target,
                   hole_shift=_delta(point, original), post_shift=_delta(target, anchor),
                   locked=locked, lock_xy=anchor if locked else None, lock_delta=lock_delta,
                   suggest_post_xy=anchor if locked else point, suggest_hole_xy=list(board_xy))
        yield _finish(row, reasons)


def _site(root, source, ref):
    """Read a top contact array from a pinned native-v1 capture, in mil."""
    _fields(source, "path case sha256")
    folder = _relative(root, source["path"], native=True)
    case = _text(source["case"])

    def file(name):
        path = (folder / name).resolve()
        _need(path.is_relative_to(folder), "原生资料路径越界")
        return path

    proof = _read(file("proof.json"), _text(source["sha256"]))
    _need(proof["schema"] == "native-v1" and proof["case"] == case, f"{case} 版本不符")
    files = proof["files"]
    board = _read(file("readback.json"), _text(files["readback.json"]))
    plan = _read(file("plan.json"), _text(files["plan.json"]))
    base = file("project")
    project = {}
    for path in base.rglob("*"):
        if path.is_file():
            _need(path.resolve().is_relative_to(base), "工程文件越界")
            project[path.relative_to(base).as_posix()] = sha256(path.read_bytes()).hexdigest()
    listed = {k[8:]: v for k, v in files.items() if k.startswith("project/")}
    _need("project.eprj3" in project and any(k.endswith(".epcb2") for k in project)
          and project == listed, f"{case} 工程摘要不符")
    for stage in ("save", "reopen"):
        record = proof[stage]
        _need(type(record["exit"]) is int and record["exit"] == 0 and record["project"] == project,
              f"{case} {stage} 工程记录不符")
        _need(record["version"] == _text(proof["version"]) and record["closed"] is True,
              f"{case} {stage} 版本或关闭记录不符")
    _need(proof["reopen"]["input_project"] == project, f"{case} 重开输入与保存版不符")
    _need(board["ready"] is True and board["variant"] == case
          and board["current"] == board["active"] == board["board"]["pcb"]
          and board["current"]["itemType"] == "PCB", f"{case} 回读板图不符")
    for key in ("schDrc", "schStrict", "drc", "pcbStrict", "ratlines"):
        _need(board[key] == proof["reopen"][key], f"{case} 重开记录 {key} 不符")

    part = _index(board["after"], "ref")[ref]
    layer, x, y, rotation = part["position"]
    _need(type(layer) is int and layer == 1 and _number(rotation) == 0 and part["bom"] is False,
          f"{ref} 需要顶面、未旋转的裸触点")
    mil = Decimal("0.0254")
    raw = [_number(v) * mil for v in (x, y)]
    anchor = [v.quantize(Decimal("0.001")) for v in raw]
    _need(anchor + [rotation] == _vector(plan["sites"][ref], 3), f"{case} {ref} 回读与计划不符")
    pads = _index([p for p in board["detail"] if p["ref"] == ref], "number")
    nets = _index(part["padNets"], "padNumber")
    _need(len(pads) == len(part["pads"]) and pads.keys() == nets.keys() == set(part["pads"]),
          f"{ref} 触点集合不符")
    pin_map, centers = {}, {}
    for pin, pad in pads.items():
        shape, w, h, angle = pad["shape"]
        _need(type(pad["layer"]) is int and pad["layer"] == layer
              and _number(pad["rotation"]) == _number(angle) == 0 and shape == "RECT"
              and pad["net"] == nets[pin]["net"], f"{ref}.{pin} 触点记录不符")
        pin_map[pin] = (_text(pad["id"]), _text(pad["net"]), _size(w), _size(h))
        centers[pin] = [value * mil for value in _vector(pad["center"])]
    # Pad centers are reported at 0.1 mil, component anchors at 0.0001 mil.
    middle = [sum(axis) / len(pads) for axis in zip(*centers.values())]
    _need(max(map(abs, _delta(raw, middle))) <= Decimal("0.00127127"), f"{ref} 触点中心与锚点不符")
    identity = (_text(board["board"]["uuid"]), _text(board["current"]["uuid"]),
                board["outline"], _text(part["id"]), _text(part["fp"]), pin_map)
    evidence = dict(case=case, sha256=source["sha256"], readback_sha256=files["readback.json"],
                    anchor=anchor, centers=centers)
    return proof, identity, evidence


def _native_move(root, data, ref):
    _fields(data, "before after")
    first, old_id, a = _site(root, data["before"], ref)
    last, new_id, b = _site(root, data["after"], ref)
    _need(old_id == new_id and first["case"] != last["case"] and last["parent"] == first["case"]
          and first["reopen"]["project"] == last["parent_project"] == last["save"]["input_project"],
          "不是同一板图的前后两版")
    shift = _delta(b["anchor"], a["anchor"])
    _need(any(shift), f"{ref} 未移动")
    for pin, center in a["centers"].items():
        change = _delta(b["centers"][pin], center)
        _need(max(map(abs, _delta(change, shift))) <= Decimal("0.00254"), f"{ref}.{pin} 未同步移位")
    return a["anchor"] + [0], b["anchor"] + [0], [a, b]


def _json_numbers(value):
    if isinstance(value, Decimal):
        return float(value) if value else 0.0
    if isinstance(value, list):
        return [_json_numbers(v) for v in value]
    if isinstance(value, dict):
        return {k: _json_numbers(v) for k, v in value.items()}
    return value


def run(path: Path) -> dict:
    """Check one fit-v1 request. Unknown geometry never counts as a pass."""
    try:
        with localcontext() as ctx:
            ctx.prec = 48
            path = Path(path).resolve()
            data = _read(path)
            _fields(data, "schema unit frame", "opening lid mounts description")
            _need(data["schema"] == "fit-v1" and data["unit"] == "mm", "需要 fit-v1 毫米输入")
            if "description" in data:
                _text(data["description"])
            frame = _frame(data["frame"])
            rows, summary = [], {}
            if "opening" in data:
                rows.append(_opening(path.parent, frame, data["opening"]))
            if "lid" in data:
                lid, summary["lid_min"] = _lid(frame, data["lid"])
                rows.extend(lid)
            if "mounts" in data:
                rows.extend(_mounts(path.parent, frame, data["mounts"]))
            _need(rows, "至少选择一项检查")
            for state in ("pass", "fail", "unknown"):
                summary[state] = sum(r["status"] == state for r in rows)
            status = "pass" if summary["pass"] == len(rows) else "fail"
            return _json_numbers(dict(status=status, unit="mm", checks=rows, summary=summary))
    except (KeyError, TypeError, IndexError, AttributeError, ArithmeticError) as exc:
        raise ValueError(f"输入或证据结构不完整，{exc}") from exc
