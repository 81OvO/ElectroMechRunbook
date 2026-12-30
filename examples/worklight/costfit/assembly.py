"""直接读逐位和合并物料、双单位坐标、图网与板回读。仅适用于随附补光灯。"""
import csv
import io
import json
import re
from decimal import Decimal as D
from hashlib import sha256

from fixture import NETS, PITCH
from materials import check

STATES = ("WP","WPT","WM","WD","WU")
AUX = {"Q2","R8","C7"}
MIL = D("0.0254")
COLUMNS = ("Mid X","Mid Y","Ref X","Ref Y","Pad X","Pad Y")
BOM = ("No.","Quantity","Designator","Manufacturer Part","Footprint","Name",
       "Supplier Part","Add into BOM","EMR_Fitted","EMR_Revision")
GROUP = ("No.","Quantity","Comment","Designator","Footprint","Value",
         "Manufacturer Part","Manufacturer","Supplier Part","Supplier")
PNP = ("Designator","Device","Footprint",*COLUMNS,"Pins","Layer","Rotation",
       "SMD","Comment","Value","Type","Supplier","Datasheet")
HEADS = {"bom.csv": ((*BOM,"Value","EMR_CandidateSKU"),), "default.csv": (GROUP,),
         "pnp.csv": (PNP,), "mil.csv": (PNP,)}
FILES = {k.split(".")[0]: k for k in (*HEADS,"Protel2.net","JLCEDA.net","gerber.zip")}


def unique(pairs):
    out = {}
    for k, v in pairs:
        check(k not in out, f"键或位号重复 {k}")
        out[k] = v
    return out


def decode(raw):
    def invalid(s):
        raise ValueError(f"非法数值 {s}")
    return json.loads(raw, parse_float=D, parse_constant=invalid, object_pairs_hook=unique)


def signature(raw):
    return sha256(raw).hexdigest()


def sites_for(state, table):
    """双通道名义位置表 → 当前状态。把首存偏移、J2 移动、整支路去留分别处理。"""
    check(state in STATES, "未知版次")
    old = state in ("WP","WPT")
    sites = {}
    for ref, item in table.items():
        if ref in AUX and old:
            continue
        shift = D(0)
        if old and ref == "J2":
            shift = -PITCH
        if state == "WP" and ref in {"S1","D3","D4"}:
            shift = D("-0.25")
        fit = ref != "J2" and (ref not in AUX or state == "WM")
        xy = [D(item["xy"][0])+shift, D(item["xy"][1])]
        pads = {k: [D(x)+shift,D(y)] for k,(x,y) in item["pads"].items()}
        sites[ref] = {**item, "xy": xy, "pads": pads, "fit": fit}
    check(len(sites) == (21 if old else 24) and
          sum(r["fit"] for r in sites.values()) == (23 if state == "WM" else 20),
          f"{state} 全量或实装位数不同")
    return sites


def intake(path, state):
    raw = {name: (path / name).read_bytes() for name in (*FILES.values(),"readback.json","proof.json")}
    proof = decode(raw["proof.json"])
    check(proof["schema"] == "native-v1" and proof["case"] == state, f"{state} 原生索引版本不符")
    check(proof["version"].startswith("4.1.128"), "原生版本不同")
    receipt = decode(raw["readback.json"])
    check(receipt["variant"] == state and receipt["action"] == "capture" and
          receipt["revision"] == "WORKLIGHT-A", f"{state} 图板标识或重开回读不符")
    manifest = unique((r["key"],r) for r in receipt["files"])
    check(set(manifest) == set(FILES), "重开回读应含七份导出")
    trace = {}
    for name, data in raw.items():
        digest = signature(data)
        trace[name] = dict(bytes=len(data), sha256=digest, first8=data[:8].hex())
        if name != "proof.json":
            check(proof["files"][name] == digest, f"{state} {name} 摘要不符")
    for key, name in FILES.items():
        row = manifest[key]
        check((row["size"],row["sha256"],row["prefix"]) ==
              (len(raw[name]),trace[name]["sha256"],trace[name]["first8"]),
              f"{state} {name} 与回读的长度、摘要或字节头不符")
    return raw, receipt, trace


