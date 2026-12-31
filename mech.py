"""Offline 2.5-D model. All dimensions in mm, counterclockwise XY, board top at z=0."""

from hashlib import sha256
import json
from math import cos, sin, radians, hypot, isfinite
from pathlib import Path
import re

EPS = 1e-8
LABEL = {"pass": "通过", "warn": "警告", "error": "未通过"}
SIDES = ("east", "north", "west", "south")


def need(ok, message="板壳几何字段缺失或类型不支持"):
    if not ok:
        raise ValueError(message)


def unique(pairs):
    obj = dict(pairs)
    need(len(obj) == len(pairs), "JSON 重复键")
    return obj


def loads(s):
    data = json.loads(s, object_pairs_hook=unique)
    json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf8")
    return data


def fields(row, required, optional=""):
    keys = set(required.split())
    need(isinstance(row, dict) and keys <= row.keys() <= keys.union(optional.split()),
         f"需要字段 {required}，允许附加 {optional or '无'}")


def number(n):
    need(type(n) in (float, int) and abs(n) <= 1e7 and isfinite(n), "需要有限数值")
    return n


def vector(v, size=2):
    need(isinstance(v, list) and len(v) == size)
    return [number(n) for n in v]


def sizes(row, positive="", nonnegative=""):
    for key in positive.split():
        need(number(row[key]) > 0, f"{key} 应为正")
    for key in nonnegative.split():
        need(number(row.get(key, 0)) >= 0, f"{key} 不得为负")


def name(key):
    need(isinstance(key, str) and re.fullmatch(r"[\w.+#()-]{1,80}", key), "名称无效")
    return key


def rows(items, key):
    need(isinstance(items, list))
    out = {}
    for item in items:
        label = name(item[key])
        need(label not in out, f"{label} 重复")
        out[label] = item
    return out


def rotate(x, y, angle):
    a = radians(angle)
    return x*cos(a) - y*sin(a), x*sin(a) + y*cos(a)


def xy(o):
    return number(o["x"]), number(o["y"])


def corners(w, d, angle=0, radius=0):
    # A rounded rectangle is a core rectangle swept by a disc.
    for i, j in ((1, 1), (-1, 1), (-1, -1), (1, -1)):
        yield rotate(i*(w/2-radius), j*(d/2-radius), angle)


def sdf(x, y, w, d, radius):
    a, b = abs(x)-w/2+radius, abs(y)-d/2+radius
    return hypot(max(a, 0), max(b, 0)) + min(max(a, b), 0) - radius


def edges(points):
    return zip(points, points[1:] + points[:1])


def polygon(points):
    need(isinstance(points, list) and len(points) >= 3)
    pts = [tuple(vector(p)) for p in points]
    need(len(set(pts)) == len(pts), "轮廓重复顶点")
    need(abs(sum(a*d-b*c for (a,b),(c,d) in edges(pts))) > EPS, "零面积轮廓")

    def cross(a, b, c):
        return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])

    for i, (a, b) in enumerate(edges(pts)):
        for c, d in list(edges(pts))[i+1:]:
            if b == c or a == d:
                continue
            if any(max(a[k], b[k]) < min(c[k], d[k]) or max(c[k], d[k]) < min(a[k], b[k])
                   for k in (0, 1)):
                continue
            need(cross(a,b,c)*cross(a,b,d) > 0 or cross(c,d,a)*cross(c,d,b) > 0, "轮廓自交")


def distance(o, x, y):
    if "polygon" in o:
        inside = False
        gap = float("inf")
        for (a,b),(c,d) in edges(o["polygon"]):
            u, v = c-a, d-b
            t = min(1, max(0, ((x-a)*u + (y-b)*v)/(u*u+v*v)))
            gap = min(gap, hypot(x-a-u*t, y-b-v*t))
            if (b > y) != (d > y) and x < a+(y-b)*u/v:
                inside = not inside
        return -gap if inside else gap
    dx, dy = rotate(x-o["x"], y-o["y"], -o.get("angle", 0))
    if "diameter" in o:
        return hypot(dx, dy) - o["diameter"]/2
    return sdf(dx, dy, o["w"], o["d"], o.get("radius", 0))


