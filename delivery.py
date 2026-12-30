"""给一份已核价的 plan-v2 追加单次返工情景和逐件签收对账。"""

from decimal import Context, Decimal, ROUND_DOWN, ROUND_HALF_UP
from fractions import Fraction
from hashlib import sha256
import json

from cost import _fields, _label, _number


BP = 10_000
MAX_START = 10_000
MAX_FEN = 10**18
CHARGES = ("test_fen", "repair_fen", "retest_fen")


def input_digest(plan):
    """完整计划的规范 JSON 摘要，错误诊断中也能标识含孤立代理码点的非法文本。"""
    encoded = json.dumps(plan, ensure_ascii=False, allow_nan=False, sort_keys=True,
                         separators=(",", ":")).encode("utf-8", errors="backslashreplace")
    return sha256(encoded).hexdigest()


def _bounded(value, name, maximum, minimum=0):
    if _number(value, name, minimum) > maximum:
        raise ValueError(f"{name} 超过上限 {maximum}")
    return value


def _issue(issues, code, path, message):
    issues.append({"code": code, "path": path, "message": message})


def _decimal(value, probability=False):
    # 判据全部在转成显示文本前按分数比较。概率向下截取，不能把极高概率写成 1。
    if value is None:
        return None
    rounding = ROUND_DOWN if probability else ROUND_HALF_UP
    ctx = Context(prec=32, rounding=rounding)
    return str(ctx.divide(Decimal(value.numerator), Decimal(value.denominator)))


def _averages(total, qualified, delivered):
    result = {}
    for key, count in (("qualified", qualified), ("delivery", delivered)):
        ratio = Fraction(total) / count if total is not None and count else None
        result[f"fen_per_{key}"] = _decimal(ratio)
        result[f"rounded_fen_per_{key}"] = (
            (2 * ratio.numerator + ratio.denominator) // (2 * ratio.denominator)
            if ratio is not None else None
        )
    return result


def _binomial(n, due, p):
    """精确返回 P(K≥due) 和 E[min(K,due)]，只递推项数较少的一尾。"""
    if p == 0 or p == 1:
        return p, due * p
    # 每项共用分母 b^n。下尾按合格数 k < due 累加缺口，
    # 上尾改按不合格数 k ≤ n-due 累加超额，避免把全分布存入内存。
    lower = due <= n - due + 1
    limit = due - 1 if lower else n - due
    rate = p if lower else 1 - p
    a, b = rate.numerator, rate.denominator
    scale, weight = b**n, (b - a)**n
    mass = moment = 0
    for k in range(limit + 1):
        mass += weight
        moment += k * weight
        if k < limit:
            weight = weight * (n - k) * a // ((k + 1) * (b - a))
    if lower:
        return Fraction(scale - mass, scale), due - Fraction(due * mass - moment, scale)
    return Fraction(mass, scale), n * p - Fraction((n - due) * mass - moment, scale)


def _total(fees, repairs):
    if None in fees.values():
        return None
    return (fees["pretest_fen"] + fees["pcb_fen"] + fees["start"] * fees["test_fen"]
            + repairs * (fees["repair_fen"] + fees["retest_fen"]))


