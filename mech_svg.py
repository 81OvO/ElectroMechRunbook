"""Static vector views. Only verified geometry and escaped labels reach markup."""

from html import escape
from math import hypot

from mech import extent

INK = "#18304b"
MUTED = "#52687b"
AQUA = "#087a6e"
BLUE = "#2854a8"
TONES = {"pass":AQUA, "warn":"#a05b0c", "error":"#c23437"}


def draw(report):
    board, case = (report["model"][k] for k in ("board", "case"))
    l, b, r, t = case["cavity"]
    z, wall = board["thickness"], case["wall"]
    top, bottom = case["top"], -z-case["bottom"]
    rules = report["rules"]
    height = 490 + 206*((len(case["openings"])+1)//2)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 {height}" role="img" '
           'aria-label="板壳俯视、限高剖面与接口截面图" font-family="sans-serif">'
           '<title>板壳几何 · 2.5D</title>']
    put = out.append

    def rect(x, y, w, h, fill, stroke="none", radius=0, turn=0, alpha=1):
        put(f'<rect x="{x:.4f}" y="{y:.4f}" width="{w:.4f}" height="{h:.4f}" '
            f'rx="{radius:.4f}" fill="{fill}" stroke="{stroke}" fill-opacity="{alpha}" '
            f'transform="rotate({-turn:.4f} {x+w/2:.4f} {y+h/2:.4f})"/>')

    def text(x, y, msg, color=INK, size=14, align="start"):
        put(f'<text x="{x:.3f}" y="{y:.3f}" font-size="{size}" fill="{color}" '
            f'text-anchor="{align}">{escape(str(msg))}</text>')

    def panel(x, y, w, h, title):
        rect(x,y,w,h,"#ffffff","#cedce2",10)
        text(x+18,y+28,title,INK,16)

    colors = {}
    for status in ("pass", "warn", "error"):
        for row in rules:
            if row["status"] == status:
                colors[row["ref"]] = TONES[status]

    def tone(ref):
        return colors[ref]

    rect(0,0,960,height,"#eef4f6")
    text(24,34,"板壳协同   /   2.5D",INK,21)
    text(934,33,"输入模型 · mm    " + report["检查结果"],TONES[report["status"]],17,"end")
    panel(16,55,518,377,"01    俯视    XY ↑")
    panel(546,55,398,377,"02    限高剖面    XZ 合并投影")
    parts = [p for p in board["components"] if p.get("w") and p.get("d") and p.get("angle") is not None]
    xs, ys = [l-wall,r+wall], [b-wall,t+wall]
    zs = [bottom-wall,top+wall]
    for x,y in board["outline"]:
        xs.append(x)
        ys.append(y)
    for p in parts:
        ex, ey = extent(p)
        xs.extend([p["x"]-ex,p["x"]+ex])
        ys.extend([p["y"]-ey,p["y"]+ey])
        if p.get("height") and p.get("side"):
            zs.append(p["height"] if p["side"] == "top" else -z-p["height"])
    s = min(474/(max(xs)-min(xs)), 269/(max(ys)-min(ys)))
    X = lambda x: 275 + s*(x-(max(xs)+min(xs))/2)
    Y = lambda y: 245 - s*(y-(max(ys)+min(ys))/2)
    rect(X(l-wall), Y(t+wall), s*(r-l+2*wall), s*(t-b+2*wall), "#a4b3c0")
    rect(X(l), Y(t), s*(r-l), s*(t-b), "#f6f9fc")
    for op in case["openings"]:
        u, w, face = op["u"], op["w"], op["wall"]
        if face in ("north","south"):
            rect(X(u-w/2),Y(t+wall if face=="north" else b),s*w,s*wall,"#fff",BLUE)
        elif face in ("east","west"):
            rect(X(l-wall if face=="west" else r),Y(u+w/2),s*wall,s*w,"#fff",BLUE)
        else:
            rect(X(u-w/2),Y(op["v"]+op["h"]/2),s*w,s*op["h"],"none",BLUE,s*op.get("radius",0))

    def poly(points, fill, stroke):
        coords = " ".join(f"{X(x):.4f},{Y(y):.4f}" for x,y in points)
        put(f'<polygon points="{coords}" fill="{fill}" stroke="{stroke}" fill-opacity=".45"/>')

    def circle(p, radius, fill, color):
        put(f'<circle cx="{X(p["x"]):.4f}" cy="{Y(p["y"]):.4f}" r="{s*radius:.4f}" '
            f'fill="{fill}" stroke="{color}"/>')

    poly(board["outline"],"#d5ede7",AQUA)
    for p in board.get("copper", []) + board.get("pads", []) + parts:
        color = tone(p["ref"]) if "ref" in p else "#bf8f53"
        if "polygon" in p:
            poly(p["polygon"],color,color)
        elif "diameter" in p:
            circle(p,p["diameter"]/2,color,color)
        else:
            rect(X(p["x"]-p["w"]/2),Y(p["y"]+p["d"]/2),s*p["w"],s*p["d"],
                 color,color,s*p.get("radius",0),p.get("angle",0),.24)
    for p in case["posts"]:
        radius = max(p["flange"],p["diameter"],p["bolt"])/2 + p["keepout"]
        circle(p,radius,"none",tone(p["hole"]))
        circle(p,p["bolt"]/2,"none",BLUE)
    for p in board["holes"]:
        circle(p,p["diameter"]/2,"#ffffff",INK)
        text(X(p["x"]),Y(p["y"])+4,p["id"][:9],INK,11,"middle")
    labels = {}
    for p in parts:
        key = round(X(p["x"]),1), round(Y(p["y"]),1)
        labels.setdefault(key, []).append(p["ref"][:10])
    for (x,y), refs in labels.items():
        text(x,y+4," · ".join(refs),INK,12,"middle")
    text(34,409,"蓝框为开孔 · 孔外圈为禁布区 · 棕色为焊盘及铜",MUTED,13)

    f = min(355/(max(xs)-min(xs)),220/(max(zs)-min(zs)))
    U = lambda x: 745 + f*(x-(max(xs)+min(xs))/2)
    Z = lambda h: 235 - f*(h-(max(zs)+min(zs))/2)
    for plane in (top+wall,bottom):
        rect(U(l-wall),Z(plane),f*(r-l+2*wall),f*wall,"#a4b3c0")
    bx = [x for x,y in board["outline"]]
    rect(U(min(bx)),Z(0),f*(max(bx)-min(bx)),f*z,"#719b90")
    marked = []
    for p in parts:
        if not p.get("height") or not p.get("side"):
            continue
        up = p["side"] == "top"
        y = Z(p["height"] if up else -z)
        e = extent(p)[0]
        color = tone(p["ref"])
        rect(U(p["x"]-e),y,2*f*e,f*p["height"],color,color,0,0,.32)
        if color != AQUA or len(parts) <= 8:
            label = y-5 if up else y+f*p["height"]+14
            if up and label < Z(top)+14:
                label = min(label,Z(top+wall)-5)
            elif not up and label > Z(bottom)-5:
                label = max(label,Z(bottom-wall)+14)
            pos = U(p["x"])
            while any(abs(pos-a) < 32 and abs(label-b) < 13 for a,b in marked):
                label += -14 if up else 14
            if 100 <= label <= 364:
                marked.append((pos,label))
                text(pos,label,p["ref"][:10],color,12,"middle")
    text(565,378,f'顶盖 {top:g}    板厚 {z:g}    底盖 {-bottom-z:g}',INK)
    text(565,409,"剖面画实体高度 · 余量与开孔另核",MUTED,13)
    text(24,466,"绿色  通过      橙色  待核      红色  干涉或超限     /     各视图独立缩放，未知包络省略，详见规则表",MUTED,14)
    for i, op in enumerate(case["openings"]):
        ref = op["ref"]
        x, y = 16 + (i%2)*470, 485 + (i//2)*206
        panel(x,y,458,190,f'{ref[:15]}    /    {op["wall"]}    穿墙截面')
        metrics = {q["code"]:q["metrics"] for q in rules if q["ref"] == ref}
        m, plug = metrics["OPENING"], op.get("plug")
        if "du" not in m:
            text(x+18,y+95,"包络不全 · 待核",tone(ref))
            continue
        a, h = op["w"], op["h"]
        du, dv = m["du"], m["dv"]
        span = hypot(m["width"],m["height"])
        w2, h2 = (plug["w"],plug["h"]) if plug else (0,0)
        scale = min(213/max(a,2*abs(du)+max(span,w2)),129/max(h,2*abs(dv)+max(span,h2)))
        cx, cy = x+124, y+109
        rect(cx-scale*a/2,cy-scale*h/2,scale*a,scale*h,"#eef4f6",BLUE,scale*op.get("radius",0))
        cx += scale*du
        cy -= scale*dv
        rect(cx-scale*m["width"]/2,cy-scale*m["height"]/2,scale*m["width"],scale*m["height"],
             tone(ref),tone(ref),scale*m["radius"],m["rotation"],.23)
        if plug:
            rect(cx-scale*w2/2,cy-scale*h2/2,scale*w2,scale*h2,"none",INK,scale*plug.get("radius",0))
        text(x+246,y+61,"蓝框开孔 · 深框插头",MUTED,13)
        text(x+246,y+92,f'中心偏移    {m["offset"]:.2f}')
        text(x+246,y+124,f'接口净隙    {m["clearance"]:.2f}')
        text(x+246,y+156,"插头净隙    " + (f'{metrics["PLUG"]["clearance"]:.2f}' if plug else "待核"))
    if len(case["openings"]) % 2:
        x, y = 486, 485 + (len(case["openings"])//2)*206
        panel(x,y,458,190,"最小净隙    /    mm")
        measured = [r for r in rules if "clearance" in r["metrics"]]
        for index, row in enumerate(sorted(measured, key=lambda r:r["metrics"]["clearance"])[:4]):
            gap = row["metrics"]["clearance"]
            label = row["message"].split(" · ")[0]
            base = y+62+index*34
            text(x+18, base, row["ref"][:11],INK)
            text(x+122,base,label[:18],MUTED,13)
            text(x+439,base,f"侵入 {-gap:.2f}" if gap < -1e-8 else f"{gap:.2f}",
                 TONES[row["status"]],15,"end")
    put("</svg>")
    return "".join(out)
