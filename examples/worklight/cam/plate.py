"""把同一批制造文件的实形排入中文 SVG。视窗只裁剪，正视与放大均不镜像。"""
from html import escape
from shapely import get_parts, union_all

from artwork import need


INK, MUTED, LINE = "#132C3B", "#496476", "#D1DEE1"
PAPER, WHITE = "#EDF3F3", "#FFFFFF"
BASE, BOT, TOP, PASTE, HOLE, SILK = "#133242", "#216578", "#FFBD5A", "#FFF6D9", "#071927", "#9FF7DC"
GREEN, WARN, HIGHLIGHT = "#006959", "#A23326", "#FF675A"


def fmt(v):
    return f"{v:.5f}".rstrip("0").rstrip(".")


def path(geometry, color, extra=""):
    # 0.0015 mm 是 SVG 显示用的简化参数。实际轮廓偏差需另测，所有复算读取原始图元。
    coords = []
    for g in get_parts(geometry.simplify(.0015,preserve_topology=True)):
        if g.area <= 0:
            continue
        for ring in (g.exterior,*g.interiors):
            coords.append("M"+" ".join(f"{fmt(x)},{fmt(y)}" for x,y in list(ring.coords)[:-1])+"Z")
    return f'<path fill="{color}" fill-rule="evenodd" d="{"".join(coords)}" {extra}/>' if coords else ""


def board_symbol(board):
    need(board.r["outline"]["closed_rectangle"],"板框与对照图坐标不符")
    result = [f'<g id="plate-{board.case}">', '<rect width="58" height="34" fill="'+BASE+'"/>']
    for geo,color in ((board.metal["GBL"],BOT),(board.metal["GTL"],TOP),
                      (board.plots["GTP"].image,PASTE),(board.plots["GTO"].image,SILK)):
        result.append(path(geo,color))
    result.append(path(board.cut,HOLE,'stroke="#DCE3DA" stroke-width=".035"'))
    result.extend(['<rect width="58" height="34" fill="none" stroke="#90A4A8" stroke-width=".056"/>','</g>'])
    return "\n".join(result)