def read_table(name, raw):
    check(raw.startswith(b"\xff\xfe"), f"{name} 缺少 UTF-16LE 标记")
    text = raw[2:].decode("utf-16-le")
    check("\x00" not in text, f"{name} 含无效字节")
    # 导出的扩展名为 csv，实际以制表符分列。仅合并表的 Designator 可按逗号拆分。
    rows = csv.reader(io.StringIO(text, newline=""), delimiter="\t", strict=True)
    header = tuple(next(rows, ()))
    check(header in HEADS[name], f"{name} 表头不同 {header}")
    table, groups = {}, []
    for fields in rows:
        if not fields:
            continue
        check(len(fields) == len(header), f"{name} 第 {rows.line_num} 行字段数不符")
        item = dict(zip(header,fields))
        refs = item["Designator"].split(",") if name == "default.csv" else [item["Designator"]]
        if "Quantity" in header:
            check(item["No."] == str(len(groups)+1) and item["Quantity"] == str(len(refs)),
                  f"{name} {refs} 序号或数量不符")
        groups.append(sorted(refs))
        for ref in refs:
            check(re.fullmatch("[A-Z][1-9][0-9]*",ref) and ref not in table,
                  f"{name} 位号无效或重复 {ref}")
            table[ref] = item
    check(table, f"{name} 空表")
    return table, sorted(groups)


def tables(raw, sites):
    parsed = {name: read_table(name,raw[name]) for name in HEADS}
    single, merged, mm, mil = (parsed[k][0] for k in HEADS)
    fitted = {ref for ref, part in sites.items() if part["fit"]}
    for name,(rows,_) in parsed.items():
        want = set(sites) if name in {"pnp.csv","mil.csv"} else fitted
        check(set(rows) == want, f"{name} 位号差异 缺 {sorted(want-rows.keys())} 多 {sorted(rows.keys()-want)}")
    bom, groups = {}, {}
    for ref, row in single.items():
        other = merged[ref]
        mpn = row["Manufacturer Part"]
        check(mpn == other["Manufacturer Part"] == sites[ref]["mpn"], f"{ref} 订货码不符")
        check(row["Add into BOM"] == row["EMR_Fitted"] == "yes", f"{ref} 非实装位进入 BOM")
        check(row["Footprint"] == other["Footprint"] == mm[ref]["Footprint"] != "",
              f"{ref} 封装标记不符")
        check(row["Name"] == other["Comment"] == mm[ref]["Comment"] and
              row["Supplier Part"] == other["Supplier Part"] and
              other["Value"] == mm[ref]["Value"], f"{ref} 逐位与合并表字段不符")
        check(row["EMR_CandidateSKU"] == sites[ref]["sku"] and
              row["Supplier Part"] == other["Supplier"] == "",
              f"{ref} 候选货号不同或与供应商绑定混淆")
        check(row["Value"] == other["Value"], f"{ref} 值不同")
        bom[ref] = mpn
        groups.setdefault(mpn,[]).append(ref)
    check(parsed["default.csv"][1] == sorted(sorted(v) for v in groups.values()),
          "合并 BOM 与逐位同料归并不一致")
    return bom, mm, mil, single, merged


def numeric(text, unit):
    check(re.fullmatch(r"-?(?:0|[1-9]\d*)(?:\.\d+)?" + unit, text), f"坐标或单位不符 {text}")
    return D(text.removesuffix(unit))


