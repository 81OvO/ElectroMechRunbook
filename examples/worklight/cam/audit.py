"""工位补光记忆灯的独立制造文件复核。无参数读取 examples 下五组配套原件，只输出摘要。"""
import argparse
from collections import Counter
from math import dist
import json
from pathlib import Path
import sys
from zipfile import BadZipFile

try:
    import shapely
    from artwork import digest, need
    from compare_cam import compare, contact, inject
    from measure import Board, CASES, TINY
except ImportError as exc:
    print(f"未能加载几何依赖或本例模块 {exc.name}",file=sys.stderr)
    sys.exit(2)


def read(case, folder):
    raw = {f:(folder/f).read_bytes() for f in ("proof.json","readback.json","gerber.zip")}
    proof = json.loads(raw["proof.json"])
    need(proof.get("case")==case and proof.get("schema")=="native-v1",f"{case} 案例标识或原生证明不符")
    for key in ("gerber.zip","readback.json"):
        need(proof["files"][key]==digest(raw[key]), f"{case} {key} 摘要不符")
    r = json.loads(raw["readback.json"])
    meta = [x for x in r["files"] if x["key"]=="gerber"]
    need(len(meta)==1 and meta[0]["sha256"]==digest(raw["gerber.zip"])
         and meta[0]["size"]==len(raw["gerber.zip"]), f"{case} 导出与回读不一致")
    board = Board(case,raw["gerber.zip"])
    b = board.r
    b["proof_sha256"] = digest(raw["proof.json"])
    b["readback_sha256"] = digest(raw["readback.json"])
    b["version"] = proof["version"]
    b["strict"] = {}
    for stage in ("save","reopen"):
        check = proof[stage]
        keys = ("schDrc","drc","schStrict","pcbStrict","ratlines")
        b["strict"][stage] = {k:check[k] for k in keys}
        if stage=="reopen":
            need(all(check[k]==r[k] for k in keys),f"{case} 重开证据不一致")
        if check["exit"]!=0 or check["schDrc"]!=[] or check["drc"]!=[] or any(
                check[k] is not True for k in ("schStrict","pcbStrict")):
            board.risk("STRICT_REPORT",stage)
        rats = check["ratlines"]
        if rats["total"] != 0 or rats["items"] != [] or rats["hasMore"] is not False:
            board.risk("RATLINES",stage,total=rats["total"])
    if len(r["detail"])!=len(board.expected):
        board.risk("READBACK_COUNT",case,count=len(r["detail"]))
    for name, spec in board.expected.items():
        pads=[p for p in r["detail"] if p["ref"]+"."+p["number"]==name]
        need(len(pads)==1,f"{case} 回读端点 {name} 不唯一")
        pad = pads[0]
        net = "" if spec["net"].startswith(("NC/","OPEN/")) else spec["net"]
        if pad["net"]!=net or pad["layer"]!=(12 if spec["both"] else 1):
            board.risk("READBACK_PAD",name,net=pad["net"],layer=pad["layer"])
        f = board.flashes["GTL"].get(name)
        if f:
            dx = [x-.0254*y for x,y in zip(f.xywh[:2],pad["center"],strict=True)]
            # 回读到 0.1 mil，保留该量差。几何及窄余量始终按实导单独复算。
            if max(map(abs,dx)) > .00127 + .00001 + TINY:
                board.risk("READBACK_CENTER",name,delta=dx)
            b["lands"]["GTL"][name]["api_center_delta"] = dx
    readback(board,r)
    return board,raw["gerber.zip"]


