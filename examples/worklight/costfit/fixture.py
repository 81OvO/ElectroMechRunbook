"""以实导针位和脚网独立判定接触。可选壳窗只核顶面检具。"""

from decimal import Decimal as D
from materials import check

NETS = ("V33", "SWDIO", "GND", "SWCLK", "NRST")
PITCH = D("2.54")
TIP = D("0.25")
ERROR = D("0.20")


def fixtures(state, pads):
    """针尖及径向误差必须完整落盘。擦边或多盘均不认领。"""
    check([p["pin"] for p in pads] == list("12345"), "J2 缺针或针序不符")
    check(tuple(p["net"] for p in pads) == NETS, "J2 脚网不符")
    result = {}
    old_board = state in ("WP","WPT")
    for label, start in (("F_P", D("29")), ("F_MD", D("31.54"))):
        target = old_board == (label == "F_P")
        needles = []
        for i, net in enumerate(NETS):
            x, y = start + i * PITCH, D("30")
            hits = []
            for pad in pads:
                dx, dy = pad["x"] - x, pad["y"] - y
                distance = (dx * dx + dy * dy).sqrt()
                radius = pad["diameter"] / 2
                if distance <= radius + TIP + ERROR:
                    gap = radius - TIP - ERROR - distance
                    check(gap >= 0, f"{label} 针 {i+1} 对 J2.{pad['pin']} 擦边，拒绝接触")
                    hits.append((pad, gap))
            check(len(hits) <= 1, f"{label} 针 {i+1} 可能接触多盘")
            hit, margin = hits[0] if hits else ({},None)
            verdict = ("MISS" if not hit else "MATCH" if hit["net"] == net else "WRONG_NET")
            want_pin = i+1 if target else i+2 if old_board else i
            want_net = NETS[want_pin - 1] if 1 <= want_pin <= 5 else None
            check(hit.get("net") == want_net and
                  hit.get("pin") == (str(want_pin) if want_net else None),
                  f"{label} 第 {i+1} 针命中对象偏离预期")
            nominal = D("0.35") if hit else None
            needles.append(dict(needle=i+1, intended_net=net, x=x, y=y, pin=hit.get("pin"),
                                landed_net=hit.get("net"), contact_margin_mm=margin,
                                nominal_contact_margin_mm=nominal,
                                margin_delta_mm=margin-nominal if hit else None, verdict=verdict,
                                to_correct_mm=[pads[i]["x"]-x,pads[i]["y"]-y]))
        counts = {v: sum(r["verdict"] == v for r in needles) for v in ("MATCH","MISS","WRONG_NET")}
        check([counts[k] for k in ("MATCH","MISS","WRONG_NET")] ==
              ([5,0,0] if target else [0,1,4]), f"{label} 针位汇总不符")
        result[label] = dict(nominal_match=target, power_authorized=False,
                             counts=counts, needles=needles)
    return result


def project(pads, nominal_xy):
    """名义壳坐标系下投影实导阵心，保留量化偏差，不代替首件。"""
    x = (pads[0]["x"] + pads[-1]["x"])/2 + 3
    y = (pads[0]["y"] + pads[-1]["y"])/2 + 4
    rows = {}
    for label, center in (("old",D("37.08")), ("moved",D("39.62"))):
        dx = x-center
        dy = y-34
        offset = (dx*dx+dy*dy).sqrt()
        gap = min((D("13.6") - D("12.4"))/2 - abs(dx),
                  (D("3.6") - D("2.4"))/2 - abs(dy))
        rows[label] = dict(offset_mm=offset, gap_mm=gap, gap_margin_mm=gap-D("0.40"),
                           fits=offset <= D("0.20") and gap >= D("0.40"))
        nominal = D("0.60") - abs(nominal_xy[0]+3-center)
        rows[label].update(nominal_gap_mm=nominal, gap_delta_mm=gap-nominal)
    return dict(projected_mm=[x, y, D("3.5")],
                center_delta_mm=[x-3-nominal_xy[0], y-4-nominal_xy[1]], windows=rows)


def match_window(label, spec, result):
    """与两份名义 fit-v1 计算分别对照，保留同一改版的旧窗和移窗。"""
    moved = label == "moved"
    x = D("39.62") if moved else D("37.08")
    check(spec["unit"] == "mm" and spec["frame"] == {"origin":[3,4,D("3.5")], "rotation":0},
          "检具框架不符")
    fields = dict(ref="J2", normal="+Z", direction="+Z", before=[D("34.08"),30,0],
                  after=[D("36.62"),30,0], envelope=[D("12.40"),D("2.40")],
                  size=[D("13.60"),D("3.60")], old_window=[D("37.08"),34],
                  window=[x,34], tolerance=D("0.20"), clearance=D("0.40"))
    for key, expected in fields.items():
        check(spec["opening"][key] == expected, f"检具输入 {key} 不符")
    check(len(result["checks"]) == 1 and result["命令"] == "fit" and result["unit"] == "mm",
          "应仅比较 J2 顶窗")
    row = result["checks"][0]
    check(result["status"] == row["status"] == ("pass" if moved else "fail") and
          row["ref"] == "J2" and row["normal"] == row["direction"] == "+Z"
          and row["board_shift"] == [PITCH,0,0] and row["window_shift"] == [x-D("37.08"),0],
          "顶窗状态或框架偏移不符")
    for case, aligned in ((row["before"], True), (row["reuse"], False), (row, moved)):
        expected = ((D(0),D("0.60"),D("0.20"),D(0)) if aligned else
                    (PITCH,D("-1.94"),D("-2.34"),D("2.34")))
        check(tuple(case[k] for k in ("offset","gap","margin","shortfall")) == expected
              and case["aligned"] is aligned and case["status"] == ("pass" if aligned else "fail"),
              "壳窗偏心、净隙或短缺量不符")
    return {k: row[k] for k in ("status","offset","gap","margin","shortfall","reasons")}