def profile(o, second="h"):
    sizes(o, "w " + second, "radius")
    need(2*o.get("radius", 0) <= min(o["w"], o[second]), "圆角半径超限")


def feature(o):
    if "polygon" in o:
        fields(o, "id polygon")
        polygon(o["polygon"])
    elif "diameter" in o:
        fields(o, "id x y diameter")
        xy(o)
        sizes(o, "diameter")
    else:
        fields(o, "id x y w d", "angle radius")
        xy(o)
        number(o.get("angle", 0))
        profile(o, "d")


def extent(o):
    r = o.get("radius", 0)
    pts = list(corners(o["w"], o["d"], o["angle"], r))
    return [max(axis)+r for axis in zip(*pts)]


def overlap(a, b):
    """Planar interior intersection of two rounded rectangles."""
    def core(p):
        r = p.get("radius", 0)
        return [(p["x"]+x, p["y"]+y) for x,y in corners(p["w"], p["d"], p["angle"], r)]

    first, second = core(a), core(b)
    for p in (a,b):
        for angle in (p["angle"], p["angle"]+90):
            u, v = rotate(1, 0, angle)
            lo = [x*u+y*v for x,y in first]
            hi = [x*u+y*v for x,y in second]
            if max(min(lo)-max(hi), min(hi)-max(lo)) >= -EPS:
                # Disjoint rectangular cores. A closest pair includes a vertex.
                return any(distance(other, x, y) < obj.get("radius", 0)-EPS
                           for points,obj,other in ((first,a,b),(second,b,a)) for x,y in points)
    return True


def sweep(p, wall, plug, depth, board, case, add):
    """Straight insertion from the outside plane to the leading face."""
    z = board["thickness"]
    top = p["side"] == "top"
    center = p["height"]/2 if top else -z-p["height"]/2
    length = depth + case["wall"]
    if length <= EPS:
        return
    vertical = wall in ("top", "bottom")
    if not vertical:
        dx, dy = rotate(1, 0, SIDES.index(wall)*90)
        l, b, r, t = case["cavity"]
        x = p["x"] if abs(dx) < EPS else (r if dx > 0 else l) + dx*(case["wall"]-length/2)
        y = p["y"] if abs(dy) < EPS else (t if dy > 0 else b) + dy*(case["wall"]-length/2)

    def section(low, high):
        if vertical:
            if (high <= p["height"]+EPS if top else low >= -z-p["height"]-EPS):
                return None
            return dict(x=p["x"], y=p["y"], w=plug["w"], d=plug["h"], angle=0,
                        radius=plug.get("radius", 0))
        # Union of the plug's horizontal chords over this obstacle's height.
        distance_z = max(0, low-center, center-high)
        inset = plug["h"]/2-distance_z
        if inset <= EPS:
            return None
        radius = plug.get("radius", 0)
        width = plug["w"]
        if inset < radius:
            width -= 2*(radius-(radius**2-(radius-inset)**2)**.5)
        return dict(x=x, y=y, w=length, d=width, angle=SIDES.index(wall)*90)

    for other in board["components"]:
        if other is p or not other.get("side") or not other.get("height") or other.get("angle") is None:
            continue
        h = other["height"]
        area = section(0,h) if other["side"] == "top" else section(-z-h,-z)
        if area and other.get("w") and other.get("d") and overlap(area, other):
            add("SWEEP", p["ref"], f'直插路径被 {other["ref"]} 阻挡', status="error")
    area = section(-z-case["bottom"], case["top"])
    if area:
        for post in case["posts"]:
            radius = max(post["flange"],post["diameter"])/2
            if distance(area, *xy(post)) < radius-EPS:
                add("SWEEP", p["ref"], f'直插路径经过 {post["hole"]} 投影，法兰高度待核')
    area = section(-z,0)
    if area:
        # The side sweep is axis-aligned. Detect polygon edges in its open
        # interior, or a rectangle contained entirely inside the PCB.
        a, c = extent(area)
        for (x0,y0),(x1,y1) in edges(board["outline"]):
            start, end = 0, 1
            for origin, delta, half in ((x0-x,x1-x0,a),(y0-y,y1-y0,c)):
                if abs(delta) <= EPS:
                    if abs(origin) >= half-EPS:
                        end = -1
                else:
                    u, v = sorted(((-half-origin)/delta, (half-origin)/delta))
                    start, end = max(start,u), min(end,v)
            if start < end-EPS:
                add("SWEEP", p["ref"], "直插路径穿过板边", status="error")
                break
        else:
            if distance({"polygon":board["outline"]},x,y) < -EPS:
                add("SWEEP", p["ref"], "直插路径穿过板体", status="error")


