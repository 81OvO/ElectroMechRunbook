# 从重开记录核对制造资料

直接核工程目录或制造 ZIP 时，先读[任意板自动识别](general-geometry.md)。下文讲解原有清单入口。

在解压目录安装几何依赖后，可先检查 [B 的清单](../examples/B/inspect.json)。查看输出中的 `stages.intake`。该阶段只读文件，后续各阶段再从实际制造层计算连通、工艺和回流数据。

```console
python -B -X utf8 emr.py inspect examples/B/inspect.json --full
python -B -X utf8 emr.py inspect examples/M4/inspect.json
python -B -X utf8 -m unittest discover -s tests -p "test_intake*.py" -v
```

## 如何核实同版

1. 先从可信来源核对发布包及清单。`inspect.json` 提供工程族 `board`、版次 `revision`、毫米单位、`profile`、`options` 和 `proof_sha256`。其中 `profile.assembly.non_bom_features` 声明哪些无实装位号是板上触点。触点与需要禁印的空位应分开审查。配置与摘要属于外部输入，若连同整组数据一起重写，本地摘要链无法证明来源真实性。
2. `native/proof.json` 的 `files` 递归覆盖同级原生目录内除该文件以外的全部文件。程序按实际目录重新计算 SHA-256，核对首存、关闭、重开输入、重开输出及完整工程，并检查版本、退出码、动作、共同参数和所留脚本中的严格检查调用。脚本仅供回查，没有在离线检查时执行。M 的移位从上版工程开始，B 的最终保存前已经同步装配、修改禁印，父版关系还须用两版原始清单对照。
3. 回读的七件导出逐件复核长度、前缀和 SHA-256。对照工程索引、图页导线和引脚、板上实体、两份网表、逐位及分组 BOM、两份坐标。对本例的毫米制 4.5 格式顶铜，另核对焊盘和过孔闪光中心。A 和 M 可有相同的 BOM，M 和 B 可有相同的原始坐标和布局计划。单件相同无法证明整包同版。

## 读懂判定

| 关注项 | 在结果中查看什么 |
| --- | --- |
| 严格原报 | `raw_drc.save` 与 `raw_drc.reopen` 各保留图、板两项布尔值、明细数组与飞线原始页。若与原始文件冲突，另存 `save_readback` 或 `readback`，并报告 `INTAKE_READBACK` |
| 数量 | `save_count` 和 `reopen_count` 为两阶段的 PCB 报项数，`drc_count` 取重开单阶段。原理图另看 `save_sch_count`、`reopen_sch_count`，飞线另看 `save_ratlines`、`ratlines` |
| 实装 | `placement.raw` 列出原始坐标位号，`fitted` 是实装子集，`contacts` 是板上触点，`dnp` 是空位。B 保留 5 个原始位号，仅 C1、U1 实装，J1 为触点，R1、R2 禁印 |
| 位置 | `INTAKE_PNP` 指出坐标表、位号和不符项。Mid 取全部焊盘包围盒中心，Ref 取封装锚点，Pad 取指定首球或 1 脚中心。M4 中三种位置可能不同 |
| 混版 | `INTAKE_DIGEST` 和 `INTAKE_EXPORT` 分别指出文件清单、实导回读不符。`INTAKE_CAM` 表示顶铜闪光中心与工程不符 |

只要严格布尔值为假、出现严格报项或飞线，输入阶段就判失败。即使明细为空也保留布尔失败。在其余文件可解析时继续几何核查。要独立复现实验，可参阅[制造反例](challenges.md)。

## 精度和适用范围

两套原始表均要求 UTF-16LE、`FF FE` 标记和制表符分列。按原导出精度，毫米表坐标容差为 0.00005 mm，mil 表为 0.00127 mm。首存与重开位置的差异按重开保留四位小数的 mil 值核对，允许 0.0000501 mil 的量化差。A、M、B 的 `profile.rules` 记录本案例的异网间距 0.25 mm 和板边距离 0.50 mm 筛查值。它们仅用于设计对照，工厂能力和加工公差仍待确认。

本入口支持随包单板、单图页、每个物理引脚一根标网导线、顶面贴装及指定导出布局。断点标记不转板。Protel2 复核脚号、脚名与网络，电气脚型要回查原生符号。其他工程需要提供同结构的计划、回读、证据与设计意图，未知结构不能据此判通过。详见[原生工程说明](native.md)。实际吸取中心、上料方向、钢网、供应、装配、首件和电气性能仍需分别核实。
