"""Summarize emr.py JSON results without opening projects or rerunning checks."""

from hashlib import sha256
from html import escape
import json
import re
from xml.etree.ElementTree import ParseError

from report_style import CSS
from report_svg import drawing


_TITLES = {"plan": "费用估算", "guard": "原件与改版保护", "inspect": "同版制造复核",
           "compare": "跨版差分", "fit": "名义配合", "circuit": "电路语义审查", "mech": "板壳协同"}
_LABEL = {"pass": "通过", "warn": "警告", "unknown": "未核完", "fail": "未通过"}
_STAGE = {"intake": "资料与严格检查", "metal": "扣钻实铜", "assembly": "装配与开窗",
          "signals": "信号", "current": "孔束工况", "fixture": "合成试片"}
_SCOPE = {"plan": "仅核计划内限额", "guard": "仅核已登记文件", "inspect": "仅核文件与名义几何",
          "compare": "仅核两份快照", "fit": "仅核输入尺寸", "circuit": "仅核网表与实装 BOM",
          "mech": "仅核所给板壳模型"}


def _need(valid):
    if not valid:
        raise ValueError("报告字段缺失、类型错误或结论不一致")


def _string(value):
    return isinstance(value, str) and bool(value.strip())


def _show(value):
    if value is None:
        return "待核"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (dict, list)):
        raise ValueError("需要单值")
    text = str(value)
    if re.search(r"[/\\]|%[0-9a-fA-F]{2}|[\x00-\x1f\u202a-\u202e\u2066-\u2069]|"
                 r"(?:file|https?|javascript|data):", text, re.I):
        return "〔含路径、链接或控制字符，已隐藏〕"
    return escape(text)


def _table(columns, rows):
    head = "".join(f'<th scope="col">{_show(k)}</th>' for k in columns)
    body = "".join("<tr>" + "".join(f"<td>{_show(v)}</td>" for v in row) + "</tr>" for row in rows)
    return f'<div class="table-wrap"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def _money(value):
    if value is None:
        return None
    _need(type(value) is int)
    sign = "−" if value < 0 else ""
    return f"{sign}{abs(value) // 100}.{abs(value) % 100:02d}"


def _plan(d):
    cost = d["费用状态"]
    ok = cost == "通过"
    _need(cost in ("通过", "待核", "超限", "未通过") and d["金额单位"] == "人民币分")
    _need(d["检查结果"] == ("通过" if ok else "未通过"))
    _need(_string(d["版本"]) and _string(d["核价日"]) and _string(d["费用依据"]))
    _need(all(type(d[k]) is int and d[k] > 0 for k in ("打板片数", "实装套数")))
    _need(isinstance(d["用料"], list) and d["用料"])
    for key in ("货款合计", "运费合计", "装配费", "板费", "含板合计", "工装等费用"):
        if key == "工装等费用" and "阻塞" not in d:
            continue
        value = d[key]
        _need((not ok and value is None) or type(value) is int and value >= 0)
    rows = []
    for key in ("单套净用", "本批首次支出"):
        m = d[key]
        total, cap, margin = m["金额"], m["限额"], m["余量"]
        known = m["已知小计"]
        _need(type(known) is int and known >= 0 and (total is None or known == total))
        _need(cap is None or type(cap) is int and cap >= 0)
        verdict = "超限" if cap is not None and known > cap else (
            "待核" if cap is None or total is None else "通过")
        _need(verdict == m["判定"] and (not ok or verdict == "通过"))
        _need(margin == (None if cap is None or total is None else cap - total))
        rows.append([key, *map(_money, (total, known, cap, margin)), verdict])
    board = d["板费"]
    first = d["本批首次支出"]["金额"]
    _need(not ok or (board is not None and first is not None))
    if ok:
        _need(first == d["货款合计"] + d["运费合计"] + d["装配费"] + d.get("工装等费用", 0))
    _need(d["含板合计"] == (None if board is None or first is None else board + first))
    parts = [
        f'<p>{_show(d["版本"])} · 核价日 {_show(d["核价日"])} · 打板 {d["打板片数"]} 片 · 实装 {d["实装套数"]} 套</p>',
        f'<p><strong>输入假设</strong>　费用依据 · {_show(d["费用依据"])}</p>',
        '<p><strong>工具已核</strong>　内建限额只核单套净用、本批首次支出。首次支出不含板费。</p>',
        _table(["口径（元）", "金额", "已知小计", "输入限额", "余量", "判定"], rows),
        f'<p class="warn"><strong>使用者另核</strong>　板费 {_show(_money(board))} 元 · '
        f'<strong>含板合计 {_show(_money(d["含板合计"]))} 元</strong>。含板预算与其他外部约束须另核。</p>',
        '<p><strong>仍缺证据</strong>　报价不等于可订或到货。真实库存须实点并确认可用，'
        '待检库存的条件试算不可当成已节省金额。</p>',
    ]
    _need(isinstance(d["待核"], list))
    reasons = []
    for key in ("阻塞", "待核", "超限", "成本提示"):
        items = d.get(key, [])
        _need(isinstance(items, list) and all(map(_string, items)))
        if key == "成本提示":
            parts.extend(f'<p class="warn">提示 · {_show(x)}</p>' for x in items)
        else:
            reasons.extend(items)
    _need(not ok or not reasons)
    if not ok and not reasons:
        reasons.append(cost)
    if "delivery" in d:
        model = d["delivery"]
        _need(model["status"] in _LABEL and model["release"] is False and model["eligible"] is ok)
        _need(not ok or model["status"] == "pass" and model["issues"] == [])
        parts.append(f'<p>交付模型 · {_LABEL[model["status"]]}，未实测交付能力。</p>')
    parts.append(_list([("block", _show(x)) for x in dict.fromkeys(reasons)]))
    return "".join(parts)


