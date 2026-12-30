"""Verify printed WP markings and the complete per-pad mask/paste ledger."""
from collections import defaultdict
from math import cos, pi, sin, tau

import shapely as sh

from wp_contract import marks
from .assembly.radial import measure

# Bound plotting to the physical 4.5 metric grid. No process allowance here.
_HALF = .000005 + 1e-11


def _silk(case, ink, findings):
    intent = marks(case)
    by_id = {uid: [] for uid in intent}
    for row in ink["T"]:
        shape = row["poly"]
        targets = [uid for uid, m in intent.items() if sh.box(*m["box_mm"]).covers(shape.centroid)]
        if len(targets) != 1:
            findings.append(dict(code="WP_SILK_OWNER", message="丝印图元无唯一标识", line=row["line"],
                                 candidates=targets, bounds_mm=shape.bounds))
        else:
            by_id[targets[0]].append(row)
    if ink["B"]:
        findings.append(dict(code="WP_SILK_BOTTOM", message="存在额外底丝印", count=len(ink["B"])))
    readings = {}
    counts = {"DOT": 1, "CROSS": 2, "RIGHT_ARROW": 3, "K_BAR": 1}
    for uid, m in intent.items():
        rows = by_id[uid]
        form = m["shape"]
        expected = m["box_mm"]
        observed = list(map(float, sh.total_bounds([row["poly"] for row in rows]))) if rows else None
        data = dict(kind=form, expected_bounds_mm=expected, observed_bounds_mm=observed,
                    operations=len(rows), lines=[r["line"] for r in rows])
        readings[uid] = data
        if not rows:
            findings.append(dict(code="WP_SILK_MISSING", message="丝印标识缺失", uid=uid, **data))
            continue
        if form == "TEXT":
            ok = all(r["section"] == "Text" for r in rows) and sh.box(*expected).buffer(_HALF).covers(
                sh.box(*observed))
        else:
            ok = len(rows) == counts[form] and max(abs(x-y) for x, y in zip(expected, observed)) <= _HALF
            if form == "DOT":
                diameter = observed[2]-observed[0]
                data.update(diameter_mm=diameter, diameter_delta_mm=diameter-.5)
                ok &= all(r["op"] == "flash" and r["shape"] == "C" for r in rows)
            else:
                ok &= all(r["op"] == "line" and abs(r["width_mm"] - .15) <= _HALF for r in rows)
                x0, y0, x1, y1 = expected
                mid_x, mid_y = (x0+x1)/2, (y0+y1)/2
                if form == "RIGHT_ARROW":
                    tip = sh.Point(x1-.075, mid_y)
                    ok &= all(r["poly"].covers(tip) for r in rows)
                elif form == "CROSS":
                    ok &= all(r["poly"].covers(sh.Point(mid_x, mid_y)) for r in rows)
        if not ok:
            findings.append(dict(code="WP_SILK_SHAPE", message="丝印图形或标识包络不符", uid=uid, **data))
    return readings


def _pads(board, windows, findings):
    by_id = defaultdict(list)
    for row in windows:
        for uid in row["pads"]:
            by_id[uid].append(row)
    ledger = {}
    for comp in board["components"]:
        for pad in comp["pads"]:
            uid = pad["uid"]
            w, h = pad["w"], pad["h"]
            if pad["angle"] % 180:
                w, h = h, w
            openings = []
            for row in by_id[uid]:
                kind = row["kind"]
                grows = 2 * pad[kind + "_expansion_mm"]
                x0, y0, x1, y1 = row["poly"].bounds
                expected = [w+grows, h+grows]
                error = [x1-x0-expected[0], y1-y0-expected[1]]
                dx, dy = (x0+x1)/2 - pad["x"], (y0+y1)/2 - pad["y"]
                readings = dict(id=row["id"], kind=kind, side=row["side"], line=row["line"],
                                measured_mm=[x1-x0, y1-y0], expected_mm=expected,
                                size_delta_mm=error, center_delta_mm=[dx, dy])
                openings.append(readings)
                if max(map(abs, (*error, dx, dy))) > _HALF:
                    findings.append(dict(code="WP_APERTURE_GRID", message="开口位置或尺寸超出输出格点误差",
                                         uid=uid, **readings))
            ledger[uid] = dict(net=pad["electrical_net"], isolation="" if pad["electrical_net"] else pad["net"],
                               process=pad["process"], fit=comp["fit"], paste_required=pad["paste"],
                               center_mm=[pad["x"], pad["y"]], copper_size_mm=[w, h], openings=openings)
    return ledger