def coordinate(ref, site, mm, mil):
    check(all(mm[k] == mil[k] for k in PNP if k not in COLUMNS), f"{ref} 双单位非坐标字段冲突")
    check(mm["Layer"] == "T" and mm["Rotation"] == str(site["angle"]), f"{ref} 面别或角度不符")
    pads = site["pads"]
    # 实导 Pad 列按这些封装的盘号逐一确认。D1 取 A，Q1/Q2 取 C。
    first = {"J1":"A1+B12", "D1":"A", "Q1":"C", "Q2":"C", "S1":"A"}.get(ref,"1")
    check(mm["Pins"] == str(len(pads)) and mm["SMD"] == ("No" if ref == "J1" else "Yes"),
          f"{ref} 脚数或 SMD 标识不符")
    mid = [(max(axis) + min(axis))/2 for axis in zip(*pads.values())]
    anchors = [*mid,*site["xy"],*pads[first]]
    x = [numeric(mm[k],"mm") for k in COLUMNS]
    y = [numeric(mil[k],"mil") for k in COLUMNS]
    diff = [a-b*MIL for a,b in zip(x,y)]
    for i, field in enumerate(COLUMNS):
        # 0.001 mm 和 0.1 mil 两个导出分辨率。另保留相对名义位置的误差。
        check(abs(x[i] - anchors[i]) <= D("0.0005") and
              abs(y[i]*MIL - anchors[i]) <= D("0.05")*MIL and
              abs(diff[i]) <= D("0.0005") + D("0.05")*MIL,
              f"{ref} {field} 实得 {x[i]} mm / {y[i]} mil，预期 {anchors[i]} mm")
    return dict(mid_mm=x[:2], ref_mm=x[2:4], pad_mm=x[4:], pad_pin=first,
                layer=mm["Layer"], rotation_deg=site["angle"], smd_field=mm["SMD"],
                footprint=mm["Footprint"], pins_field=mm["Pins"], mil=y,
                mm_minus_mil_mm=diff, mm_minus_expected_mm=[a-b for a,b in zip(x,anchors)],
                mil_minus_expected_mm=[a*MIL-b for a,b in zip(y,anchors)])


def read_protel(raw):
    lines = [x.strip() for x in raw.decode("utf-8-sig").splitlines() if x.strip()]
    check(lines and lines[0] == "PROTEL NETLIST 2.0", "Protel2 版本不符")
    active = False
    net = None
    pairs = []
    for line in lines[1:]:
        if line == "(":
            check(not active, "Protel2 网表括号嵌套")
            active, net = True, None
        elif line == ")":
            check(active and net, "Protel2 空网或括号不成对")
            active = False
        elif active and net is None:
            net = line
        elif active:
            pairs.append((line.split()[0],net))
    check(not active, "Protel2 网表不完整")
    return unique(pairs)