class Sheet:
    def __init__(self,boards):
        self.defs = [board_symbol(boards[k]) for k in ("WPT","WM","WD")]
        self.items = []
        self.raw = self.items.append

    def box(self,x,y,w,h,fill=WHITE,r=0,stroke="none"):
        self.raw(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" stroke="{stroke}"/>')

    def label(self,x,y,value,sz=22,color=INK,weight=500,anchor="start"):
        self.raw(f'<text x="{x}" y="{y}" font-size="{sz}" font-weight="{weight}" '
                 f'fill="{color}" text-anchor="{anchor}">{escape(str(value))}</text>')

    def rule(self,x,y,x2,y2,color=LINE,w=2):
        self.raw(f'<path d="M{x},{y} L{x2},{y2}" fill="none" stroke="{color}" stroke-width="{w}"/>')

    def chip(self,x,y,w,label,bg="#DBF2ED",fg=GREEN):
        self.box(x,y,w,38,bg,10)
        self.label(x+w/2,y+27,label,21,fg,700,"middle")

    def crop(self,case,left,top,x0,y0,x1,y1,s,overlay=""):
        cid = "crop"+str(len(self.defs))
        self.defs.append(f'<clipPath id="{cid}"><rect x="{left}" y="{top}" width="{(x1-x0)*s}" '
                         f'height="{(y1-y0)*s}" rx="6"/></clipPath>')
        self.raw(f'<g clip-path="url(#{cid})"><g transform="translate({left-x0*s} {top+y1*s}) scale({s} {-s})">'
                 f'<use xlink:href="#plate-{case}"/>{overlay}</g></g>')

    def finish(self):
        return "\n".join([
            '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            'width="2100" height="1600" viewBox="0 0 2100 1600" role="img" aria-labelledby="title desc">',
            '<title id="title">工位补光记忆灯三态实导对照</title>',
            '<desc id="desc">同尺度上视叠图。依次为手调首板、双路和减装。下方放大触点、撤膏位置和 USB 孔槽。</desc>',
            '<defs>', *self.defs, '</defs>',
            '<g font-family="Microsoft YaHei, Noto Sans CJK SC, Noto Sans SC, sans-serif">',
            *self.items, '</g>', '</svg>', ''])


def focus(pads):
    g = union_all([p.geo for p in pads])
    x0,y0,x1,y1 = g.bounds
    return (f'<rect x="{x0-.33}" y="{y0-.33}" width="{x1-x0+.66}" height="{y1-y0+.66}" '
            f'rx=".33" fill="none" stroke="#BDFBE0" stroke-width=".115" stroke-dasharray=".4 .19"/>')


def boards_row(s,boards):
    s.box(0,0,2100,1600,PAPER)
    s.box(50,48,7,77,GREEN,3)
    s.label(82,80,"工位补光记忆灯  /  三态制造图",42,INK,700)
    s.label(82,124,"58 × 34 mm  ·  顶视叠图，底铜未镜像  ·  三块板同尺度",24,MUTED)
    for i,(name,tone) in enumerate((("顶铜",TOP),("底铜",BOT),("顶膏",PASTE),("丝印",SILK),("孔槽",HOLE))):
        x = 1140+i*155
        s.box(x,54,32,23,tone,4,LINE)
        s.label(x+43,74,name,22,INK,600)
    s.rule(1920,66,2020,66,INK,4)
    for x in (1920,1970,2020):
        s.rule(x,59,x,73,INK,3)
    s.label(1970,101,"10 mm",18,MUTED,500,"middle")
    s.label(1140,124,"上排为扣钻后铜形。下排按相同板坐标裁取局部。",22,MUTED)
    for i,(case,name,sub) in enumerate((("WPT","手调首板","A-P*"),("WM","双路改版","A-M"),("WD","保留铜盘，撤三件","A-D"))):
        b = boards[case]
        x = 50+680*i
        s.box(x,163,640,493,WHITE,20,LINE)
        s.chip(x+28,185,94,sub)
        s.label(x+143,214,name,31,INK,700)
        s.label(x+609,213,case,22,MUTED,600,"end")
        pads = b.flashes["GTL"]
        n = len(pads.keys() & b.expected.keys())
        nwin = len(b.plots["GTP"].flashes)
        s.label(x+30,254,f"{n} 个铜盘   /   {nwin} 个膏窗   /   {len(b.vias)} 个过孔",22,MUTED)
        marked = focus([f for k,f in pads.items() if k.startswith("J2.")])
        if case!="WPT":
            for ref in ("Q2","R8","C7"):
                marked += focus([f for k,f in pads.items() if k.startswith(ref+".")])
        s.crop(case,x+30,270,0,0,58,34,10,marked)
        lengths = b.r["axes"]["counts"]
        s.label(x+30,639,"Gerber   "+b.r["gerber_sha256"][:12],17,MUTED)
        s.label(x+610,639,f'顶层 {lengths["GTL"]} 段   ·   底层 {lengths["GBL"]} 段',18,MUTED,500,"end")


def fixtures(s,boards,record):
    first = boards["WPT"]
    hits = record["contacts"]["WPT→WM"]
    same = record["contacts"]["WPT→WD"] == hits and record["pairs"]["WM→WD"]["layer_xor_mm2"]["GTS"]==0
    new = boards["WM"].r["J2"]
    old = first.r["J2"]
    delta = new["J2.1"]["xy"][0]-old["J2.1"]["xy"][0]
    s.box(50,684,940,604,WHITE,20,LINE)
    s.label(82,738,"J2 触点向右移动",33,INK,700)
    s.chip(382,706,144,f"{delta:+.2f} mm")
    s.chip(794,706,164,"禁用旧治具","#FBE7E1",WARN)
    s.label(82,779,"红圈为原针尖和偏差包络，信号标注取自目标板。",22,MUTED)
    x0 = 27.1
    for case,top,row in (("WPT",835,"首板"),("WM",1035,"改版")):
        s.label(100,top+65,row,23,INK,700,"middle")
        s.label(100,top+95,"P*" if case=="WPT" else ("M/D" if same else "M"),19,MUTED,600,"middle")
        overlay = ""
        for item in hits:
            x,y = item["xy"]
            overlay += (f'<circle cx="{x}" cy="{y}" r=".45" fill="none" stroke="{HIGHLIGHT}" '
                        'stroke-width=".058" stroke-dasharray=".12 .07"/>'
                        f'<circle cx="{x}" cy="{y}" r=".25" fill="#742923" stroke="#FFE0D5" stroke-width=".045"/>')
        s.crop(case,145,top,x0,28.66,43.6,31.34,50,overlay)
        for item in hits:
            x,y = item["xy"]
            s.label(145+50*(x-x0),top+50*(31.34-y)+6,item["needle"],17,WHITE,700,"middle")
        for key,pad in boards[case].r["J2"].items():
            x = 145+50*(pad["xy"][0]-x0)
            s.label(x,top-13,key[-1]+"  "+pad["net"],20,INK,600,"middle")
    s.label(145+50*(hits[0]["xy"][0]-x0),1022,
            "落空" if hits[0]["state"]=="miss" else "待核",21,WARN,700,"middle")
    s.label(82,1217,"旧针 1 落空，2 至 5 错网。旧针 3 会把 SWDIO 接地。"
            if [h["state"] for h in hits]==["miss"]+["wrong"]*4 else "触点对照受阻，请核实逐针记录。",23,WARN,700)
    s.label(82,1259,"针尖半径 0.25 mm，径向误差 0.20 mm。禁止带电试配。",21,MUTED)


def stencil(s,boards,record):
    change = record["pairs"]["WM→WD"]["removed_paste"]
    s.box(1010,684,1040,604,WHITE,20,LINE)
    s.label(1042,738,"第二路的七处膏窗",33,INK,700)
    s.chip(1810,706,202,f'移除 {change["mm2"]:.2f} mm²')
    s.label(1042,779,"上排为双路版，下排为减装版。红框标记留铜的禁印位置。",22,MUTED)
    panes = [
        (1162,47.47,53.96,26.22,"Q2   左上 E1、左下 E2、右 C","Q2."),
        (1547,53.15,56.25,22.5,"R8   上 1、下 2","R8."),
        (1742,26.76,31.44,13.1,"C7   左 1、右 2","C7."),
    ]
    for left,x0,x1,cy,label,prefix in panes:
        s.label(left+(x1-x0)*28,818,label,20,INK,600,"middle")
        for case,y in (("WM",835),("WD",1041)):
            overlay = ""
            if case=="WD":
                for key in boards[case].seven:
                    if key.startswith(prefix):
                        land = boards[case].flashes["GTL"][key]
                        overlay += path(land.geo.buffer(.036),"none",f'stroke="{HIGHLIGHT}" stroke-width=".06"')
            s.crop(case,left,y,x0,cy-1.65,x1,cy+1.65,56,overlay)
    for case,y in (("WM",835),("WD",1041)):
        s.label(1086,y+82,case,24,INK,700,"middle")
        s.label(1086,y+118,f'{len(boards[case].plots["GTP"].flashes)} 窗',21,MUTED,600,"middle")
    s.label(1042,1262,"各局部采用同一放大倍数。C7 位于板中部，和右上方的 Q2、R8 分开核对。",20,MUTED)


def footer(s,boards,record):
    d=boards["WD"]
    measures = d.r["locators"]
    nearest = min(m["GTL"]["nearest_copper"] for m in measures.values())
    ring = min(v["value"] for k,pair in d.r["annular"].items() if k.startswith("J1.") for v in pair.values())
    diff = record["pairs"]["WM→WD"]
    s.box(50,1316,2000,216,WHITE,20,LINE)
    s.crop("WD",78,1338,7.5,1.02,18.5,8.18,24)
    s.label(371,1366,"J1   定位孔与镀槽  /  WD",26,INK,700)
    s.label(371,1409,f"定位孔到最近顶铜 {nearest:.8f} mm，约余 {(nearest-.20)*1000:.3f} µm。",21,MUTED)
    s.label(371,1451,f"四处镀槽的双面最小环宽为 {ring:.5f} mm。",21,MUTED)
    radial = d.r["lands"]["GTS"]["J1.NP1"]["radial"]
    s.label(371,1493,f'阻焊外框 0.68 mm，{radial["edges"]} 边形最小扩量 {radial["min_expansion"]["value"]:.8f} < 0.04 mm。',20,WARN,600)
    s.rule(1094,1340,1094,1507)
    s.label(1126,1366,"WM → WD   制造轮廓差分",26,INK,700)
    cu = diff["after_drill_xor_mm2"]
    mask = sum(diff["layer_xor_mm2"][k] for k in ("GTS","GBS"))
    silk = sum(diff["layer_xor_mm2"][k] for k in ("GTO","GBO"))
    s.label(1126,1409,f'扣钻铜形差面积   顶层 {cu["GTL"]:.6g} mm²   /   底层 {cu["GBL"]:.6g} mm²',21,MUTED)
    s.label(1126,1451,f'阻焊 {mask:.6g} mm²   /   丝印 {silk:.6g} mm²   /   孔槽增删 {diff["added_drills"]+diff["removed_drills"]} 处',21,MUTED)
    s.label(1126,1493,"仅核本例制造图形。名义偏差和原始检查报项另列。",21,WARN,600)
    s.label(53,1574,"制造资料取自同版重开导出  ·  蓝绿色虚线指示放大区域  ·  缩放显示，请勿在图上量尺寸",20,MUTED)
    s.label(2047,1574,"原型技术验证   /   未放行",21,INK,700,"end")


def render(boards,record):
    need(all(c in boards for c in ("WPT","WM","WD")), "三态制造文件未齐")
    s=Sheet(boards)
    boards_row(s,boards)
    fixtures(s,boards,record)
    stencil(s,boards,record)
    footer(s,boards,record)
    return s.finish()
