"""Offline assembly checks. The caller owns signature validation and metal extraction."""
from __future__ import annotations

from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile

from shapely.errors import GEOSException

from . import artwork, exposure, geometry, inventory


def _merge(**parts):
    rank = {"pass": 0, "warn": 1, "unknown": 2, "fail": 3}
    status = max((p["status"] for p in parts.values()), key=rank.__getitem__)
    summary, findings, details = {}, [], {}
    for name, part in parts.items():
        for key, value in part["summary"].items():
            if key in summary and summary[key] != value:
                raise ValueError(f"工艺检查指标冲突 {key}")
            summary[key] = value
        findings.extend(part["findings"])
        details[name] = {k: v for k, v in part.items() if k not in ("summary", "findings")}
    return dict(status=status, summary=summary, findings=findings, **details, release=False,
                basis="同版阻焊、膏层、丝印 Gerber 原语与设计、扣钻实铜和钻图的离线几何筛查",
                unverified="阻焊对位、塞孔填孔、钢网删窗与厚度、印刷和回流、丝印裁切、首件与焊接强度均未证实。")


def run(ctx: dict) -> dict:
    """Screen openings and actual ink after the intake and metal stages. Read only."""
    try:
        cam, board = ctx["cam"], ctx["board"]
        if (cam.get("post_drill") is not True or cam.get("additional_model_copper")
                or cam.get("plates_inferred_from_board") or cam.get("mode", "raw") != "raw"):
            raise ValueError("需要同版原始制造包扣钻实铜，拒绝预缓存、名义铜或推定孔")
        if cam.get("id") and cam["id"] != board.get("id"):
            raise ValueError("扣钻数据和设计标识不一致")
        layers = board["layers"]
        if type(layers) is not int or layers < 2 or cam.get("layers") != layers:
            raise ValueError("设计与扣钻铜层数不一致或无效")
        if cam.get("units") != "mm" or board.get("units") != "mm":
            raise ValueError("仅接受毫米制上下文")
        archive = ctx["archive"]
        snapshot = archive.getvalue() if hasattr(archive, "getvalue") else Path(archive).read_bytes()
        digest = sha256(snapshot).hexdigest()
        if cam.get("archive_sha256") != digest or ctx.get("archive_sha256", digest) != digest:
            raise ValueError("开窗与丝印制造包和输入或扣钻数据的归档摘要不一致")
        lands, states = inventory.catalog(board, ctx.get("profile", {}).get("assembly", {}))
        demand = {layer for layer, pads in lands.items() if any("paste" in p.demand for p in pads)}
        windows, ink = artwork.read(BytesIO(snapshot), layers, demand)
        parts = dict(inventory=inventory.assign(windows, lands, states),
                     geometry=geometry.screen(ctx, windows),
                     silk=artwork.screen(windows, ink, board.get("silk", [])),
                     exposure=exposure.screen(ctx, windows))
        if board.get("geometry_check", {}).get("worklight"):
            from ..wp_assembly import screen
            parts["worklight"] = screen(ctx, windows, ink)
        report = _merge(**parts)
        report["archive_sha256"] = digest
        return report
    except (KeyError, TypeError, AttributeError, IndexError, OSError, BadZipFile,
            ArithmeticError, GEOSException, ValueError, RuntimeError) as exc:
        raise ValueError(f"开窗与装配输入或计算异常 ({type(exc).__name__}) {exc}") from exc
