"""Two-layer, rectangular land-v1 outline and drill web checks, dimensions in mm."""
import shapely as sh


def _ring(aperture, axis, radius):
    """Exact centered-axis model for the supported rectangular and oval flashes.

    For a capsule, both endpoints must be inside the offset of its centre line.
    The point-to-segment distance is convex along the drill axis.
    """
    left, bottom, right, top = aperture["geom"].bounds
    if aperture["shape"] == "rect":
        a, b, u, v = axis.bounds
        return min(a-left, b-bottom, right-u, top-v)-radius
    if aperture["shape"] != "oval":
        return None
    outer = min(right-left, top-bottom)/2
    center = sh.LineString(((left+outer, bottom+outer), (right-outer, top-outer)))
    return outer-radius-max(center.distance(sh.Point(p)) for p in axis.coords)


def margins(board, art, findings):
    rules = board["rules"]
    x0, y0, x1, y1 = sh.Polygon(board["outline"]).bounds
    rows, violations, drilled = [], [], []
    stats = dict(slots=0, locators=0)
    worklight = board.get("geometry_check", {}).get("worklight")
    # Only the four nominated top copper lands qualify for 0.20 mm.
    # A nearby route or pour on the same net still needs 0.25 mm.
    local = {"J1.NP1": {"J1.A1+B12", "J1.A4+B9"},
             "J1.NP2": {"J1.B1+A12", "J1.B4+A9"}}

    def measure(kind, actual, rule, **ids):
        entry = dict(**ids, kind=kind, actual_mm=actual, rule_mm=rule, margin_mm=actual-rule)
        rows.append(entry)
        if actual < rule - 1e-11:
            violations.append(entry)
            findings.append(dict(code="MECHANICAL_" + kind.upper(),
                                 message="制造文件内板边、孔间或定位孔至铜的间距小于设计限值", **entry))

    def edge_gap(geometry):
        left, bottom, right, top = geometry.bounds
        return min(left-x0, bottom-y0, x1-right, y1-top)

    # Pre-drill artwork catches copper that would be completely cut away.
    # The minimum to a rectangular edge depends only on the four extrema.
    copper = [item["geom"] for item in art["items"]]
    tree = sh.STRtree(copper)
    flashes = {}
    for item in art["items"]:
        if item["kind"] == "pad":
            flashes.setdefault(item["id"], []).append(item)
        gap = edge_gap(item["geom"])
        measure("copper_edge", gap, rules["edge"], layer=item["layer"], uid=item["id"])

    for drill in art["drills"]:
        a, b, r = drill["a"], drill["b"], drill["d"]/2
        axis = sh.Point(a) if a == b else sh.LineString((a, b))
        uid = drill["expected"]
        gap = edge_gap(axis)
        measure("hole_edge", gap-r, rules["edge"], uid=uid)
        for other, radius, name in drilled:
            measure("hole_gap", axis.distance(other)-r-radius, rules["hole_gap"], uid=uid, other=name)
        drilled.append((axis, r, uid))
        if worklight:
            nearest = None
            for feature in art["items"]:
                if drill["plated"] and feature["net"] == drill["net"]:
                    continue
                distance = axis.distance(feature["geom"])-r
                pair = feature["kind"] == "pad" and feature["layer"] == 1 and feature["id"] in local.get(uid, ())
                if pair:
                    measure("locator_exception", distance, .20, uid=uid, other=feature["id"], layer=1)
                elif nearest is None or distance < nearest[0]:
                    nearest = distance, feature
            if nearest is not None:
                distance, feature = nearest
                measure("hole_foreign_copper", distance, .25, uid=uid, other=feature["id"],
                        layer=feature["layer"])
        if not drill["plated"]:
            stats["locators"] += 1
            if worklight:
                # The native Slot Region to Track rule is distinct from the
                # nominal, tightly scoped exceptions for four J1 copper pads.
                for track in art["tracks"]:
                    line = sh.LineString([track["a"], track["b"]])
                    gap = line.distance(axis) - r - track["w"]/2
                    i = track["i"]
                    native_id = board["tracks"][i]["native_id"] if i is not None else None
                    measure("slot_track", gap, rules["slot_track"], uid=uid,
                            other=track["model_id"], layer=track["layer"], net=track["net"],
                            native_id=native_id, raw_index=track["id"])
            if copper:
                j = tree.nearest(axis)
                feature = art["items"][j]
                measure("npth_copper", axis.distance(copper[j])-r, rules["npth_gap"],
                        uid=uid, other=feature["id"], layer=feature["layer"])
        elif a != b:
            stats["slots"] += 1
            for flash in flashes.get(uid, []):
                ring = _ring(flash, axis, r)
                # Missing/unsupported flashes already fail decode and topology.
                if ring is not None:
                    measure("slot_annular", ring, rules["annular"], uid=uid, layer=flash["layer"])
    extra = ("locator_exception", "hole_foreign_copper", "slot_track") if worklight else ()
    for name in ("copper_edge", "hole_edge", "hole_gap", "npth_copper", "slot_annular", *extra):
        stats[f"min_{name}_mm"] = min((e["actual_mm"] for e in rows if e["kind"] == name),
                                     default=None)
    stats["mechanical_violations"] = len(violations)
    return dict(summary=stats, drills=art["drills"], measurements=rows, violations=violations,
                basis="GKO 直角板框中心线、实际正片铜与钻轴全段。孔径按刀径，未计加工或套准公差。")


