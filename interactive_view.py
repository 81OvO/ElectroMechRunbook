"""Draw normalized CAM geometry on one millimetre coordinate system."""
import math

from report import _need, _show, _string

LAYERS = {"metal":"铜", "mask":"阻焊", "paste":"锡膏", "silk":"丝印", "holes":"钻孔"}


def _point(p):
    _need(isinstance(p, (list, tuple)) and len(p) == 2
          and all(type(v) in (int, float) and abs(v) < 1e6 for v in p))
    return p


def _path(g):
    def ring(line):
        return "M" + " ".join(f"{x:.5f},{y:.5f}" for x, y in map(_point, line.coords)) + "Z"
    if g.is_empty:
        return ""
    if g.geom_type == "Polygon":
        return ring(g.exterior) + "".join(map(ring, g.interiors))
    return "".join(_path(part) for part in g.geoms)


def _board(path, version):
    from emrgeo.discovery import discover
    from emrgeo.plots import _stroke
    from shapely import union_all
    b = discover(path)
    _need("edge" in b.plots and "L1" in b.plots)
    groups = [f'<g class="{version}" data-version="{version}">']
    missing = []
    for key, layer in (("edge","edge"), ("metal","L1"), ("mask","maskT"),
                       ("paste","pasteT"), ("silk","silkT"), ("holes", None)):
        if layer is None:
            geometry = union_all([_stroke(*row[:3]) for row in b.holes])
            if b.drill_unknown or not b.holes:
                missing.append("钻孔待核")
        elif layer not in b.plots:
            missing.append(LAYERS[key]+"缺层")
            continue
        else:
            geometry = b.plots[layer].image
        if not geometry.is_empty:
            groups.append(f'<path data-layer="{key}" fill-rule="evenodd" d="{_path(geometry)}"/>')
        elif key != "edge" and layer:
            missing.append(LAYERS[key]+"空层")
    if b.issues:
        missing.append(f"另有 {len(b.issues)} 条读取提示，见 inspect")
    return b, "".join(groups)+"</g>", "、".join(missing)


def _locations(b, item):
    ref, pin = item.get("ref"), str(item.get("pin", ""))
    if isinstance(ref, str):
        if (ref, pin) in b.pads:
            yield b.pads[ref, pin][0]
        elif ref in b.poses:
            yield b.poses[ref][0]
    for key in item.get("ids", []) if isinstance(item.get("ids"), list) else []:
        if isinstance(key, str) and key in b.tracks:
            pts = b.tracks[key]["points"]
            yield [(a+c)/2 for a, c in zip(pts[0], pts[-1])]


def overlay(inputs, reports, marks):
    _need(type(marks) is list and len(marks) <= 500)
    if not inputs:
        _need(not marks)
        return '<p>未提供制造叠图。可加入 --before 与 --after 目录。</p>'
    boxes, groups, notes, locations = [], [], [], []
    for version, path in inputs.items():
        board, group, note = _board(path, version)
        groups.append(group)
        boxes.append(board.plots["edge"].image.bounds)
        caption = "母版" if version == "before" else "改版"
        if note:
            notes.append(caption+" · "+note)
        for report in reports:
            for item in report.get("issues", []):
                side = item.get("revision") or item.get("comparison_side")
                if side in ("parent","before") and version != "before":
                    continue
                if side in ("child","after") and version != "after":
                    continue
                for xy in _locations(board, item):
                    locations.append((caption+" · "+item["code"]+" "+str(item.get("ref", "")), xy, version))
    for mark in marks:
        _need(isinstance(mark, dict) and set(mark) == {"label","xy"} and _string(mark["label"]))
        locations.append(("补注 · "+mark["label"], mark["xy"], "both"))
    x, y, r, t = zip(*boxes)
    x, y, r, t = min(x), min(y), max(r), max(t)
    _point((x,y))
    _point((r,t))
    _need(r > x and t > y)
    unit = max(r-x, t-y)/44
    circles = []
    options = []
    for i, (label, xy, version) in enumerate(locations):
        u, v = _point(xy)
        if not (x-unit <= u <= r+unit and y-unit <= v <= t+unit):
            raise ValueError("定位超出同坐标板框，请核对版本与坐标系")
        circles.append(f'<g data-version="{version}"><circle data-point="{i}" cx="{u}" cy="{v}" r="{unit}"/></g>')
        options.append(f'<option data-version="{version}" value="{i}">{_show(label)} · {u:.2f}, {v:.2f} mm</option>')
    title = {"before":"母版", "after":"改版", "both":"叠加"}
    modes = "".join(f'<button data-mode="{k}" aria-pressed="true">{v}</button>'
                    for k,v in title.items() if k in inputs or k=="both" and len(inputs)==2)
    layers = "".join(f'<label><input type="checkbox" data-switch="{k}" checked>{v}</label>'
                     for k,v in LAYERS.items())
    select = ('<label>缺陷定位 <select id="spot"><option value="all">全部位置</option>'+
              "".join(options)+'</select></label>') if options else "未定位到报项"
    box = f"{x-2*unit} {-t-2*unit} {r-x+4*unit} {t-y+4*unit}"
    return f"""<div class="tools">{modes}<span>{select}</span></div>
    <svg id="board" role="img" aria-label="同尺度顶面与钻孔" viewBox="{box}">
    <g transform="scale(1 -1)">{''.join(groups)}{''.join(circles)}</g></svg>
    <div class="tools">{layers}</div>
    <p>顶面 CAM 与钻孔 · 母版蓝，改版橙 · 同原点，未重配准。仅按位号、脚号与线号辅助定位，
    补注来自输入。请另核同版及未定位项。{'。'.join(notes)}</p>"""
