# ElectroMechRunbook · PCB 改版与制造复核

#嘉立创EDA AI生态热身赛 · AI Agent 赛道 · 0.2.0 候选版

**BOM 里少了两只电阻，钢网还会印锡膏吗？** 本例第一次改完装配，原理图与 PCB 的严格检查都通过了，两个空位却各有两个膏窗。修正后，顶层膏窗从 10 个减为 6 个，37 段走线全部保留。

这里有一套给人和 AI Agent 共用的命令行工具、三份同源照度板工程和一份独立四层样例。可以先估算小批备料，再从原生工程和同次导出中核对改动。示例可在本地离线复验。

![同一照度板从首板到接口右移，再到取消板端上拉印膏。白色表示有膏窗，方框标出两只不装件。](docs/variants.svg)

图按工程顶视坐标绘制，颜色区分网络。白色标记表示有膏窗，实际开口以同版 Gerber 为准。

## 先看一次复验

从包含 `emr.py` 的解压目录运行。基础命令只用 Python 标准库。复现环境为 Python 3.12.16，推荐使用 Python 3.12。离线检查无需模型、账号或 EDA 进程。

```sh
python -B -X utf8 emr.py plan examples/plans/A.json
python -B -X utf8 emr.py check examples/plans/A.json --project examples/A/native/project/project.eprj3
python -B -X utf8 emr.py guard examples/guard/move.json
```

安装几何依赖后，复验 B 并重现残膏。建议在独立 Python 环境中执行。已装好依赖时可跳过安装。

```sh
python -m pip install -r requirements-geometry.txt
python -B -X utf8 emr.py inspect examples/B/inspect.json
python -B -X utf8 challenges.py --case paste
```

第一份检查的 `stages.assembly.summary` 给出 6 个膏窗、0 个 DNP 残膏窗。反例脚本在临时副本中换入全装版顶膏，同一检查应拒绝 4 个残膏窗。脚本还原文件后再次通过，整组复现才返回 0。

## 沿着一个需求看三次变化

> 给已有的 3.3 V 主控配一个朝上测光的小板，先装三套。四个触点以后要挪。主控自带上拉时，板端别再贴一套。

这是为复验设计的假设。三份工程来自同一条改版链。没有给定主控上拉情况时，先核实两根线各自的上拉与电气条件。不要凭报价选择是否去掉电阻。[需求、架构与脚网](docs/DECISIONS.md) · [逐项验收与未证边界](docs/ACCEPTANCE.md)

| 版本与原生入口 | 检查重点 | 实装 / 全量坐标 | 顶膏窗 |
|---|---|---:|---:|
| [A 首板](examples/A/native/project/project.eprj3) | 主控无上拉，J1 中心 X 为 7.73 mm | 4 / 5 | 10 |
| [M 移接口](examples/M/native/project/project.eprj3) | 从 A 副本将 J1 右移 2.54 mm，保留 U1 锁位、手调走线和文字 | 4 / 5 | 10 |
| [B 改装配](examples/B/native/project/project.eprj3) | 主控两线各有 4.7 kΩ 上拉，R1、R2 不装且禁印 | 2 / 5 | 6 |

**甲　首板与缺货回退。** 试算打 5 片、装 3 套。示例按人民币分计算，2026-04-16 是合成情景的核价日。A 单套净用 505 分，首批支出 2,520 分，另计板费 800 分。缺货时总额未知，改用同料的另一家后首批变为 2,994 分。报价、可订量、库存、交期和预算均为模拟数据。

```sh
python -B -X utf8 emr.py plan examples/plans/stockout.json
python -B -X utf8 emr.py plan examples/plans/fallback.json
python -B -X utf8 emr.py inspect examples/A/inspect.json
```

**乙　改版与回退。** 先看越界和原件漂移如何被拒，再检查已保存的 M。A 与 M 的实装料号相同。走线数也相同，但有 17 段被替换。同层异网线段的最小名义边距从约 0.6051 mm 降至 0.3703 mm。

