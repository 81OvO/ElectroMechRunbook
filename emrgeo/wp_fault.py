"""In-memory wrong-pad stencil challenge on a verified WD capture. No file edits."""
from __future__ import annotations

import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from zipfile import BadZipFile, ZipFile

from wp_contract import pads
from .evidence import require

_GTP = "Gerber_TopPasteMaskLayer.GTP"


def _flash(row):
    return "G01X{}Y{}D03*".format(*(round(v * 100000) for v in row["center_mm"]))


def _replace(raw, *, translate_only=False):
    """Either translate F1.1 unchanged, or replace it with a correctly sized Q2.E2 window."""
    intent = pads("WD")
    first, source, target = [intent[k] for k in ("F1.1", "Q1.E2", "Q2.E2")]
    require(source["size_mm"] == target["size_mm"] and source["shape"] == target["shape"]
            and not target["paste"] and first["paste"] and source["paste"], "换窗意图不明确")
    remove, seed, add = map(_flash, (first, source, target))
    lines = raw.splitlines(keepends=True)
    commands = [line.strip() for line in lines]
    require(commands.count(remove) == commands.count(seed) == 1 and add not in commands,
            "WD 顶膏缺少唯一的 F1.1 或 Q1.E2，或 Q2.E2 已有窗")
    tool, used, modified = None, {}, []
    for command, line in zip(commands, lines):
        selected = re.fullmatch(r"(?:G54)?D(\d+)\*", command)
        if selected:
            tool = selected[1]
        if command in (seed, remove):
            require(tool, "闪孔未选光圈")
            used[command] = tool
        if translate_only:
            modified.append(line.replace(remove, add) if command == remove else line)
        else:
            if command != remove:
                modified.append(line)
            if command == seed:
                modified.append(line.replace(seed, add))
    changes = dict(removed=dict(pad="F1.1", tool=used[remove], command=remove,
                                 center_mm=first["center_mm"], size_mm=first["size_mm"]),
                   added=dict(pad="Q2.E2", tool=used[remove if translate_only else seed], command=add,
                              center_mm=target["center_mm"],
                              size_mm=(first if translate_only else target)["size_mm"],
                              aperture_source="F1.1" if translate_only else "Q1.E2"))
    return "".join(modified), changes


def _overlaps(windows, lands):
    import shapely as sh
    from .assembly.util import positive_area

    shifted, = [w for w in windows if w["pads"] == ["Q2.E2"]]
    image = shifted["poly"]
    touched, overlaps = [], []
    for p in lands[1]:
        part = image.intersection(p.copper)
        if positive_area(part):
            touched.append(dict(pad=p.uid, area_mm2=part.area, state=p.state))
    for other in windows:
        if other is shifted:
            continue
        region = image.intersection(other["poly"])
        if positive_area(region):
            overlaps.append(dict(window=other["id"], pads=other["pads"], area_mm2=region.area))
    merged = sh.union_all([w["poly"] for w in windows])
    return dict(merged_regions=int(sh.get_num_geometries(merged)), overlapping_windows=overlaps,
                touched_pads=sorted(row["pad"] for row in touched), contact_areas=touched,
                shifted_window=shifted["id"], shifted_bounds_mm=image.bounds)


def exchange(path, *, translate_only=False):
    from .review import _run
    from .assembly import artwork, inventory

    original, ctx = _run(Path(path), True)
    assembly = original["stages"]["assembly"]
    if not (original["revision"] == "WD" and original["complete"] and not original.get("synthetic")
            and original["stages"]["intake"]["status"] == "pass"
            and original["stages"]["metal"]["status"] in ("pass", "warn")
            and original["stages"]["signals"]["status"] == "pass"
            and assembly["summary"].get("paste_windows") == assembly["summary"].get("paste_expected") == 75
            and assembly.get("inventory", {}).get("status") == "pass"
            and all(f["code"] in {"WP_MASK_RADIAL", "WP_J1_PROCESS"} for f in original["issues"])):
        return dict(status="error", release=False, synthetic=False, source_case=original["revision"],
                    source_status=original["status"], source_issues=original["issues"],
                    error="需同版且顶膏完整的原生 WD 输入。未注错，源件问题逐项保留。")
    archive = Path(ctx["archive"])
    original_bytes = archive.read_bytes()
    digest = sha256(original_bytes).hexdigest()
    require(digest == ctx["archive_sha256"], "注错前制造包发生变化")
    with ZipFile(BytesIO(original_bytes)) as files:
        source = files.read(_GTP)
    revised, changes = _replace(source.decode("utf-8-sig"), translate_only=translate_only)
    operations, _ = artwork._parse(revised, "TOP_PASTE_MASK")
    windows = [dict(row, id=f"paste:T:{i}", kind="paste", side="T", layer=1)
               for i, row in enumerate(operations)]
    lands, states = inventory.catalog(ctx["board"], ctx["profile"]["assembly"])
    # Only this one film is under synthetic test. Keep all frozen top-paste
    # demands. Use original, unmodified masks and bottom openings.
    actual, _ = artwork.read(BytesIO(original_bytes), 2, {1})
    unchanged = [w for w in actual if not (w["kind"] == "paste" and w["side"] == "T")]
    result = inventory.assign(unchanged + windows, lands, states)
    require(sha256(archive.read_bytes()).hexdigest() == digest, "注错后原始制造包发生变化")
    missed = sorted(row["uid"] for row in result["mismatches"] if row["reason"] == "count"
                    and row["kind"] == "paste" and row["observed"] == 0)
    excess = sorted(row["pad"] for row in result["dnp_paste"])
    return dict(synthetic=True, release=False, status=result["status"], source_case="WD",
                source_status=original["status"], source_issues=original["issues"],
                mode="translate-only" if translate_only else "replace",
                scope="仅在内存注错并逐窗核验。原件未改，故障图形不代表原生工程或再次实导。",
                original_proof_sha256=original["proof_sha256"], archive_sha256=digest,
                source_paste_sha256=sha256(source).hexdigest(),
                synthetic_paste_sha256=sha256(revised.encode("utf-8")).hexdigest(),
                source_windows=assembly["summary"]["paste_windows"], synthetic_windows=len(windows),
                original_d03=sum(w["kind"] == "paste" and w["side"] == "T" and
                                 w["op"] == "flash" for w in actual),
                synthetic_d03=sum(w["op"] == "flash" for w in windows),
                changes=changes, **_overlaps(windows, lands),
                missing=missed, unexpected=excess, mismatches=result["mismatches"],
                dnp_paste=result["dnp_paste"], findings=result["findings"])


def main(argv=None):
    parser = argparse.ArgumentParser(description="从 WD 实导在内存撤 F1.1、加 Q2.E2 同规格膏窗，复测逐盘拒绝。")
    parser.add_argument("inspect", type=Path)
    parser.add_argument("--translate-only", action="store_true", help="保留 F1.1 原光圈，仅将中心移至 Q2.E2")
    args = parser.parse_args(argv)
    try:
        result = exchange(args.inspect, translate_only=args.translate_only)
    except (ValueError, ImportError, TypeError, KeyError, OSError, IndexError, BadZipFile, RuntimeError) as exc:
        print(json.dumps(dict(status="error", synthetic=True, release=False, error=str(exc)), ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
    return {"fail": 1, "pass": 0}.get(result["status"], 2)


if __name__ == "__main__":
    raise SystemExit(main())