def readback(b,r):
    """以导出铜岛回核原生层、线网、孔网和标字。独立几何求解已在前一步完成。"""
    if r["viaCount"]!=len(b.vias) or len(r["vias"])!=len(b.vias):
        b.risk("VIA_COUNT",b.case,actual=len(b.vias),native=r["viaCount"])
    for k,h in b.vias.items():
        raw = [v for v in r["vias"] if dist(h.xywh[:2],[v["x"]*.0254,v["y"]*.0254])<=.00001]
        nets = b.r["conduction"]["barrel_nets"].get(k,[])
        if len(raw)!=1 or nets!=[raw[0]["net"]]:
            b.risk("VIA_NET",k,actual=nets)
        else:
            v=raw[0]
            if abs(h.radius*2-v["holeDiameter"]*.0254)>.00128 or any(
                    k not in b.flashes[l] or abs(2*b.flashes[l][k].radius-v["diameter"]*.0254)>.00128
                    for l in ("GTL","GBL")):
                b.risk("VIA_SIZE",k)
    if len(r["lines"])!=sum(b.r["axes"]["counts"].values()):
        b.risk("AXIS_COUNT",b.case,native=len(r["lines"]))
    seen=set()
    for layer,key in ((1,"GTL"),(2,"GBL")):
        for t in b.r["layers"][key]["traces"]:
            p,q=sorted(t["ends"])
            hits=[]
            for line in r["lines"]:
                if line["layer"]==layer:
                    a,c=sorted([[v*.0254 for v in line[xy]] for xy in ("start","end")])
                    if max(dist(p,a),dist(q,c),abs(t["width"]-line["width"]*.0254))<=.00001:
                        hits.append(line)
            if len(hits)!=1 or hits[0]["id"] in seen:
                b.risk("AXIS_GEOMETRY",[key,t["line"]],hits=len(hits))
                continue
            seen.add(hits[0]["id"])
            if hits[0]["id"]==r.get("mapping",{}).get("HAND_D3:0"):
                b.r["hand_track"] = dict(t,layer=key,locked=hits[0]["locked"],id=hits[0]["id"])
            if t["nets"]!=[[hits[0]["net"]]]:
                b.risk("AXIS_NET",[key,t["line"]],expected=hits[0]["net"],islands=t["nets"])
    hand = b.r.get("hand_track")
    if not hand or hand["locked"]!=(b.case!="WP") or hand["nets"]!=[["RED_A"]]:
        b.risk("HAND_TRACK","RED_A")
    texts = {k:m for k,m in b.ref["silk"].items() if m["shape"]=="TEXT"}
    if len(r["notes"])!=len(texts):
        b.risk("SILK_TEXT_COUNT","GTO")
    for k,mark in texts.items():
        x0,y0,x1,y1 = mark["bounds"]
        xy = [(x0+x1)/2,(y0+y1)/2]
        shown = [n for n in r["notes"] if dist(xy,[n["x"]*.0254,n["y"]*.0254])<=.00001]
        if len(shown)!=1:
            b.risk("SILK_ANCHOR",k)
            continue
        n=shown[0]
        if (n["text"]!=mark["text"] or n["layer"]!=3 or n["angle"]!=0 or n["align"]!=5 or
            n["reverse"] or n["mirror"] or abs(n["width"]*.0254-.15)>.00001 or
            abs(n["height"]*.0254-1.)>.00001):
            b.risk("SILK_TEXT",k)

def wu_ok(board):
    residual = [e["item"] for e in board.events if e["code"]=="RESIDUAL_PASTE"]
    extra = [e for e in board.events if e["code"]=="EXTRA_FLASH"]
    return (sorted(residual)==sorted(board.seven) and len(extra)==1
            and extra[0]["item"]=="GTP" and len(extra[0]["flashes"])==7
            and len(board.plots["GTP"].flashes)==82)


def classify(board):
    groups = {"strict":[],"connectivity":[],"copper":[],"process":[],"nominal_mask":[],"control":[]}
    expected = board.case=="WU" and wu_ok(board)
    for e in board.events:
        key = e["code"]
        if key in ("STRICT_REPORT","RATLINES"):
            bucket = "strict"
        elif key in ("INCOMPLETE_WALL","PAD_NO_COPPER","PAD_CUT","PAD_ROOT","ISOLATION",
                     "SHORT","OPEN","UNLABELLED_COPPER","TOUCH","TRACK_CUT"):
            bucket = "connectivity"
        elif expected and key in ("RESIDUAL_PASTE","EXTRA_FLASH"):
            bucket = "control"
        elif key=="NP_MASK_EXPANSION":
            bucket = "nominal_mask"
        elif any(word in key for word in ("PASTE","MASK","WINDOW","SILK")) or (
                e.get("layer") in ("GTS","GBS","GTP","GBP") or
                key=="EXTRA_FLASH" and e["item"] in ("GTS","GBS","GTP","GBP")):
            bucket = "process"
        else:
            bucket = "copper"
        groups[bucket].append(key)
    if board.case=="WU" and not expected:
        groups["process"].append("WU_INVALID_CONTROL")
    return {k:dict(Counter(items)) for k,items in groups.items()}