def evaluate(board, case, hashes, notes):
    fields(board, "outline thickness components holes", "pads copper")
    fields(case, "cavity wall top bottom allowance openings posts")
    sizes(board, "thickness")
    sizes(case, "wall top bottom", "allowance")
    left, low, right, high = vector(case["cavity"], 4)
    need(left < right and low < high, "内腔边界无效")
    polygon(board["outline"])
    holes = rows(board["holes"], "id")
    parts = rows(board["components"], "ref")
    windows = rows(case["openings"], "ref")
    posts = rows(case["posts"], "hole")
    need(windows.keys() <= parts.keys() and posts.keys() <= holes.keys(), "开孔或螺柱无对应对象")
    rules = []
    obstacles = []
    thickness = board["thickness"]

    def add(code, ref, message, gap=None, *, status="warn", **metrics):
        status = status if gap is None else ("error" if gap < -EPS else "pass")
        if gap is not None:
            metrics.update(clearance=gap, intrusion=max(0, -gap))
            message += f" · 净隙 {gap if abs(gap) > EPS else 0:.2f} mm"
        values = {key: round(n, 8) for key, n in metrics.items()}
        rules.append(dict(code=code, ref=ref, message=message, status=status, metrics=values))

    for entry in notes:
        add("NATIVE", "PCB", entry)
    gap = min(min(x-left, right-x, y-low, high-y) for x,y in board["outline"])
    add("OUTLINE", "PCB", "板框至内壁", gap)
    if not parts:
        add("HEIGHT", "PCB", "无器件包络，限高待核")
    for key in ("pads", "copper"):
        if key not in board and posts:
            add("COVERAGE", key, "未提供禁布核对图元")
        for ref, obj in rows(board.get(key, []), "id").items():
            feature(obj)
            obstacles.append((key, ref, obj))
    for ref, p in parts.items():
        fields(p, "x y ref", "side angle w d radius height allowance facing")
        x, y = xy(p)
        side = p.get("side")
        need(side in (None, "top", "bottom"))
        for k in ("w", "d", "height"):
            if p.get(k) is not None:
                sizes(p, k)
        sizes(p, nonnegative="allowance radius")
        if p.get("facing") is not None:
            number(p["facing"])
        if p.get("w") and p.get("d"):
            profile(p, "d")
        window = windows.get(ref, {})
        wall = window.get("wall")
        if window:
            vertical = wall in ("top", "bottom")
            need(vertical or wall in SIDES, "未知壁面")
            fields(window, "ref wall u w h " + ("v" if vertical else "z"), "radius plug tolerance")
            profile(window)
            sizes(window, nonnegative="tolerance")
            u, v = number(window["u"]), number(window["v" if vertical else "z"])
            a, b = (low, high) if wall in ("east", "west") else (left, right)
            c, d = (low, high) if vertical else (-thickness-case["bottom"], case["top"])
            add("WINDOW", ref, "开孔至壁面边界", min(u-a-window["w"]/2, b-u-window["w"]/2,
                                                   v-c-window["h"]/2, d-v-window["h"]/2))
            plug = window.get("plug")
            if plug is not None:
                fields(plug, "w h", "radius reach")
                profile(plug)
                if "reach" in plug:
                    sizes(plug, "reach")
            if vertical and side and wall != side:
                raise ValueError("盖板开孔与贴装面不符")
            if vertical and "facing" in p:
                raise ValueError("顶底插接口不能声明平面朝向")
        if p.get("angle") is not None:
            number(p["angle"])
        known = p.get("w") and p.get("d") and p.get("angle") is not None
        if known:
            obstacles.append(("components", ref, p))
            ex, ey = extent(p)
            gaps = dict(east=right-x-ex, west=x-left-ex, north=high-y-ey, south=y-low-ey)
            add("WALL", ref, "实体至非开孔侧壁", min(g for key,g in gaps.items() if key != wall))
        else:
            add("ENVELOPE", ref, "平面轮廓或角度未知，侧壁与禁布待核")
        height = p.get("height")
        if side and height:
            margin = p.get("allowance", case["allowance"])
            limit = case[side] - margin
            if side != wall or not known:
                add("HEIGHT", ref, ("顶" if side == "top" else "底") + f"盖 · 实高 {height:.2f}，容许 {limit:.2f} mm",
                    limit-height, height=height, allowance=margin, allowed=limit, required=height+margin)
        else:
            add("HEIGHT", ref, "贴装面或高度待核")
        if not window:
            if "facing" in p:
                add("OPENING", ref, "接口未声明开孔")
            continue
        if not known or not side or not height:
            add("OPENING", ref, "接口姿态或包络不全，开孔与插拔待核")
            continue
        if vertical:
            du, dv = x-u, y-v
            w, h, angle, radius = p["w"], p["d"], p["angle"], p.get("radius", 0)
            depth = case[side]-height
        else:
            inside = gaps[wall] + 2*(ey if wall in ("north", "south") else ex)
            add("CONTACT", ref, "接口伸入内腔", inside)
            if "facing" in p:
                if p["facing"] is None:
                    add("FACING", ref, "接口朝向待核")
                else:
                    normal = p["angle"] + (1 if side == "top" else -1)*p["facing"]
                    delta = abs((normal-SIDES.index(wall)*90+180) % 360 - 180)
                    rules.append(dict(code="FACING", ref=ref, message=f"朝向偏差 {delta:.2f}°",
                                      status="error" if delta > EPS else "pass", metrics={"degrees":delta}))
            axis_x = wall in ("north", "south")
            du = (x if axis_x else y)-u
            dv = (height/2 if side == "top" else -thickness-height/2)-v
            w, h, angle, radius = 2*(ex if axis_x else ey), height, 0, 0
            depth = gaps[wall]
        offset = hypot(du, dv)
        if "tolerance" in window:
            add("ALIGN", ref, "中心偏移容差余量", window["tolerance"]-offset, offset=offset)

        def fit(width, height, rotation, r):
            return -max(sdf(du+dx, dv+dy, window["w"], window["h"], window.get("radius", 0))
                        for dx,dy in corners(width, height, rotation, r)) - r

        add("OPENING", ref, f"{wall} 开孔偏移 {offset:.2f} mm", fit(w,h,angle,radius),
            du=du, dv=dv, offset=offset, width=w, height=h, rotation=angle, radius=radius)
        if not plug:
            add("PLUG", ref, "插头穿墙截面与可达深度待核")
        else:
            add("PLUG", ref, "插头直线插拔", fit(plug["w"], plug["h"], 0, plug.get("radius", 0)))
            sweep(p, wall, plug, depth, board, case, add)
            required = max(0, depth+case["wall"])
            if "reach" in plug:
                add("REACH", ref, "外壁至接口插合余量", plug["reach"]-required, required=required)
            else:
                add("REACH", ref, "插头可达深度待核", required=required)
    previous = []
    for key, hole in holes.items():
        fields(hole, "id x y diameter")
        hx, hy = xy(hole)
        sizes(hole, "diameter")
        add("EDGE", key, "孔至板边", -distance({"polygon": board["outline"]}, hx, hy)-hole["diameter"]/2)
        for old in previous:
            spacing = hypot(hx-old["x"], hy-old["y"]) - (hole["diameter"]+old["diameter"])/2
            if spacing < -EPS:
                add("BORE", key, f'安装孔与 {old["id"]} 重叠', spacing)
        previous.append(hole)
        if key not in posts:
            add("MOUNT", key, "未指定配对螺柱")
            continue
        post = posts[key]
        fields(post, "hole x y diameter bolt flange keepout")
        x, y = xy(post)
        sizes(post, "diameter bolt flange", "keepout")
        if post["bolt"] > min(post["diameter"], post["flange"]):
            add("SHAFT", key, "螺杆直径大于柱体或法兰", status="error")
        for old in list(posts.values())[:list(posts).index(key)]:
            spacing = hypot(x-old["x"], y-old["y"]) - (max(post["diameter"],post["flange"])+
                                                        max(old["diameter"],old["flange"]))/2
            if spacing < -EPS:
                add("POST_OVERLAP", key, f'柱体与 {old["hole"]} 重叠', spacing)
        offset = hypot(x-hx, y-hy)
        add("MOUNT", key, f"孔柱偏心 {offset:.2f} mm", (hole["diameter"]-post["bolt"])/2-offset,
            offset=offset, dx=x-hx, dy=y-hy)
        radius = max(post["diameter"], post["flange"], post["bolt"])/2 + post["keepout"]
        add("POST", key, "柱禁布区至内壁", min(x-left, right-x, y-low, high-y)-radius)
        for category, ref, obj in obstacles:
            gap = distance(obj, x, y)-radius
            add("KEEPOUT", ref, f"{key} 禁布区与 {category}", gap, radius=radius, post_x=x, post_y=y)
    counts = {s: sum(r["status"] == s for r in rules) for s in LABEL}
    status = "error" if counts["error"] else "warn" if counts["warn"] else "pass"
    return {"命令":"mech", "检查结果": LABEL[status], "status":status, "release":False, "rules":rules,
            "issues":[dict(r, severity=r["status"]) for r in rules if r["status"] != "pass"],
            "summary":counts, "sha256":hashes, "model":{"board":board, "case":case, "notes":notes},
            "范围":"输入模型几何复核，未证实物、公差链与制造可行性。"}