def board_rows(raw, receipt, sites, mm, mil, single, merged):
    """用两种导出网表与重开板侧读数交叉核对实装、孔槽补焊及探针。"""
    sheet = decode(raw["JLCEDA.net"])
    pcb = decode(receipt["pcbList"])
    protel = read_protel(raw["Protel2.net"])
    graph, board = [unique((c["props"]["Designator"],c) for c in doc["components"].values())
                    for doc in (sheet,pcb)]
    components = unique((c["ref"],c) for c in receipt["after"])
    copper = unique(((c["ref"],c["number"]),c) for c in receipt["detail"])
    check(sheet["projectId"] == pcb["projectId"] == receipt["project"], "图板网表项目不同")
    check(graph.keys() == board.keys() == components.keys() == sites.keys(), "图板全量位号差异")
    check(copper.keys() == {(r,k) for r,s in sites.items() for k in s["pads"]}, "电盘数量或盘号不符")
    rows, joints, pins = {}, [], []
    for ref, site in sorted(sites.items()):
        part, row = components[ref], mm[ref]
        coord = coordinate(ref,site,row,mil[ref])
        flag = "yes" if site["fit"] else "no"
        check(part["bom"] is site["fit"] and part["other"]["EMR_Fitted"] == flag,
              f"{ref} 原生实装标记不同")
        check(row["Footprint"] == part["other"]["Footprint"] == "WA-" + site["template"],
              f"{ref} 原生封装不符")
        check(part["device"]["name"] == row["Device"] and part["name"] == row["Comment"] and
              part["other"]["Value"] == row["Value"], f"{ref} 机贴器件、值或注释不符")
        if ref != "J2":
            check(part["mpn"] == site["mpn"] and part["other"]["EMR_CandidateSKU"] == site["sku"]
                  and not part.get("supplier"), f"{ref} 板上订货码或候选货号不同")
        if site["fit"]:
            check(single[ref]["EMR_Revision"] == receipt["revision"] and
                  merged[ref]["Supplier"] == row["Supplier"], f"{ref} 物料标识或供应信息不同")
        for doc in (graph[ref],board[ref]):
            prop = doc["props"]
            check(prop["Add into BOM"] == prop["EMR_Fitted"] == flag and
                  prop["Convert to PCB"] == "yes" and prop["Unique ID"] == part["unique"]
                  and prop["EMR_Revision"] == receipt["revision"] and
                  prop["FootprintName"] == row["Footprint"] and prop["DeviceName"] == row["Device"],
                  f"{ref} 图板网表中实装、封装或器件属性不同")
            if ref != "J2":
                check(prop["Manufacturer Part"] == site["mpn"] and
                      prop["EMR_CandidateSKU"] == site["sku"] and not prop.get("Supplier Part"),
                      f"{ref} 图板网表订货码或候选货号不符")
        layer, x, y, angle = part["position"]
        check(layer == 1 and abs((D(angle)+360)%360-site["angle"]) <= D("0.00000001")
              and all(abs(D(p)*MIL-t) <= D("0.000002") for p,t in zip((x,y),site["xy"])),
              f"{ref} 板回读原点、面别或角度不符")
        by_net = unique((r["padNumber"], r["net"]) for r in part["padNets"])
        check(set(by_net) == set(site["pads"]), f"{ref} 板位脚数不符")
        for pin, xy in site["pads"].items():
            dot = f"{ref}.{pin}"
            pad = copper[ref,pin]
            loc = [D(v)*MIL for v in pad["center"]]
            check(len(loc) == 2 and all(abs(a-b) <= D("0.05")*MIL for a,b in zip(loc,xy))
                  and pad["parent"] == part["id"], f"{dot} 板回读中心或所属位号不符")
            net = pad["net"]
            check(net == by_net[pin], f"{dot} 逐盘与器件脚网不符")
            if ref == "J2" or (ref == "J1" and pin.startswith("SH")):
                check(graph[ref]["pinInfoMap"][pin]["net"] == board[ref]["pinInfoMap"][pin]["net"]
                      == protel[f"{ref}-{pin}"] == net, f"{dot} 图网或板网不符")
            if ref == "J2":
                shape = pad["shape"]
                check(shape[0] == "ELLIPSE" and shape[1] == shape[2] and
                      abs(D(shape[1])*MIL-D("1.60")) <= D("0.05")*MIL and
                      net == NETS[int(pin)-1] and pad["layer"] == 1 and pad["hole"] is None,
                      f"{dot} 裸盘直径、层别或脚网不符")
                pins.append(dict(pin=pin, net=net, x=loc[0], y=loc[1], diameter=D(shape[1])*MIL,
                                 nominal_mm=xy, delta_mm=[a-b for a,b in zip(loc,xy)],
                                 diameter_delta_mm=D(shape[1])*MIL-D("1.60")))
            if ref == "J1" and pin.startswith("SH"):
                check(net == "GND" and pad["layer"] == 12 and pad["plated"] is True and
                      pad["hole"][0] == "SLOT", f"{dot} 补焊槽或接地不符")
                joints.append(dict(pad=dot, net=net, center_mm=loc))
            elif ref == "J1":
                check(pad["layer"] == 1 and pad["hole"] is None, f"{dot} 非机贴顶盘")
        job = "probe" if ref == "J2" else "dnp" if not site["fit"] else "smt+hand" if ref == "J1" else "smt"
        rows[ref] = dict(job=job, mpn=part.get("mpn"), candidate_sku=None if ref=="J2" else site["sku"],
                         board_ref_mm=[D(x)*MIL,D(y)*MIL], **coord)
    check([j["pad"] for j in joints] == ["J1.SH1","J1.SH2","J1.SH3","J1.SH4"], "壳脚补焊不全")
    check(len(sites["J1"]["pads"])-len(joints) == 12, "J1 机贴盘应有 12 个")
    return rows, joints, pins


def assembly(raw, receipt, sites):
    bom, mm, mil, single, merged = tables(raw,sites)
    rows, joints, pins = board_rows(raw,receipt,sites,mm,mil,single,merged)
    smt = {r: p for r,p in rows.items() if p["job"].startswith("smt")}
    check(smt.keys() == bom.keys(), "机贴位号与逐位 BOM 不符")
    dnp = sorted(r for r,p in rows.items() if p["job"] == "dnp")
    max_error = max(abs(d) for r in rows.values() for d in r["mm_minus_mil_mm"])
    return dict(bom=bom, placements=rows, smt=sorted(smt), dnp=dnp, probe=["J2"],
                merged_kinds=len(set(bom.values())), hand=joints, pins=pins,
                j1_nominal_body_center_mm=[13,D("3.50")], max_mm_minus_mil_mm=max_error)