```sh
python -B -X utf8 emr.py guard examples/guard/conflict.json
python -B -X utf8 emr.py guard examples/guard/drift.json
python -B -X utf8 emr.py check examples/plans/M.json --project examples/M/native/project/project.eprj3
python -B -X utf8 emr.py inspect examples/M/inspect.json
python -B -X utf8 emr.py compare examples/A/inspect.json examples/M/inspect.json
```

**丙　装配与制造。** B 的原始坐标仍列 5 个位置。J1 是裸触点，R1、R2 不装，只有 U1 和 C1 进入实装清单。原始表是带字节序标记的 UTF-16LE 制表符文本，后缀为 CSV。

```sh
python -B -X utf8 emr.py check examples/plans/B.json --project examples/B/native/project/project.eprj3
python -B -X utf8 emr.py compare examples/M/inspect.json examples/B/inspect.json
python -B -X utf8 examples/tables/demo.py good
python -B -X utf8 examples/tables/demo.py lost-zero
python -B -X utf8 challenges.py
```

**可选扩展。** 结构检查可以单独使用。第一条给出旧窗偏差，第二条复验同步移窗。另有顶盖、孔柱和锁定冲突对照。独立的 [M4 四层工程](examples/M4/native/project/project.eprj3)用来检查带钻孔的实铜、差分与参考地投影。

```sh
python -B -X utf8 emr.py fit examples/fit/old-opening.json
python -B -X utf8 emr.py fit examples/fit/moved.json
python -B -X utf8 emr.py fit examples/fit/lid.json
python -B -X utf8 emr.py fit examples/fit/mounts.json
python -B -X utf8 emr.py inspect examples/M4/inspect.json --full
```

## 如何使用结果

- 每条命令单独运行。退出 0 表示相应检查完成且无阻塞项，仍须查看警告。退出 1 表示拒绝或证据不足。退出 2 表示参数、输入或依赖错误。上文的 `stockout`、`conflict`、`drift`、`lost-zero`、`old-opening` 预期退出 1。故障复现脚本自行核对拒绝原因和恢复结果。
- [费用计划](docs/plan.md)、[导出核对](docs/check.md)、[改版保护](docs/guard.md)、[结构检查](docs/fit.md)只需标准库。[故障复现](docs/challenges.md)会调用几何命令。仅 `inspect`、`compare` 需要 NumPy 2.3.5 和 Shapely 2.2.0，均可加 `--full` 查看明细。
- 保留 0.1.0 的[简单费用格式](docs/cost.md)和[合成 .epcb2 校验](docs/eda.md)。旧的 `check --pcb` 会另行调用本机专业版 CLI，依赖与离线 `check --project` 不同。请勿把合成记录读取器用于任意原生板。
- 由 OpenAI Codex 配合 `gpt-6.3-astra`、`max` 开发和复验。工程取证使用 Windows 上的嘉立创 EDA 专业版 CLI `4.1.128.eafc08c8`。每版的 `native/proof.json` 记录首存和异目录重开的输入与结果。离线命令读取这些证据，不会新建工程或重跑编辑器。
- 需要编辑时请先把相应的整个 `project/` 复制到新目录，保留 `pcb/`、`sch/` 和索引，再用专业版打开其中的 `project.eprj3`。不要覆盖示例。GUI 显示、板厂工艺、吸取点与实物性能还需单独确认。
- 使用 Codex 时，可将 [electromech-runbook](skills/electromech-runbook/SKILL.md) 所在文件夹完整复制到个人技能目录 `$CODEX_HOME/skills/`。保留本工具包，向 Agent 指明工具根目录。在新会话中可试“用 $electromech-runbook 检查本包的 M 到 B，告诉我少贴了什么、怎样验证禁印”。Skill 提供步骤，模型无需内嵌在程序中。

运行全部单元测试请先装好几何依赖。

```sh
python -B -X utf8 -m unittest discover -s tests
```

这些检查提供限定输入下的文件证据。不能从 DRC、几何连通或模拟价格推断实物功能、在售情况、可生产性或通电安全。

## 许可证

本项目采用 [MIT License](LICENSE)（© 2026 81OvO）。`LICENSE` 的 SHA-256 为 `2e7b924c08aa8811e0c5d1c86a2ecaa36eb89c30de0b2f2db6bb9f6bf758b784`。