def run(input_path, enclosure_path):
    path = Path(input_path)
    if path.is_dir():
        path /= "project.eprj3"
    raw, enc = path.read_bytes(), Path(enclosure_path).read_bytes()
    hashes = {"board":sha256(raw).hexdigest(), "case":sha256(enc).hexdigest()}
    case, notes = loads(enc.decode("utf-8-sig")), []
    try:
        if path.suffix.lower() in (".eprj3", ".epcb2"):
            from mech_native import extract
            board = extract(path, raw, case, hashes, notes)
        else:
            board = loads(raw.decode("utf-8-sig"))
        return evaluate(board, case, hashes, notes)
    except (LookupError, AttributeError, TypeError, StopIteration) as exc:
        raise ValueError("板壳输入缺字段或格式不支持") from exc


def report_svg(d):
    from mech_svg import draw
    model, hashes = d["model"], d["sha256"]
    fields(hashes, "board case", "pcb")
    need(all(re.fullmatch("[0-9a-f]{64}", x) for x in hashes.values()))
    notes = model["notes"]
    need(isinstance(notes, list) and all(isinstance(x, str) and x.isprintable() for x in notes))
    actual = evaluate(model["board"], model["case"], hashes, notes)
    need(json.dumps(d, sort_keys=True, allow_nan=False) == json.dumps(actual, sort_keys=True, allow_nan=False),
         "机电结论与所附模型不一致")
    return draw(actual)
