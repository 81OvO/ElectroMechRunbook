---
name: electromech-runbook
description: 用 ElectroMechRunbook 比较小批 PCB 备料方案，保护嘉立创 EDA 专业版原生工程改版，并核对同版 BOM、坐标和制造文件。适用于首板、移接口、更改实装或复查 Gerber 的请求。
---

# 从需求到同版证据

先找到含 `emr.py`、`examples/` 和 `docs/ACCEPTANCE.md` 的工具根目录。从该目录运行 `python -B -X utf8 emr.py --version`。若只安装了本 Skill，先定位配套工具包。缺少真实输入时可以单独演示随包样例，明确标为示例。

## 决定需要做的工作

- 把愿望转为能改变方案的条件。先核供电与保护、接口和方向、工艺、锁定对象、打板片数、实装套数、预算及其口径。区分来源明确的要求和可逆假设。只追问会改变决定的缺项。
- 处理随包照度例题时，先读工具目录下的 `docs/DECISIONS.md`。在计划副本里把上拉未知的线标成 `host: null`，查看 `阻塞`。板图对账通过仍可能缺少选版依据。接口移动时分别核对针序与窗口，改检具的费用要另计。
- 选料时先比功能和故障边界，再核精确订货码、精度、封装、起订、库存预留、备损和合店运费。按工具根目录的 `docs/plan.md` 填计划，在 `plan` 输出中同时看单套净用、首批支出、相对增量和余量。缺价或不可得的关键件先找替代并复算。保留保护要求，区分模拟报价、可订和实收。
- 改版前把已保存的原生工程完整复制到新目录，保留原件摘要和回退点。列明准改对象、手调线段、文字和锁定位。先按用户实际授权判断能否写入。发现原件漂移时保留当前改动，停止覆盖，重新比对。
- 实际建板或改版使用嘉立创 EDA 专业版 CLI。在副本上同步图板，保存、关闭、换目录重开，分别记录版本、实际动作、错误、严格图板原报和飞线。从同一次重开导出 BOM、坐标、网表、Gerber 和钻孔，保留原文件及摘要。缺少 CLI 时只做有证据的离线项。不要手改制造输出让核验通过。
- `check --project` 核对实装和完整料号。按原编码、制表符、字符串读取表格。另查全量坐标里的裸触点和不装件。用 `guard` 核对准改范围和保留项。改为不装时还要查真实膏层，不能从 BOM 消失就判禁印成功。
- 按 `docs/ACCEPTANCE.md` 核实支持的输入范围。用 `inspect` 检查原报、扣钻实铜和阻膏窗，用 `compare` 在相同口径下复查改前改后。优先定位到位号、网名、图层、距离或冲突窗口。遇到不支持的格式，保留诊断，不能把未测写为零。只有涉及结构时才运行 `fit`。

## 用一处变更串起核对

下列命令只读随包照度示例。换成实际工程前先准备相符的版本清单和证据，不能用示例摘要为新板背书。

```sh
python -B -X utf8 emr.py plan examples/plans/M.json
python -B -X utf8 emr.py check examples/plans/M.json --project examples/M/native/project/project.eprj3
python -B -X utf8 emr.py guard examples/guard/move.json
python -B -X utf8 emr.py inspect examples/M/inspect.json
python -B -X utf8 emr.py compare examples/A/inspect.json examples/M/inspect.json
```

遇到拒绝，保留失败样本并回到冲突来源修正，在新副本复验。汇报时先写阻塞项和应用条件，再给证据、差值及待人工确认项。报告中保留警告。文件级结果不能证明可制造、实际装配或实机安全。