def _mask_features(board, cam, windows, ink, findings):
    readings = {}
    holes = {d["expected"]: d for d in cam["drills"] if not d["plated"]}
    if set(holes) != {"J1.NP1", "J1.NP2"}:
        raise ValueError("没有两处定位孔的实导非金属化钻孔依据")
    for side in ("T", "B"):
        mask = [r for r in windows if r["side"] == side and r["kind"] == "mask"]
        for row in mask:
            if "locator" not in row:
                continue
            label = row["locator"]
            nominal = board["geometry_check"]["pad_measurements"][label]["native_mm"]
            x, y = nominal
            poly = row["poly"]
            drill = holes[label]
            radial = measure(row, drill)
            require_polygon = (radial["source"] == "G36_G01" and poly.geom_type == "Polygon"
                               and not poly.interiors and len(poly.exterior.coords) == 513)
            error = None
            if require_polygon:
                # The original vertex list runs counterclockwise, while this CAM writer
                # emits the ring clockwise. Only the original two coordinate roundings
                # (7-place mil vectors) and the final metric plot half-step apply.
                error = max(max(abs(a-x-.34*cos(i*tau/512)), abs(b-y+.34*sin(i*tau/512)))
                            for i, (a, b) in enumerate(poly.exterior.coords[:-1]))
            record = dict(uid=label, face=side, op=row["op"], max_axis_error_mm=error,
                          bounds_mm=poly.bounds, line=row["line"], expected_sides=512)
            center = sh.Point(drill["xy"])
            segment = sh.shortest_line(center, poly.boundary)
            radius = segment.length if poly.covers(center) else -segment.length
            x0, y0, x1, y1 = poly.bounds
            record.update(center_mm=drill["xy"], hole_diameter_mm=drill["d"],
                          diameter_bounds_mm=[x1-x0, y1-y0], mesh_mm=radius-drill["d"]/2, **radial,
                          vertices=len(poly.exterior.coords)-1 if poly.geom_type == "Polygon" else None)
            # These references explain the discrepancy. Neither replaces the plot.
            record.update(nominal_circle_mm=.04, nominal_shortfall_nm=-1e6*radial["margin_mm"],
                          ideal_512_sag_nm=1e6*.34*(1-cos(pi/512)))
            if radial["below_limit"]:
                findings.append(dict(code="WP_MASK_RADIAL", **record,
                                     message="实导定位孔阻焊最小径向扩量不足 0.04 mm，保留工艺受阻。",
                                     unverified="按孔心、刀径及开口原语核对，未计制造补偿与公差。"))
            readings[label + ":" + side] = record
            if error is None or error > _HALF + 2*.0254*5e-8:
                findings.append(dict(code="WP_MASK_LOCATOR", message="定位孔双面阻焊实际轮廓不符", **record))
        web = min((r["poly"].distance(q["poly"]) for i, r in enumerate(mask) for q in mask[:i]),
                  default=None)
        stroke = sh.union_all([r["poly"] for r in ink[side]])
        gap = min((r["poly"].distance(stroke) for r in mask), default=None) if not stroke.is_empty else None
        readings[side] = dict(min_web_mm=web, min_silk_gap_mm=gap)
        if web is not None and web < .08-1e-12:
            findings.append(dict(code="WP_MASK_WEB", message="阻焊坝小于 0.08 mm", face=side, actual_mm=web))
        if gap is not None and gap < .20-1e-12:
            findings.append(dict(code="WP_SILK_GAP", message="丝印至阻焊不足 0.20 mm", face=side, actual_mm=gap))
    return readings


def screen(ctx, windows, ink):
    findings = []
    ledger = _pads(ctx["board"], windows, findings)
    marks = _silk(ctx["spec"]["revision"], ink, findings)
    masks = _mask_features(ctx["board"], ctx["cam"], windows, ink, findings)
    radial = [r for r in masks.values() if "actual_mm" in r]
    return dict(status="fail" if findings else "pass", findings=findings,
                summary=dict(physical_contacts=len(ledger), silk_marks=len(marks), wp_errors=len(findings),
                             locator_mask_below=sum(r["below_limit"] for r in radial),
                             min_locator_mask_radial_mm=min((r["actual_mm"] for r in radial), default=None)),
                pads=ledger, marks=marks, masks=masks,
                scope="印刷图元按实际轮廓、包络、盘位与网逐项核对。文字仅验字框与原生内容，未作字形识读。")
