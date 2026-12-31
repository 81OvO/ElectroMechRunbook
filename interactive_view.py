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
    groups.append(f'<path data-layer="edge" fill-rule="evenodd" d="{_path(b.plots["edge"].image)}"/>')
    bottom = "L" + str(len(b.stack)) if len(b.stack) >= 2 else None
    for face, copper, title in (("T", "L1", "顶面"), ("B", bottom, "底面")):
        extra = "" if face == "T" else "B"
        groups.append(f'<g data-face="{face}" class="{"off" if extra else ""}">')
        windows = []
        for key, layer in (("metal", copper), ("mask", "mask"+face),
                           ("paste", "paste"+face), ("silk", "silk"+face)):
            if layer not in b.plots:
                missing.append(title+LAYERS[key]+"缺层")
                continue
            image = b.plots[layer].image
            if image.is_empty:
                missing.append(title+LAYERS[key]+"空层")
                continue
            if key == "paste" and extra:
                from shapely import get_parts
                windows = list(get_parts(image))
                for i, polygon in enumerate(windows):
                    groups.append(f'<path data-layer="pasteB" data-window="{i}" '
                                  f'fill-rule="evenodd" d="{_path(polygon)}"/>')
            else:
                groups.append(f'<path data-layer="{key+extra}" fill-rule="evenodd" d="{_path(image)}"/>')
        if extra:
            count = 0
            for ref, (xy, side, _) in sorted(b.poses.items()):
                if side == "B":
                    x, y = _point(xy)
                    count += 1
                    groups.append(f'<g data-bottom-ref="{_show(ref)}"><circle cx="{x}" cy="{y}" r="1.25"/>'
                                  f'<text x="{x}" y="{1.7-y}" transform="scale(1 -1)">{_show(ref)}</text></g>')
            missing.append(f'底面器件中心 {count} 处，底膏连通窗口 {len(windows)} 处')
        groups.append("</g>")
    holes = union_all([_stroke(*row[:3]) for row in b.holes])
    if not holes.is_empty:
        groups.append(f'<path data-layer="holes" fill-rule="evenodd" d="{_path(holes)}"/>')
    if b.drill_unknown or not b.holes:
        missing.append("钻孔待核")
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
    layers = "".join(f'<label><input type="checkbox" data-switch="{k}" checked>顶{v}</label>'
                     for k,v in LAYERS.items() if k!="holes")
    bottom = "".join(f'<label><input type="checkbox" data-bottom="{k}B" checked>底{v}</label>'
                     for k,v in LAYERS.items() if k!="holes")
    select = ('<label>缺陷定位 <select id="spot"><option value="all">全部位置</option>'+
              "".join(options)+'</select></label>') if options else "未定位到报项"
    box = f"{x-2*unit} {-t-2*unit} {r-x+4*unit} {t-y+4*unit}"
    return f"""<div class="tools">{modes}<span>{select}</span></div>
    <div class="tools"><button data-side="T" aria-pressed="true">顶面</button>
    <button data-side="B" aria-pressed="false">底面</button>
    <span>顶视对齐 · 底面未镜像</span></div>
    <svg id="board" role="img" aria-label="同尺度双面与钻孔" viewBox="{box}">
    <g transform="scale(1 -1)">{''.join(groups)}{''.join(circles)}</g></svg>
    <div class="tools"><label><input type="checkbox" data-switch="holes" checked>钻孔</label>
    <div class="tools" data-face="T">{layers}</div>
    <div class="tools off" data-face="B">{bottom}
    <label><input type="checkbox" data-ref-toggle checked>底面器件中心</label></div></div>
    <p>双面 CAM 与钻孔 · 青色底膏，粉圈底件 · 母版蓝，改版橙 · 同原点，未重配准。仅按位号、脚号与线号辅助定位，
    补注来自输入。请另核同版及未定位项。{'。'.join(notes)}</p>"""