def _list(entries):
    if not entries:
        return ""
    cells = [f'<li class="{tone}">{text}</li>' for tone, text in entries]
    def group(items):
        return '<ul class="findings">' + "".join(items) + "</ul>"
    html = group(cells[:8])
    if len(cells) > 8:
        html += f"<details><summary>其余 {len(cells)-8} 条原报</summary>{group(cells[8:])}</details>"
    return html


def _findings(issues):
    order = {"DNP_PASTE": 0, "WP_J1_PROCESS": 1, "WP_MASK_RADIAL": 2}
    entries = []
    for issue in sorted(issues, key=lambda x: order.get(x["code"], 3)):
        code = issue["code"]
        _need(_string(code) and _string(issue["message"]))
        label = "工艺警戒" if code in ("WP_J1_PROCESS", "WP_MASK_RADIAL") else (
            "残膏" if code == "DNP_PASTE" else "报项")
        side = {"before": "前版", "after": "后版"}.get(issue.get("comparison_side"), "")
        location = [issue.get(k) for k in ("uid", "face", "pad", "ref")]
        if issue.get("severity") in ("warn", "error"):
            location.extend([issue.get("net"), issue["severity"]])
        title = " · ".join(map(_show, filter(None, [side, label, code, *location])))
        detail = _show(issue["message"])
        for k, name in (("actual_mm", "实导 mm"), ("rule_mm", "门限 mm"),
                        ("nominal_shortfall_nm", "名义短缺 nm"), ("source", "原语"),
                        ("nominal_min_mm", "名义槽环 mm"), ("npth_min_mm", "邻铜 mm"),
                        ("unverified", "待核")):
            if k in issue and not isinstance(issue[k], (list, dict)):
                detail += f" · {name} {_show(issue[k])}"
        tone = "warn" if issue.get("severity") == "warn" else "block"
        entries.append((tone, f"<strong>{title}</strong>　{detail}"))
    return _list(entries)


def _guard(d):
    summary, undo, rev = d["summary"], d["rollback"], d["revision"]
    _need(isinstance(rev, dict) and undo["wrote_files"] is False)
    _need(type(undo["verified"]) is bool and undo["verified"] is summary["rollback_verified"])
    _need(type(summary["original_matches"]) is bool and d["issues"] == d["findings"])
    _need(d["status"] == ("fail" if d["issues"] else "pass"))
    if d["status"] == "pass":
        _need(undo["verified"] and summary["original_matches"])
        _need(re.fullmatch("[0-9a-f]{64}", undo["baseline_sha256"])
              and undo["snapshot_sha256"] == undo["baseline_sha256"])
        _need(all(_string(rev[k]) for k in ("baseline", "candidate")))
        _need(type(summary["locked_count"]) is int and summary["locked_count"] >= 0)
    body = _table(["原生版号", "候选版号", "锁定数", "原件相符", "回退副本已核"],
                  [[rev.get("baseline"), rev.get("candidate"), summary.get("locked_count"),
                    summary["original_matches"], undo["verified"]]])
    if summary.get("warning"):
        body += f'<p class="warn">{_show(summary["warning"])}</p>'
    return body + f'<p>{_show(undo["action"])}</p>'