def _forecast(cfg, fees, issues):
    n, due = fees["start"], cfg["due"]
    f = Fraction(cfg["first_pass_bp"], BP)
    r = Fraction(cfg["repair_success_bp"], BP)
    p = f + (1 - f) * r
    repairs, qualified = n * (1 - f), n * p
    total = _total(fees, repairs)
    if qualified < due:
        _issue(issues, "EXPECTED_SHORT", "/delivery/due",
               f"期望合格 {_decimal(qualified)} 件，低于应交 {due} 件")
    enough = short = capped = risk_gate = None
    minimum = cfg.get("min_delivery_bp")
    if cfg["assume_iid"]:
        enough, capped = _binomial(n, due, p)
        short = 1 - enough
        if minimum is not None:
            risk_gate = enough >= Fraction(minimum, BP)
            if not risk_gate:
                _issue(issues, "RISK_SHORT", "/delivery/min_delivery_bp",
                       f"交足概率低于 {minimum} 基点")
    else:
        _issue(issues, "NON_IID", "/delivery/assume_iid",
               "未假定各件独立同分布，缺少计算交足概率和封顶交付量的联合分布")
    return {
        "final_bp": _decimal(p * BP), "repairs": _decimal(repairs),
        "qualified": _decimal(qualified), "mean_gate": qualified >= due,
        "probability_enough": _decimal(enough, True), "probability_short": _decimal(short, True),
        "risk_gate": risk_gate, "capped_deliveries": _decimal(capped),
        "risk_note": ("未设交足概率下限，仍有缺交风险" if minimum is None and short else None),
        "total_fen": _decimal(total), **_averages(total, qualified, capped),
    }


def _receipt(obj, path, revision, due, tested, complete, issues):
    if obj is None:
        _issue(issues, "MISSING_RECEIPT", path, "无签收记录，实收未知")
        return None
    _fields(obj, path, ("revision", "accepted_ids", "evidence"))
    correct = _label(obj["revision"], path + "/revision") == revision
    ids = obj["accepted_ids"]
    if not isinstance(ids, list) or len(ids) > due:
        raise ValueError(f"{path}/accepted_ids 应为数组，签收不得超过应交件数")
    seen = set()
    for i, uid in enumerate(ids):
        where = f"{path}/accepted_ids/{i}"
        key = _label(uid, where).casefold()
        if key in seen:
            raise ValueError(f"{where} 重复签收")
        seen.add(key)
        if correct and (tested.get(uid) is False or (complete and uid not in tested)):
            raise ValueError(f"{where} 必须逐字匹配一件终检合格品")
    if not correct:
        _issue(issues, "REVISION_MISMATCH", path + "/revision", "签收版次与终检不符")
    if obj["evidence"] is None:
        _issue(issues, "MISSING_RECEIPT", path + "/evidence", "缺少签收凭据定位")
        return None
    _label(obj["evidence"], path + "/evidence")
    if not correct or not complete:
        return None
    if len(ids) < due:
        _issue(issues, "OBSERVED_SHORT", path + "/accepted_ids",
               f"实收 {len(ids)} 件，比应交少 {due - len(ids)} 件")
    return len(ids)


def _observed(cfg, fees, issues):
    obj = cfg.get("observed")
    if obj is None:
        return None
    path = "/delivery/observed"
    _fields(obj, path, ("revision", "units", "receipt"))
    revision = _label(obj["revision"], path + "/revision")
    units = obj["units"]
    n, due = fees["start"], cfg["due"]
    if not isinstance(units, list) or len(units) > n:
        raise ValueError(f"{path}/units 应为数组，件数不得超过投装量")
    complete = revision == cfg["revision"] and len(units) == n
    if revision != cfg["revision"]:
        _issue(issues, "REVISION_MISMATCH", path + "/revision", "终检版次与附表不符")
    if len(units) < n:
        _issue(issues, "MISSING_TEST", path + "/units", f"缺少 {n - len(units)} 件终检记录")
    tested, seen = {}, set()
    repairs = 0
    for i, row in enumerate(units):
        where = f"{path}/units/{i}"
        _fields(row, where, ("id", "first_pass", "retest_pass", "evidence"))
        uid = _label(row["id"], where + "/id")
        if uid.casefold() in seen:
            raise ValueError(f"{where}/id 投装件编号重复")
        seen.add(uid.casefold())
        first, retest = row["first_pass"], row["retest_pass"]
        if type(first) is not bool or (first and retest is not None) or (not first and type(retest) is not bool):
            raise ValueError(f"{where} 初检须为布尔值，初检通过时复测须为 null，否则须为布尔值")
        if row["evidence"] is None:
            complete = False
            _issue(issues, "MISSING_TEST", where + "/evidence", "缺少逐件终检凭据定位")
        else:
            _label(row["evidence"], where + "/evidence")
        tested[uid] = first or retest
        repairs += int(not first)
    received = _receipt(obj["receipt"], path + "/receipt", revision, due, tested, complete, issues)
    if not complete:
        return None
    qualified = sum(tested.values())
    total = _total(fees, repairs)
    return {
        "first_pass": n - repairs, "repairs": repairs, "retest_pass": qualified - (n - repairs),
        "qualified": qualified, "received": received,
        "shortage": due - received if received is not None else None,
        "total_fen": total, **_averages(total, qualified, received),
    }