def worklight_risks(board, report):
    """Separate as-plotted slot geometry from disk quantization and process capability."""
    source = board["geometry_check"]["pad_measurements"]
    data = {k: dict(ring_mm=v["disk_annular_mm"], margin_mm=v["disk_annular_margin_mm"])
            for k, v in source.items() if "disk_annular_mm" in v}
    if set(data) != {f"J1.SH{i}" for i in range(1, 5)}:
        raise ValueError("缺少四个槽盘的原生环宽读数")
    minimum = min(v["ring_mm"] for v in data.values())
    floor = board["rules"]["annular"]
    summary = report["summary"]
    disk_gap = minimum - floor
    npth_gap = summary["min_npth_copper_mm"] - board["rules"]["npth_gap"]
    summary.update(min_disk_annular_mm=minimum, min_disk_annular_margin_mm=disk_gap,
                   min_npth_copper_margin_mm=npth_gap)
    report["mechanical"]["disk_slots"] = data
    if (summary["clearance_below"] or summary["near_overlaps"] or summary["unreached_fills"]
            or summary["anonymous_copper"]):
        report["status"] = "fail"
        report["findings"].append(dict(code="WP_COPPER", message="工作灯存在间距不足、近重叠、悬空或未归网实铜",
                                       below=summary["clearance_below"], near=summary["near_overlaps"],
                                       missing=summary["unreached_fills"], unassigned=summary["anonymous_copper"]))
    # One half-step on each of the two 7-place native dimensions, divided by two.
    resolution = .0254 * 5e-8
    if disk_gap < -resolution-1e-12:
        report["status"] = "fail"
    if report["status"] == "pass":
        report["status"] = "warn"
    report["findings"].append(dict(
        code="WP_J1_PROCESS", severity="fail" if disk_gap < -resolution-1e-12 else "warn",
        message="J1 原生最小槽环与实导环宽分别留值。定位孔邻铜和槽环余量极窄，未证加工公差。",
        disk_min_mm=minimum, disk_margin_mm=disk_gap, dimensional_half_step_mm=resolution,
        plotted_min_mm=summary["min_slot_annular_mm"], nominal_min_mm=floor,
        npth_min_mm=summary["min_npth_copper_mm"], npth_margin_mm=npth_gap,
        unverified="原生量化负差不能折算成正余量。镀层、钻偏、孔套准和供应商承认图仍须复核。"))