def _fit(d):
    checks, summary = d["checks"], d["summary"]
    _need(d["unit"] == "mm" and isinstance(checks, list) and checks)
    for state in ("pass", "fail", "unknown"):
        _need(type(summary[state]) is int and summary[state] == sum(c["status"] == state for c in checks))
    _need(d["status"] == ("pass" if summary["pass"] == len(checks) else "fail"))
    rows, suggestions = [], []
    for c in checks:
        state, kind = c["status"], c["kind"]
        _need(state in ("pass", "fail", "unknown") and kind in ("opening", "lid", "mount"))
        _need(isinstance(c["reasons"], list) and (not c["reasons"]) == (state == "pass"))
        who = c["hole"] if kind == "mount" else c["ref"]
        _need(_string(who))
        if state == "pass":
            offset = ("offset", "tolerance", "offset_margin", "offset_shortfall")
            gap = ("gap", "margin", "clearance", "shortfall")
            metrics = {"opening": gap + offset, "lid": gap + ("height",), "mount": offset}
            _need(all(type(c[k]) in (float, int) and c[k] >= 0 for k in metrics[kind]))
            if kind != "lid":
                _need(c["aligned"] is True and c["offset"] <= c["tolerance"] and c["offset_shortfall"] == 0)
            if kind != "mount":
                _need(c["gap"] >= c["clearance"] and c["shortfall"] == 0)
        if "offset" in c:
            _need(type(c["aligned"]) is bool and (state != "pass" or c["aligned"]))
        if kind == "opening" and "suggest_size" in c:
            size = c["suggest_size"]
            _need(isinstance(size, list) and len(size) == 2 and all(type(v) in (int, float) for v in size))
            suggestions.append(f'<p>{_show(who)} 若按建议中心对齐，最小开窗 {size[0]} × {size[1]} mm，'
                               '净隙余量为 0 mm，尚未计入公差。</p>')
        rows.append([who, kind, _LABEL[state], c.get("offset", "—"), c.get("aligned", "—"),
                     c.get("offset_margin", "—"), c.get("gap", "—"), c.get("margin", "—"),
                     c.get("shortfall", "—"), "、".join(c["reasons"]) or "—"])
    return ('<p>尺寸单位为 mm。偏移合格仍须检查最小净隙。</p>'
            + _table(["对象", "检查", "结论", "偏移", "偏移合格", "偏移余量", "最小净隙", "净隙余量", "净隙缺口", "原因"], rows)
            + "".join(suggestions)
            + '<p>仅按名义尺寸计算。未知值须补测，改窗后仍须独立复核治具逐针连接，禁用未核的旧治具。</p>')