def assess(plan, first_fen):
    """由 planner 在备料和渠道核价后调用，附表不能向主计划回填费用。"""
    cfg = plan["delivery"]
    _fields(cfg, "delivery", ("schema", "revision", "due", "first_pass_bp",
                               "repair_success_bp", "assume_iid"),
            (*CHARGES, "start", "pretest_fen", "pcb_fen", "min_delivery_bp", "observed"))
    if cfg["schema"] != "delivery-v1" or type(cfg["assume_iid"]) is not bool:
        raise ValueError("delivery 须为 delivery-v1，assume_iid 须为布尔值")
    n = _bounded(plan["assemblies"], "assemblies", MAX_START, 1)
    _bounded(cfg["due"], "delivery.due", n, 1)
    for name in ("first_pass_bp", "repair_success_bp", "min_delivery_bp"):
        if name != "min_delivery_bp" or cfg.get(name) is not None:
            _bounded(cfg[name], "delivery." + name, BP)
    issues = []
    if _label(cfg["revision"], "delivery.revision") != plan["revision"]:
        _issue(issues, "REVISION_MISMATCH", "/delivery/revision", "附表与费用计划版次不符")
    inherited = {"start": n, "pretest_fen": first_fen, "pcb_fen": plan["board_fen"]}
    for name, value in inherited.items():
        if name in cfg:
            if name == "start":
                _bounded(cfg[name], "delivery.start", n, 1)
            elif cfg[name] is not None:
                _bounded(cfg[name], "delivery." + name, MAX_FEN)
            if value is not None and cfg[name] != value:
                _issue(issues, "BASIS_MISMATCH", "/delivery/" + name, "与主计划核算结果不符")
    bound = not issues
    fees = {**inherited, **{key: cfg.get(key) for key in CHARGES}}
    for key, value in fees.items():
        if value is None:
            where = {"pcb_fen": "/board_fen", "pretest_fen": "/本批首次支出/金额"}.get(key, "/delivery/" + key)
            _issue(issues, "MISSING_FEE", where, f"{key} 待核，完整费用未知")
        elif key != "start":
            _bounded(value, key, MAX_FEN)
    observed = _observed(cfg, fees, issues)
    expected = _forecast(cfg, fees, issues) if bound else None
    return {
        "schema": "delivery-v1", "revision": plan["revision"],
        "input_sha256": input_digest(plan),
        "evidence": {"source": plan["source"], "as_of": plan["as_of"], "input": "/delivery",
                     "pretest_fen": "/本批首次支出/金额", "pcb_fen": "/板费", "start": "/实装套数",
                     "tests": "/delivery/observed/units" if cfg.get("observed") else None,
                     "receipt": "/delivery/observed/receipt" if cfg.get("observed") else None},
        "basis": {**fees, "due": cfg["due"], "first_pass_bp": cfg["first_pass_bp"],
                  "repair_success_bp": cfg["repair_success_bp"], "assume_iid": cfg["assume_iid"],
                  "min_delivery_bp": cfg.get("min_delivery_bp")},
        "expected": expected, "observed": observed if bound else None,
        "issues": issues, "status": "fail" if issues else "pass", "release": False,
        "scope": "首检失败各返修复测一次。初测、返工、复测费仅填前置支出外的增量。"
                 "允许部分交付，超额不结转。长期均摊按多批总额比计算。"
                 "未验证良率、独立性或原始凭据，不承诺交期或放行。",
    }
