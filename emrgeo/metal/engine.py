"""Calculate connectivity and spacing from one snapshot of the manufacturing ZIP."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile

from shapely.errors import GEOSException

from . import decode, image, joins, precision, topology


def run(ctx):
    """Replace CAM on every complete analysis, including those with findings."""
    ctx.pop("cam", None)
    try:
        return _measure(ctx)
    except (OSError, ArithmeticError, KeyError, TypeError, AttributeError, IndexError,
            BadZipFile, RuntimeError, GEOSException) as exc:
        raise ValueError(f"metal: input or geometry error ({type(exc).__name__}) {exc}") from exc


def _measure(ctx):
    board = ctx["board"]
    if board.get("units") != "mm":
        raise ValueError("metal: expected millimetre inputs")
    profile = ctx.get("profile", {}).get("metal", {})
    ties = joins.intent(board, profile)
    snapshot = Path(ctx["archive"]).read_bytes()
    digest = sha256(snapshot).hexdigest()
    if "archive_sha256" in ctx and ctx["archive_sha256"] != digest:
        raise ValueError("metal: archive changed after intake")
    art = decode.parse(BytesIO(snapshot), board)
    failures = list(art["issues"])
    images, tools, layers = image.images_from_art(board["layers"], art, failures)
    pieces, report = topology.inspect(board, images, tools, art["drills"], ties, failures,
                                      art["tracks"])
    geometry = precision.run(ctx, art["tracks"], pieces, ties, art["flashes"])
    report["summary"].update(geometry.pop("summary"))
    report["summary"].update(mode="raw", raw_tracks=art["stats"]["raw_tracks"],
                             image_errors=len(art["issues"]))
    status = geometry.pop("status")
    report.update(status="fail" if failures else status, release=False,
                  findings=failures + geometry.pop("findings"),
                  binding={"archive_sha256": digest}, artwork=art["stats"], layers=layers,
                  scope="扣钻后名义几何检查，未验证孔铜、蚀刻、装配和实物性能。")
    report.update(geometry)
    if board.get("geometry_check", {}).get("geometry") == "land-v1":
        from .mechanical import margins

        report["mechanical"] = margins(board, art, report["findings"])
        report["summary"].update(report["mechanical"]["summary"])
        if report["mechanical"]["violations"]:
            report["status"] = "fail"
        if board["geometry_check"].get("worklight"):
            from .mechanical import worklight_risks
            worklight_risks(board, report)
    report["ambiguous_or_unassigned"] = [
        dict(id=p["id"], layer=p["layer"], root=p["root"],
             bounds_mm=list(p["geom"].bounds), area_mm2=p["geom"].area)
        for p in pieces if not p["net"]]
    fills, unassigned = [], []
    for piece in pieces:
        dest = fills if piece["net"] else unassigned
        dest.append(image.as_fill(piece))
    ctx["cam"] = dict(id=board.get("id"), layers=board["layers"], units="mm",
                      post_drill=True, named_only=True, additional_model_copper=False,
                      plates_inferred_from_board=False, archive_sha256=digest,
                      board_sha256=ctx.get("board_sha256"), mode="raw",
                      fills=fills, unassigned_fills=unassigned,
                      drills=art["drills"], ties=ties, opens=report["opens"],
                      physical_shorts=report["shorts"])
    return report
