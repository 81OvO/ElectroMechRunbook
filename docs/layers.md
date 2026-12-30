# 原生记录的层号与同版核对

`check --project`、`guard`、`inspect` 和 `compare` 共用 [层号读取器](../layers.py)。工程只读。核对费用、保护改版范围和测量制造图形仍是不同的检查。所有结果均禁止据此放行。

从工具根目录复查随包原件。

```sh
python -B -X utf8 emr.py check examples/plans/M.json --project examples/M/native/project/project.eprj3
python -B -X utf8 emr.py guard examples/guard/move.json
python -B -X utf8 emr.py inspect examples/M/inspect.json --full
python -B -X utf8 emr.py compare examples/A/inspect.json examples/M/inspect.json
python -B -X utf8 -m unittest discover -s tests -p "test_layers.py" -v
```

前两条使用 Python 标准库。后两项几何检查需要 [几何依赖](../requirements-geometry.txt)。单测会按可用依赖选择入口，在临时副本中重算摘要，原件不变。

## 怎样读报告

| 入口 | 层号证据 | 检查范围 |
|---|---|---|
| `check --project` | `板图对账.layers` | 费用与原生实装对账。限旧版顶面 0° 或 180° 无孔贴片盘格式，核对顶膏、外铜闪光坐标和普通过孔钻表中心。混合工艺请用 `inspect`。 |
| `guard` | `details.layers.baseline`、`details.layers.candidate` | 检查基线与候选，原件和回退副本另按登记摘要核对。保持旧版单接口、顶面零度、矩形盘与矩形板框范围。无制造包，不评价钻表或印膏。 |
| `inspect` | `stages.intake.layers` | 根据同次保存、重开、导出的原件复核，随后测量扣钻铜面、孔槽、阻焊和钢网。 |
| `compare` | `before` 和 `after` 各自的 `stages.intake.layers` | 两边独立读取，证据不一致或测量不完整则不产出变化量。 |

`layers` 给出工程内文件名、SHA-256、活动板 UUID、文档版次、编辑器版本、启用层、来源计数及逐条 `records`。行号从 1 起。几何检查使用 `--full` 时还给出原文，精简模式可按摘要与行号回查。失败项保留可定位的问题记录，含冲突两值。输出可能包含原生设计文字，请按原件保密级别保存。

几何报告在 `issues` 汇总阶段原报，`stage_name` 标识检查阶段。`compare` 用 `comparison_side` 标识前后版，保留原有的制造面别。对账拒绝看 `板图对账.issues` 和 `板图对账.问题`。类型或格式错误以命令级 `issues` 和 `原因` 给出。退出 0 表示本入口通过或有需人工复核的警告，1 表示有矛盾或证据不足，2 表示类型、输入格式或参数出错。

## 记录头与正文

`read_layer(doc, kind, id, header, body, layer_table)` 使用当前原生文档和该文档自己的层表。层表以整数编号为键，值为原生 `LAYER` 正文，必须有布尔 `use` 和对应的 `layerType`。记录头在对象所在行的 `||` 左侧。文档头 `DOCHEAD` 只用于识别文档。进入原生读取时先按索引、活动 PCB UUID、`version`、`updateTime` 和 `editVersion` 定位，逐文档核对对象 ID，不能跨封装借用层表。

| 原生 LINE 的 `layerId` | 判据 |
|---|---|
| 仅记录头为整数 1 | `layer=1`，`source=header` |
| 仅正文为整数 1 | `layer=1`，`source=body` |
| 两处同为整数 1 | `layer=1`，`source=both` |
| 记录头 1、正文 2 | 退出 1，`LAYER_CONFLICT` |
| 两处都没有键 | 退出 1，`LAYER_MISSING` |
| 0 或当前未启用的 15 | 退出 1，`LAYER_INACTIVE` |
| 任一处为 `"1"`、`true`、`null`、`1.0` | 退出 2，`LAYER_TYPE` |

同名 JSON 键报 `DUPLICATE_KEY`，同文档内重复 ID 报 `DUPLICATE_ID`。当前支持的 4.1.128 文件中，PCB 空正文 LINE 表示删除，保留记录且排除其铜线。删除记录不能与活动对象共用 ID。未知编辑版本、删除形式、绘制对象和层表均受阻。只把已核实的层号转到内存中的正文，其余字段和顺序继续参与改版保护。

铜层按原生编号核实。四层示例的层序为 1、15、16、2。板框 POLY 在 11，普通贯通过孔 VIA 不指定单层，按物理叠层和实际孔跨复核。贯通槽盘与定位孔使用多层 12，另核形状、金属化及装配工艺。每面有绘制内容或明确工艺要求时，阻焊、膏或丝印层须启用。无使用需求的空绘图允许保留。

首存和重开分别核对 VIA 的字段。过孔自身出现单层号、额外起止层或未支持的层跨描述时，报 LAYER_SPAN。相邻走线在 adjacent 内各自保留层号。顶面贴片盘要求启用封装顶阻焊，实装机贴还要求顶膏。贯通槽和定位孔要求双面阻焊。无孔贴片盘的回读 hole 只能缺省或为 null。

## 无钻表和混包

[同版核对](../layer_capture.py)对照板源、封装内每个盘的孔属性、设计过孔清单、首存和重开的过孔计数与逐盘回读。三类孔分别为普通过孔、金属化元件孔、非金属化定位孔。在这些证据一致且均为零时，允许没有钻表。缺清单、额外孔槽声明、钻表混版、有应印盘却缺顶膏或铜层错用均会阻断。钻孔图不能代替钻表。绘图和钻表的导出版本、时间戳只供组内一致性比对，仍需核对摘要、层用途与实物图形。仅限明确标为 `4.1.128+synthetic` 的合成格式测试允许整组都无时间戳。

## 验证边界

随包 A、M、B、M4 四份板源均来自 4.1.128。活动 PCB 合计 286 条 LINE 的层号都在正文，M4 的 77 条 VIA 均无单层号。M 和 B 各保留 17 条已删除 LINE。[层号测试](../tests/test_layers.py)在副本中把单层记录移到记录头或同时放入两处，并注入冲突、缺键、重复 ID、错误层表、钻孔和混包反例。**记录头和两处同值均为合成样本。** 跨真实 CLI 版本兼容性待用另一版的原生保存重开、层表、实铜和孔表验证。合成件按 `synthetic` 标记，仅支持读取器复验。