def _inspect(d):
    stages, issues = d["stages"], d["issues"]
    _need(d["units"] == "mm" and d["release"] is False and _string(d["revision"]) and _string(d["board"]))
    _need(_string(d["scope"]))
    _need(isinstance(stages, dict) and isinstance(issues, list))
    _need(re.fullmatch("[0-9a-f]{64}", d["proof_sha256"]))
    if "fixture" in stages:
        _need(d["synthetic"] is True and d["native_verified"] is False)
        _need(set(stages) == {"fixture", "metal", "current"})
    else:
        _need(set(stages) - {"current"} == {"intake", "metal", "assembly", "signals"})
    statuses, rows, original = [], [], []
    for key, stage in stages.items():
        state = stage["status"]
        _need(state in _LABEL)
        _need(stage.get("release", False) is False)
        statuses.append(state)
        if key == "fixture":
            findings = []
        elif key == "current":
            findings = stage["issues"]
            original.extend(findings)
        else:
            findings = stage["findings"]
            _need(isinstance(stage["summary"], dict))
            if state in ("pass", "warn"):
                _need(stage["summary"])
                if key == "intake":
                    _need(stage["release"] is False)
                    for metric in ("drc_count", "save_count", "reopen_count", "ratlines"):
                        value = stage["summary"][metric]
                        _need(type(value) is int and value == 0)
                    for phase in ("save", "reopen"):
                        raw = stage["raw_drc"][phase]
                        _need(raw["schStrict"] is True and raw["pcbStrict"] is True
                              and raw["schDrc"] == [] and raw["drc"] == []
                              and type(raw["ratlines"]["total"]) is int and raw["ratlines"]["total"] == 0)
                if key == "metal":
                    for metric in ("opens", "shorts"):
                        value = stage["summary"][metric]
                        _need(type(value) is int and value == 0)
            original.extend(dict(f, stage_name=key) for f in findings)
        _need(isinstance(findings, list))
        rows.append([_STAGE[key], _LABEL[state], len(findings)])
    _need(issues == original and d["complete"] is ("unknown" not in statuses))
    _need(d["status"] == max(statuses, key=list(_LABEL).index))
    if d["status"] == "pass":
        _need(not issues)
    body = f'<p>{_show(d["board"])} · {_show(d["revision"])} · {_show(d["scope"])}</p>'
    if "assembly" in stages:
        asm = stages["assembly"]
        n = asm["summary"].get("dnp_paste_windows")
        if asm["status"] in ("pass", "warn"):
            _need(n == 0 and type(n) is int)
        _need(n is None or type(n) is int and n >= 0)
        count = asm["summary"].get("paste_top_windows")
        _need((count is None and asm["status"] in ("fail", "unknown"))
              or type(count) is int and count >= 0)
        tone = "block" if n else "warn" if n is None else "info"
        body += (f'<p class="badge {tone}">顶层膏窗 {_show(count)} · 禁印位残膏 {_show(n)} 窗</p>'
                 '<p>按装配阶段统计，其他阶段同一焊盘的报项不重复计窗。</p>')
    return body + _table(["检查阶段", "结论", "报项数"], rows)


def _compare(d):
    before, after = d["before"], d["after"]
    _need(_string(d["scope"]) and d["relation"] in ("unverified", "direct", "reverse", "same_project", "parent_mismatch"))
    for item in (before, after):
        _inspect(item)
    _need(d["revision"] == [before["revision"], after["revision"]])
    _need(d["complete"] is (before["complete"] and after["complete"]))
    reasons = d["incomparable_fields"]
    _need(isinstance(reasons, list) and d["comparable"] is (not reasons))
    sides = [dict(i, comparison_side=k, side=i.get("side", k)) for k in ("before", "after") for i in d[k]["issues"]]
    _need(d["issues"][:len(sides)] == sides)
    if reasons:
        _need(d["changes"] is None and d["status"] == "fail")
        label = "不可比 · " + "、".join(reasons)
    else:
        _need(d["complete"] and isinstance(d["changes"], dict) and d["changes"])
        state = max((before["status"], after["status"]), key=list(_LABEL).index)
        _need(d["status"] == ("fail" if len(d["issues"]) > len(sides) else state))
        label = "可比 · " + d["relation"]
    body = _table(["前版", "前版结论", "后版", "后版结论", "可比性"],
                  [[before["revision"], _LABEL[before["status"]], after["revision"],
                    _LABEL[after["status"]], label]])
    if d["changes"]:
        comp = d["changes"]["components"]
        _need(isinstance(comp["added"], list) and isinstance(comp["removed"], list)
              and isinstance(comp["updated"], dict))
        body += "<p>器件变化 · " + " · ".join(
            f'{name} {len(comp[k])}' for k, name in (("added", "新增"), ("removed", "移除"), ("updated", "更新"))) + "</p>"
    return body + f'<p>{_show(d.get("note", d["scope"]))}</p>'


def _unique(pairs):
    obj = dict(pairs)
    _need(len(obj) == len(pairs))
    return obj


def _read(path):
    _need(path.is_file())
    with path.open("rb") as stream:
        data = stream.read(32 * 1024 * 1024 + 1)
    _need(len(data) <= 32 * 1024 * 1024)
    return data


