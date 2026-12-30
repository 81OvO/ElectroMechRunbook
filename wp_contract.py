"""Independent requirements for the WP exercise. Coordinates use top view, mm, +Y up.

The readback, proof, plan and CAM are observations, never sources for these expectations.
WU deliberately has the same acceptance conditions as WD, including seven forbidden windows.
"""
from __future__ import annotations


PARENTS = {"WP": None, "WPT": "WP", "WM": "WPT", "WD": "WM", "WU": "WM"}
AUX = frozenset(("Q2", "R8", "C7"))
TRIM = frozenset(("S1", "D3", "D4"))
LOCKED = TRIM | {"J1"}
DRILLS = {
    "J1.NP1": (10.11, 5.79, .6, .6), "J1.NP2": (15.89, 5.79, .6, .6),
    "J1.SH1": (8.675, 6.29, .6, 1.7), "J1.SH2": (17.325, 6.29, .6, 1.7),
    "J1.SH3": (8.675, 2.11, .6, 1.4), "J1.SH4": (17.325, 2.11, .6, 1.4),
}


def _dx(case, ref):
    if case not in PARENTS:
        raise ValueError("未知的 WP 板族状态")
    if case in ("WP", "WPT") and ref == "J2":
        return -2.54
    return -.25 if case == "WP" and ref in TRIM else 0.


def _box(case, ref, box):
    x0, y0, x1, y1 = box
    dx = _dx(case, ref)
    return [round(x0+dx, 6), y0, round(x1+dx, 6), y1]


def placements(case):
    """Full population, including retained DNP positions and the bare J2 array."""
    result = {}
    for ref, sku, mpn, x, y, angle, *box in _PARTS:
        if case in ("WP", "WPT") and ref in AUX:
            continue
        fit = ref != "J2" and not (case in ("WD", "WU") and ref in AUX)
        result[ref] = dict(sku=sku, mpn=mpn, fit=fit, pose=[round(x+_dx(case, ref), 6), y, angle],
                           body_mm=_box(case, ref, box))
    return result


def bom(case):
    return {ref: part["mpn"] for ref, part in placements(case).items() if part["fit"]}


def pads(case):
    """One row per *physical* copper land. Isolated pins never share a fictitious net."""
    parts = placements(case)
    result = {}
    for key, net, shape, process, x, y, w, h in _PADS:
        ref, pin = key.split(".")
        if ref not in parts:
            continue
        if key == "U1.8" and case in ("WP", "WPT"):
            net = ""
        isolation = "" if net else ("OPEN/" if key == "U2.3" else "NC/") + key
        paste = parts[ref]["fit"] and process == "TOP"
        result[key] = dict(net=net, isolation=isolation, center_mm=[round(x+_dx(case, ref), 6), y],
                           size_mm=[w, h], shape=shape, process=process, paste=paste)
    return result


def marks(case):
    parts = placements(case)
    return {key: dict(ref=ref, label=label, shape=shape, guard=guard, box_mm=_box(case, ref, box))
            for key, ref, label, shape, guard, *box in _MARKS if ref in parts or ref == "-"}