def brief(b):
    stats = b.r["conduction"]
    return {"铜盘":len(b.flashes["GTL"].keys() & b.expected.keys()),
            "顶膏":len(b.plots["GTP"].flashes), "顶膏面积":round(b.plots["GTP"].image.area,7),
            "孔槽":len(b.drill), "通网":f'{stats["connected"]}/{stats["multi"]}',
            "独立悬空":len(stats["isolated"]),"断":len(stats["opens"]),"短":len(stats["shorts"]),
            "重叠含近重叠":len(b.r["axes"]["overlaps"]),"报项":Counter(e["code"] for e in b.events)}


def inputs(args):
    if not args.input:
        return {case:Path(__file__).resolve().parents[2]/case/"native" for case in CASES}
    folders = {}
    for entry in args.input:
        case,sep,name = entry.partition("=")
        need(sep and case in CASES and case not in folders and name, "输入格式应为 代号=原件目录")
        folders[case]=Path(name)
    return folders


def run(args):
    folders = inputs(args)
    record = {"schema":"worklight-geometry-1", "scope":"nominal CAM, not manufacturing approval",
              "shapely":shapely.__version__,"geos":shapely.geos_version_string,
              "cases":{},"pairs":{},"contacts":{},"blockers":[]}
    blockers = record["blockers"]
    boards, raw = {}, {}
    for case,folder in folders.items():
        b,data = read(case,folder)
        boards[case] = b
        raw[case] = data
        record["cases"][case] = b.r
        b.r["findings_by_stage"] = classify(b)
        for stage,events in b.r["findings_by_stage"].items():
            if events and stage!="control":
                blockers.append(f"{case} {stage} {events}")
        print(case,json.dumps(brief(b),ensure_ascii=False))
    for old,new in (("WP","WPT"),("WPT","WM"),("WM","WU"),("WM","WD"),("WU","WD")):
        if old in boards and new in boards:
            pair = compare(boards[old],boards[new])
            record["pairs"][pair["pair"]] = pair
            blockers.extend(pair["events"])
    for src in ("WPT","WM"):
        for dest in ("WPT","WM","WD"):
            if src not in boards or dest not in boards:
                continue
            pair = src+"→"+dest
            hits = contact(boards[src],boards[dest])
            record["contacts"][pair] = hits
            expected = ["match"]*5
            if src=="WPT" and dest!="WPT":
                expected = ["miss"]+["wrong"]*4
            if src!="WPT" and dest=="WPT":
                expected = ["wrong"]*4+["miss"]
            if [x["state"] for x in hits]!=expected:
                blockers.append(pair+" 实露铜触点与预计错针不一致")
    if {"WM","WD"} <= boards.keys():
        record["faults"]={}
        for mode,label in (("translate","原尺寸平移"),("exchange","换窗")):
            result = inject(boards["WM"],boards["WD"],raw["WD"],mode)
            record["faults"][mode] = result
            print("内存"+label,result["count"],"漏印",*result["missing"],"残膏",*result["residual"],
                  "越出阻焊开口面积",round(result["overlap"]["outside_mask"],9))
            if not result["expected_rejection"]:
                blockers.append(f"内存等数{label}未准确识别")
    if args.svg:
        need({"WPT","WM","WD"} <= boards.keys(),"缺少对照图的三份原件")
        from plate import render
        with args.svg.open("x",encoding="utf8",newline="\n") as f:
            f.write(render(boards,record))
    if args.report:
        with args.report.open("x",encoding="utf8",newline="\n") as f:
            json.dump(record,f,ensure_ascii=False,allow_nan=False,indent=1)
            f.write("\n")
    for msg in blockers:
        print("受阻",msg)
    if "WU" in boards and wu_ok(boards["WU"]):
        print("真实反例 WU 的七处残膏已识别。该版不可接受。")
    return 1 if blockers else 0


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--input",action="append",metavar="CASE=DIR",help="仅核给出的原件目录，可重复指定")
    cli.add_argument("--report",type=Path,help="另存逐项 JSON 到不存在的新文件")
    cli.add_argument("--svg",type=Path,help="按 WPT、WM、WD 的实导生成新 SVG")
    try:
        return run(cli.parse_args())
    except (ValueError, OSError, BadZipFile, KeyError, IndexError, TypeError, shapely.errors.GEOSException) as exc:
        print("输入或复算受阻",type(exc).__name__,exc,file=sys.stderr)
        return 2


if __name__=="__main__":
    sys.exit(main())