def _circuit(d):
    from circuit import ERRORS, WARNINGS

    summary, issues = d["summary"], d["issues"]
    for key in ("components", "nets", "error", "warn"):
        _need(type(summary[key]) is int and summary[key] >= 0)
    _need(summary["components"] and summary["nets"])
    _need(d["format"] in ("eprj3", "Protel2", "JLCEDA"))
    keys = {"netlist", "bom"} | ({"sheet"} if d["format"] == "eprj3" else set())
    if "bom_source" in d:
        _need(d["format"] == "eprj3" and d["bom_source"] == "sheet-only")
        keys.remove("bom")
    _need(d["sha256"].keys() == keys and all(re.fullmatch("[0-9a-f]{64}", x) for x in d["sha256"].values()))
    for issue in issues:
        _need(issue["code"] in {"error": ERRORS, "warn": WARNINGS}[issue["severity"]]
              and isinstance(issue["net"], str)
              and isinstance(issue["ref"], str))
    for level in ("error", "warn"):
        _need(summary[level] == sum(i["severity"] == level for i in issues))
    _need(d["status"] == ("error" if summary["error"] else "warn" if summary["warn"] else "pass"))
    note = "<p>仅用图页实装属性，未与独立 BOM 对账。</p>" if "bom_source" in d else ""
    return note + _table(["格式", "元件", "网络", "硬缺陷", "提示"],
                  [[d["format"], summary["components"], summary["nets"], summary["error"], summary["warn"]]])


def _mech(d):
    from mech import report_svg
    svg = report_svg(d)
    return ('<figure>' + svg + '</figure>' +
            _table(["项目", "对象", "结论", "测量与待核项"],
                   [[r["code"], r["ref"], r["status"], r["message"]] for r in d["rules"]]))


def _highlight(name, d):
    if name in ("circuit", "mech"):
        return f'硬缺陷 {d["summary"]["error"]} · 提示 {d["summary"]["warn"]}' 
    if name == "plan":
        value = _money(d["含板合计"])
        return "含板待核" if value is None else f"含板 {value} 元，预算另核"
    if name == "inspect":
        asm = d["stages"].get("assembly")
        if asm is None:
            return "未核装配"
        n = asm["summary"].get("dnp_paste_windows")
        text = "残膏待核" if n is None else f"残膏 {n} 窗"
        if any(i["code"] == "WP_MASK_RADIAL" and i.get("below_limit") is True for i in d["issues"]):
            text += " · 定位孔阻焊不足"
        return text
    if name == "compare":
        return "可比" if d["comparable"] else "不可比"
    if name == "guard":
        if not d["issues"]:
            return "原报 0 项"
        first = d["issues"][0]
        obj = first.get("pad") or first.get("ref") or first.get("uid")
        return f'{len(d["issues"])} 项 · {first["code"]}' + (f' {obj}' if _string(obj) else "")
    for row in d["checks"]:
        if "clearance" in row["reasons"]:
            n = row.get("shortfall")
            return "净隙不足" + (f" · 缺 {n} mm" if type(n) in (int, float) and n > 0 else "")
    if any("offset" in row["reasons"] for row in d["checks"]):
        return "偏移超限"
    if d["summary"]["fail"]:
        return f'未通过 {d["summary"]["fail"]} 项'
    return f'未核 {d["summary"]["unknown"]} 项'


def _section(name, path, scopes=None):
    try:
        raw = _read(path)
        d = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
        json.dumps(d, ensure_ascii=False, allow_nan=False).encode("utf-8")
        _need(isinstance(d, dict) and d["命令"] == name and d.get("release", False) is False)
        if name in ("circuit", "mech"):
            _need({"pass": "通过", "warn": "警告", "error": "未通过"}[d["status"]] == d["检查结果"])
        elif name != "plan":
            _need(_LABEL[d["status"]] == d["检查结果"])
        if name not in ("plan", "fit"):
            _need(d["release"] is False and isinstance(d["issues"], list))
        body = {"plan": _plan, "guard": _guard, "fit": _fit,
                "inspect": _inspect, "compare": _compare, "circuit": _circuit, "mech": _mech}[name](d)
        if scopes is not None and name == "circuit" and "bom_source" in d:
            scopes[name] = "仅核图页，未核独立 BOM"
        body += _findings(d.get("issues", []))
    except (OSError, TypeError, ValueError, KeyError, IndexError, AttributeError, RecursionError) as exc:
        raise ValueError(f"--{name} 需要该命令的有效 UTF-8 JSON 标准输出，"
                         "请检查文件、重复字段、状态与明细，勿传输入清单或退出 2 的错误报告") from exc
    result = d["检查结果"]
    tone = {"通过": "info", "警告": "warn"}.get(result, "block")
    content = (f'<section><h2>{_TITLES[name]} · {name}　<span class="badge {tone}">{result}</span></h2>'
               f'{body}<details><summary>输入文件 SHA-256</summary><pre>{sha256(raw).hexdigest()}</pre></details></section>')
    return result, content, _highlight(name, d)