# Frozen exercise data in mm. Each group is based on the full, two-channel board.
TABLE_DIGESTS = {
    "pads.csv": "c8dc19f3221348b767ed07433496c0103f7f142b837252b99844524cbd03ee35",
    "placements.csv": "85b4e02ef198c66cbfc2f2ca26999c85865ef83fa41daaa3c90705c4910b90ef",
    "changes.csv": "ee998fc9150f40a45489f2b26787a3984a3ac2293370c416877717ce7aa24264",
    "drills.csv": "7dfefaa7b80f4479086ed34f0cc75b650bf01e874c8930202fe9f45ef9064d93",
    "silk.csv": "f1999e20984160222be4a1965b36f333c211975c06805bb6306a8efabdbb611f",
}
_PARTS = (
    ('U1', 'C7021404', 'STM32C011F6P6TR', 30.0, 18.85, 0, 26.7, 15.4, 33.3, 22.3),
    ('J1', 'C165948', 'TYPE-C-31-M-12', 13.0, 5.79, 0, 8.4, -0.75, 17.6, 7.75),
    ('J2', '-', '-', 31.54, 30.0, 0, 30.74, 29.2, 42.5, 30.8),
    ('F1', 'C151167', '1812L020PR', 20.8, 10.0, 0, 18.4, 8.25, 23.2, 11.75),
    ('D1', 'C223993', 'SMAJ6.0A', 22.9, 4.05, 270, 21.5, 1.4, 24.3, 6.7),
    ('D2', 'C49338', 'PESD5V0S2BT,215', 13.0, 9.75, 0, 11.5, 8.5, 14.5, 11.0),
    ('U2', 'C89347', 'TPS70933DBVR', 22.55, 16.1, 270, 21.05, 14.325, 24.05, 17.875),
    ('R1', 'C105580', 'RC0603FR-075K1L', 10.0, 10.0, 90, 9.55, 9.15, 10.45, 10.85),
    ('R2', 'C105580', 'RC0603FR-075K1L', 16.0, 10.0, 90, 15.55, 9.15, 16.45, 10.85),
    ('R3', 'C22548', 'RC0603FR-071KL', 35.3, 8.7, 270, 34.85, 7.85, 35.75, 9.55),
    ('R4', 'C22548', 'RC0603FR-071KL', 39.3, 8.7, 270, 38.85, 7.85, 39.75, 9.55),
    ('D3', 'C2286', 'KT-0603R', 36.0, 6.0, 0, 35.15, 5.55, 36.85, 6.45),
    ('D4', 'C2289', 'KT-0603YG', 40.0, 6.0, 0, 39.15, 5.55, 40.85, 6.45),
    ('S1', 'C318884', 'TS-1187A-B-A-B', 46.0, 11.0, 0, 42.6, 8.4, 49.4, 13.6),
    ('C1', 'C28234', 'CL21B225KOFNNNE', 19.15, 16.0, 270, 18.475, 14.95, 19.825, 17.05),
    ('C2', 'C98195', 'CL21B475KAFNNNE', 22.25, 19.35, 180, 21.2, 18.675, 23.3, 20.025),
    ('C3', 'C14663', 'CC0603KRX7R9BB104', 25.25, 19.0, 270, 24.8, 18.15, 25.7, 19.85),
    ('C4', 'C14663', 'CC0603KRX7R9BB104', 25.4, 16.0, 270, 24.95, 15.15, 25.85, 16.85),
    ('Q1', 'C94098', 'TEMT6000X01', 7.0, 26.0, 0, 4.9, 24.9, 9.1, 27.1),
    ('R5', 'C99782', 'RC0603FR-074K7L', 10.85, 23.0, 270, 10.4, 22.15, 11.3, 23.85),
    ('C5', 'C14663', 'CC0603KRX7R9BB104', 25.25, 13.1, 180, 24.4, 12.65, 26.1, 13.55),
    ('Q2', 'C94098', 'TEMT6000X01', 51.0, 26.0, 0, 48.9, 24.9, 53.1, 27.1),
    ('R8', 'C99782', 'RC0603FR-074K7L', 54.7, 22.5, 270, 54.25, 21.65, 55.15, 23.35),
    ('C7', 'C14663', 'CC0603KRX7R9BB104', 28.7, 13.1, 0, 27.85, 12.65, 29.55, 13.55),
)
_PADS = (
    ('U1.1', '', 'rect', 'TOP', 27.125, 21.775, 1.35, 0.4),
    ('U1.2', '', 'rect', 'TOP', 27.125, 21.125, 1.35, 0.4),
    ('U1.3', '', 'rect', 'TOP', 27.125, 20.475, 1.35, 0.4),
    ('U1.4', 'V33', 'rect', 'TOP', 27.125, 19.825, 1.35, 0.4),
    ('U1.5', 'GND', 'rect', 'TOP', 27.125, 19.175, 1.35, 0.4),
    ('U1.6', 'NRST', 'rect', 'TOP', 27.125, 18.525, 1.35, 0.4),
    ('U1.7', 'PRI', 'rect', 'TOP', 27.125, 17.875, 1.35, 0.4),
    ('U1.8', 'AUX', 'rect', 'TOP', 27.125, 17.225, 1.35, 0.4),
    ('U1.9', 'RED_K', 'rect', 'TOP', 27.125, 16.575, 1.35, 0.4),
    ('U1.10', 'GREEN_K', 'rect', 'TOP', 27.125, 15.925, 1.35, 0.4),
    ('U1.11', 'KEY_N', 'rect', 'TOP', 32.875, 15.925, 1.35, 0.4),
    ('U1.12', '', 'rect', 'TOP', 32.875, 16.575, 1.35, 0.4),
    ('U1.13', '', 'rect', 'TOP', 32.875, 17.225, 1.35, 0.4),
    ('U1.14', '', 'rect', 'TOP', 32.875, 17.875, 1.35, 0.4),
    ('U1.15', '', 'rect', 'TOP', 32.875, 18.525, 1.35, 0.4),
    ('U1.16', '', 'rect', 'TOP', 32.875, 19.175, 1.35, 0.4),
    ('U1.17', '', 'rect', 'TOP', 32.875, 19.825, 1.35, 0.4),
    ('U1.18', 'SWDIO', 'rect', 'TOP', 32.875, 20.475, 1.35, 0.4),
    ('U1.19', 'SWCLK', 'rect', 'TOP', 32.875, 21.125, 1.35, 0.4),
    ('U1.20', '', 'rect', 'TOP', 32.875, 21.775, 1.35, 0.4),
    ('J1.A1+B12', 'GND', 'rect', 'TOP', 9.8, 6.86, 0.6, 1.14),
    ('J1.A4+B9', 'VBUS', 'rect', 'TOP', 10.6, 6.86, 0.6, 1.14),
    ('J1.B8', '', 'rect', 'TOP', 11.25, 6.86, 0.3, 1.14),
    ('J1.A5', 'CC1', 'rect', 'TOP', 11.75, 6.86, 0.3, 1.14),
    ('J1.B7', '', 'rect', 'TOP', 12.25, 6.86, 0.3, 1.14),
    ('J1.A6', '', 'rect', 'TOP', 12.75, 6.86, 0.3, 1.14),
    ('J1.A7', '', 'rect', 'TOP', 13.25, 6.86, 0.3, 1.14),
    ('J1.B6', '', 'rect', 'TOP', 13.75, 6.86, 0.3, 1.14),
    ('J1.A8', '', 'rect', 'TOP', 14.25, 6.86, 0.3, 1.14),
    ('J1.B5', 'CC2', 'rect', 'TOP', 14.75, 6.86, 0.3, 1.14),
    ('J1.B4+A9', 'VBUS', 'rect', 'TOP', 15.4, 6.86, 0.6, 1.14),
    ('J1.B1+A12', 'GND', 'rect', 'TOP', 16.2, 6.86, 0.6, 1.14),
    ('J1.SH1', 'GND', 'oval', 'HAND', 8.675, 6.29, 0.9, 2.0),
    ('J1.SH2', 'GND', 'oval', 'HAND', 17.325, 6.29, 0.9, 2.0),
    ('J1.SH3', 'GND', 'oval', 'HAND', 8.675, 2.11, 0.9, 1.7),
    ('J1.SH4', 'GND', 'oval', 'HAND', 17.325, 2.11, 0.9, 1.7),
    ('J2.1', 'V33', 'circle', 'PROBE', 31.54, 30.0, 1.6, 1.6),
    ('J2.2', 'SWDIO', 'circle', 'PROBE', 34.08, 30.0, 1.6, 1.6),
    ('J2.3', 'GND', 'circle', 'PROBE', 36.62, 30.0, 1.6, 1.6),
    ('J2.4', 'SWCLK', 'circle', 'PROBE', 39.16, 30.0, 1.6, 1.6),
    ('J2.5', 'NRST', 'circle', 'PROBE', 41.7, 30.0, 1.6, 1.6),
    ('F1.1', 'VBUS', 'rect', 'TOP', 18.185, 10.0, 1.78, 3.15),
    ('F1.2', 'V5F', 'rect', 'TOP', 23.415, 10.0, 1.78, 3.15),
    ('D1.K', 'V5F', 'rect', 'TOP', 22.9, 6.25, 1.8, 2.1),
    ('D1.A', 'GND', 'rect', 'TOP', 22.9, 1.85, 1.8, 2.1),
    ('D2.1', 'CC1', 'rect', 'TOP', 12.05, 8.75, 0.6, 0.7),
    ('D2.2', 'CC2', 'rect', 'TOP', 13.95, 8.75, 0.6, 0.7),
    ('D2.3', 'GND', 'rect', 'TOP', 13.0, 10.75, 0.6, 0.7),
    ('U2.1', 'V5F', 'rect', 'TOP', 21.25, 17.05, 1.1, 0.6),
    ('U2.2', 'GND', 'rect', 'TOP', 21.25, 16.1, 1.1, 0.6),
    ('U2.3', '', 'rect', 'TOP', 21.25, 15.15, 1.1, 0.6),
    ('U2.4', '', 'rect', 'TOP', 23.85, 15.15, 1.1, 0.6),
    ('U2.5', 'V33', 'rect', 'TOP', 23.85, 17.05, 1.1, 0.6),
    ('R1.1', 'CC1', 'rect', 'TOP', 10.0, 9.2, 0.9, 0.9),
    ('R1.2', 'GND', 'rect', 'TOP', 10.0, 10.8, 0.9, 0.9),
    ('R2.1', 'CC2', 'rect', 'TOP', 16.0, 9.2, 0.9, 0.9),
    ('R2.2', 'GND', 'rect', 'TOP', 16.0, 10.8, 0.9, 0.9),
    ('R3.1', 'V33', 'rect', 'TOP', 35.3, 9.5, 0.9, 0.9),
    ('R3.2', 'RED_A', 'rect', 'TOP', 35.3, 7.9, 0.9, 0.9),
    ('R4.1', 'V33', 'rect', 'TOP', 39.3, 9.5, 0.9, 0.9),
    ('R4.2', 'GREEN_A', 'rect', 'TOP', 39.3, 7.9, 0.9, 0.9),
    ('D3.1', 'RED_A', 'rect', 'TOP', 35.3, 6.0, 0.7, 0.7),
    ('D3.2', 'RED_K', 'rect', 'TOP', 36.7, 6.0, 0.7, 0.7),
    ('D4.1', 'GREEN_A', 'rect', 'TOP', 39.3, 6.0, 0.7, 0.7),
    ('D4.2', 'GREEN_K', 'rect', 'TOP', 40.7, 6.0, 0.7, 0.7),
    ('S1.A', 'KEY_N', 'rect', 'TOP', 43.0, 12.875, 1.0, 0.75),
    ('S1.B', 'KEY_N', 'rect', 'TOP', 49.0, 12.875, 1.0, 0.75),
    ('S1.C', 'GND', 'rect', 'TOP', 43.0, 9.125, 1.0, 0.75),
    ('S1.D', 'GND', 'rect', 'TOP', 49.0, 9.125, 1.0, 0.75),
    ('C1.1', 'V5F', 'rect', 'TOP', 19.15, 17.225, 1.1, 1.45),
    ('C1.2', 'GND', 'rect', 'TOP', 19.15, 14.775, 1.1, 1.45),
    ('C2.1', 'V33', 'rect', 'TOP', 23.475, 19.35, 1.45, 1.1),
    ('C2.2', 'GND', 'rect', 'TOP', 21.025, 19.35, 1.45, 1.1),
    ('C3.1', 'V33', 'rect', 'TOP', 25.25, 19.8, 0.9, 0.9),
    ('C3.2', 'GND', 'rect', 'TOP', 25.25, 18.2, 0.9, 0.9),
    ('C4.1', 'NRST', 'rect', 'TOP', 25.4, 16.8, 0.9, 0.9),
    ('C4.2', 'GND', 'rect', 'TOP', 25.4, 15.2, 0.9, 0.9),
    ('Q1.E1', 'GND', 'rect', 'TOP', 5.225, 26.55, 1.1, 0.8),
    ('Q1.E2', 'GND', 'rect', 'TOP', 5.225, 25.45, 1.1, 0.8),
    ('Q1.C', 'PRI', 'rect', 'TOP', 8.775, 26.0, 1.1, 1.0),
    ('R5.1', 'V33', 'rect', 'TOP', 10.85, 23.8, 0.9, 0.9),
    ('R5.2', 'PRI', 'rect', 'TOP', 10.85, 22.2, 0.9, 0.9),
    ('C5.1', 'PRI', 'rect', 'TOP', 26.05, 13.1, 0.9, 0.9),
    ('C5.2', 'GND', 'rect', 'TOP', 24.45, 13.1, 0.9, 0.9),
    ('Q2.E1', 'GND', 'rect', 'TOP', 49.225, 26.55, 1.1, 0.8),
    ('Q2.E2', 'GND', 'rect', 'TOP', 49.225, 25.45, 1.1, 0.8),
    ('Q2.C', 'AUX', 'rect', 'TOP', 52.775, 26.0, 1.1, 1.0),
    ('R8.1', 'V33', 'rect', 'TOP', 54.7, 23.3, 0.9, 0.9),
    ('R8.2', 'AUX', 'rect', 'TOP', 54.7, 21.7, 0.9, 0.9),
    ('C7.1', 'AUX', 'rect', 'TOP', 27.9, 13.1, 0.9, 0.9),
    ('C7.2', 'GND', 'rect', 'TOP', 29.5, 13.1, 0.9, 0.9),
)
_MARKS = (
    ('ALIGN_BL', '-', '', 'CROSS', 'LOCK', 1.4, 1.4, 2.6, 2.6),
    ('ALIGN_BR', '-', '', 'CROSS', 'LOCK', 55.4, 1.4, 56.6, 2.6),
    ('ALIGN_TL', '-', '', 'CROSS', 'LOCK', 1.4, 31.4, 2.6, 32.6),
    ('TEXT_D3', 'D3', 'RED', 'TEXT', 'LOCK', 34.0, 3.2, 38.0, 4.6),
    ('TEXT_D4', 'D4', 'OK', 'TEXT', 'LOCK', 38.5, 3.2, 41.5, 4.6),
    ('TEXT_S1', 'S1', 'SET', 'TEXT', 'LOCK', 44.0, 5.3, 48.0, 6.7),
    ('POL_D3.2', 'D3', '', 'K_BAR', 'LOCK', 37.325, 5.4, 37.475, 6.6),
    ('POL_D4.2', 'D4', '', 'K_BAR', 'LOCK', 41.325, 5.4, 41.475, 6.6),
    ('POL_D1.K', 'D1', '', 'K_BAR', 'HOLD', 22.3, 7.575, 23.5, 7.725),
    ('POL_J1.A1+B12', 'J1', '', 'DOT', 'LOCK', 8.8, 8.11, 9.3, 8.61),
    ('POL_S1.A', 'S1', '', 'DOT', 'LOCK', 41.75, 12.625, 42.25, 13.125),
    ('POL_U1.1', 'U1', '', 'DOT', 'HOLD', 26.875, 22.525, 27.375, 23.025),
    ('POL_U2.1', 'U2', '', 'DOT', 'HOLD', 20.25, 17.8, 20.75, 18.3),
    ('POL_D2.1', 'D2', '', 'DOT', 'HOLD', 10.8, 8.5, 11.3, 9.0),
    ('POL_Q1.E1', 'Q1', '', 'DOT', 'HOLD', 4.975, 27.3, 5.475, 27.8),
    ('POL_Q2.E1', 'Q2', '', 'DOT', 'HOLD', 48.975, 27.3, 49.475, 27.8),
    ('J2_PIN1', 'J2', '1', 'TEXT', 'GROUP_MOVE', 30.94, 31.4, 32.14, 32.8),
    ('J2_ARROW', 'J2', '', 'RIGHT_ARROW', 'GROUP_MOVE', 32.54, 31.7, 40.7, 32.5),
    ('J2_PIN5', 'J2', '5', 'TEXT', 'GROUP_MOVE', 41.1, 31.4, 42.3, 32.8),
)