def run(args):
    if getattr(args, "interactive", False):
        from interactive import run as dashboard
        return dashboard(args)
    if any(getattr(args, name, None) for name in ("before", "after", "markers", "pricing")):
        raise ValueError("叠图、定位与批量试算需要 --interactive")
    scopes = _SCOPE.copy()
    sections, results, figures, highlights = [], {}, [], {}
    names = [k for k in _TITLES if k != "mech" or getattr(args, k, None)]
    for name in names:
        files = getattr(args, name)
        if files:
            if len(files) != 1:
                raise ValueError(f"--{name} 只接受一份报告")
            results[name], html, highlights[name] = _section(name, files[0], scopes)
            sections.append(html)
    if not sections:
        raise ValueError("至少提供 plan、guard、inspect、compare、fit、circuit、mech 中一类命令的 JSON 输出")
    for index, path in enumerate(args.svg or [], 1):
        try:
            raw = _read(path)
            image = drawing(raw, f"emr{index}-")
        except (ValueError, OSError, ParseError, RecursionError) as exc:
            raise ValueError(f"第 {index} 幅 SVG 无效。请使用带 viewBox 的静态同尺度图，禁止脚本、外链及路径") from exc
        figures.append(f'<figure>{image}<figcaption>图 {index} · SHA-256 {sha256(raw).hexdigest()}</figcaption></figure>')
    if figures:
        sections.append('<section class="gallery"><h2>同尺度图</h2>'
                        '<p>仅保留各图内部尺度。图与报告的版本对应、图间比例均须另核。</p>'
                        + "".join(figures) + "</section>")
    blocked = sum(r in ("未通过", "未核完") for r in results.values())
    warnings = sum(r == "警告" for r in results.values())
    missing = [k for k in names if k not in results]
    badge = "有阻塞" if blocked else "有警告" if warnings else "已提供项未报阻塞"
    tone = "block" if blocked else "warn" if warnings or missing else "info"
    counts = [(len(results), "已提供报告"), (blocked, "阻塞或未核完"),
              (warnings, "仅警告的报告"), (len(missing), "缺少报告")]
    stats = "".join(f'<div class="stat"><strong>{n}</strong><span>{label}</span></div>' for n, label in counts)
    summary = _table(["命令", "局部结论", "重点", "范围"],
                     [[k, results.get(k, "未提供"), highlights.get(k, "—"), scopes[k]] for k in names])
    page = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>离线验收报告 · ElectroMechRunbook</title><style>{CSS}</style></head>
<body><header><p class="eyebrow">ElectroMechRunbook · 离线复核</p>
<h1>验收报告　<span class="badge {tone}">{badge}</span></h1>
<p>只汇总各命令结论，未重跑检查、核实来源或确认同版。缺项与未知值均未核验，不能据此判定整案通过。</p>
<p>未核实真实供货、工厂受理、保护与首件。禁止据此采购、打样或上电。</p></header>
<main><div class="summary">{stats}</div>{summary}{"".join(sections)}</main>
<footer>结果仅对应所列输入的文件摘要。请保留原始 JSON 与每条命令的退出码，按原报逐项复核。</footer></body></html>"""
    if len(args.output) != 1 or args.output[0].suffix.lower() != ".html":
        raise ValueError("请用 --output 指定一个新的 .html 文件")
    data = page.encode("utf-8")
    try:
        with args.output[0].open("xb") as stream:
            stream.write(data)
    except OSError as exc:
        raise ValueError("无法新建 HTML。请检查父目录和权限，已有文件不覆盖") from exc
    return {"命令": "report", "检查结果": "未通过" if blocked else "警告" if warnings else "通过",
            "局部结论": results, "未提供": missing, "图数": len(figures) + int("mech" in results),
            "html_sha256": sha256(data).hexdigest(), "release": False,
            "范围": "已生成 HTML，仅汇总所给报告，不作整案或实物放行。"}, int(bool(blocked))
