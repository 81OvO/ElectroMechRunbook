# 单孔分流与开路检查

`inspect --full --current` 在同一次检查里读取供回端点、过孔和扣钻后的铜岛，再检验给定直流工况。压降和单孔电流分别判定。**模型通过只说明输入假设下的算术和连接关系成立。** 报告始终保留 `release:false`。未启用 `--current` 时沿用原有检查。

## 复跑

从工具根目录运行。检查入口沿用 [几何依赖](../requirements-geometry.txt)。下列前五条使用纯合成试片，后两条读取已有 M4 证据。最后一条刻意令唯一支路开路。

~~~text
python -B -X utf8 emr.py inspect examples/current/three.json --full --current examples/current/pass.json
python -B -X utf8 emr.py inspect examples/current/two.json --full --current examples/current/two-open.json
python -B -X utf8 emr.py inspect examples/current/two.json --full --current examples/current/unequal.json
python -B -X utf8 emr.py inspect examples/current/two.json --full --current examples/current/unknown.json
python -B -X utf8 emr.py inspect examples/current/two.json --full --current examples/current/invalid.json
python -B -X utf8 emr.py inspect examples/M4/inspect.json --full --current examples/current-m4.json
python -B -X utf8 emr.py inspect examples/M4/inspect.json --full --current examples/current-m4-open.json
~~~

| 附表 | 退出 | 在 `stages.current` 核对 |
|---|---:|---|
| [三等孔](../examples/current/pass.json) | 0 | 2 A 分为每孔 2000/3 mA，回路 40000/3 µV。三个单孔故障各剩两孔，每孔 1000 mA，总降 14000 µV |
| [删第三孔](../examples/current/two-open.json) | 1 | 正常每孔 1000 mA，总降 14000 µV。任一开路后总降 16000 µV 仍合格，存活孔 2000 mA，超 600 mA，报 `VIA_OVER` |
| [两孔 1 与 4 mΩ](../examples/current/unequal.json) | 1 | 正常 1600 / 400 mA，总降 13600 µV，v0 超 200 mA。v0、v1 分别开路后总降 20000、14000 µV，各有一孔超 600 mA |
| [缺 v1 电阻](../examples/current/unknown.json) | 1 | `UNKNOWN`，不给出工况数值 |
| [v0 为零阻](../examples/current/invalid.json) | 2 | `INPUT_ERROR`，保留前面的实铜检查 |
| [M4 正常](../examples/current-m4.json) | 0 | 只检查 v6 的合成 1000 mA 工况，回路 8000 µV，未启用逐孔故障 |
| [M4 断路](../examples/current-m4-open.json) | 1 | 唯一支路 v6 开路，报 `OPEN`。此工况的压降与守恒结果留空 |

**合成证据边界。** [三孔清单](../examples/current/three.json)和[两孔清单](../examples/current/two.json)使用独立的 `current-fixture-v1`，仅供以上带附表的入口使用。两层、四端点、三条线的位置完全相同。删孔版只移除 x = 3 mm、y = 2 mm 的过孔，在两层铜图和两张钻表分别删去对应环盘和孔。每版只读取同目录对应的 `synthetic-3.zip` 或 `synthetic-2.zip`，校验摘要、实际解码、扣钻、核验孔壁和连通。报告含 `synthetic:true`、`native_verified:false`、`stages.fixture`。试片没有原生工程、专业版 CLI 严检或制造实绩。可读的[生成程序](../examples/current/generate.py)在内存重建这些 ZIP、清单和附表并逐字节比对。

**M4 边界。** 原生计划 `C4_V33` 的供电从 U1.L2 到 C4.1，回流从 C4.2 经 v6 到内层 2、3，再经 v7 至 U1.N2。这里把两内层视为一个等电位节点，v7 计入共用回路。GND 上不同顶层铜岛的孔不能合并为一束。回路名称只定位端点，示例电流、阻值、工作温度与限值均为合成输入，未测量 M4，也未据此给电容回路指定实际直流负载。

**WM 专用端口。** [方案 A 分镜](DEMO.md)与[附表](../examples/worklight/current-ready.json)使用工具预设的 `WM_USB_PORTS`。VBUS 顶层直连，D1.A 的 GND 回路由 v3 和 v4 分流。另一端经 J1.SH1 共用镀槽返回。两种附表的整板检查都应退出 1，保留四处阻焊不足。只降低限值时另报两条单孔超限。

## 编制 current-v1 附表

用[M4 样例](../examples/current-m4.json)查看完整字段。附表只在 `inspect --full` 后提供一次。使用 UTF-8 JSON，保留数值类型，拒绝重复键、未识别字段、非有限值、布尔型冒充数字和单位混用。

| 字段 | 约定 |
|---|---|
| `board`、`revision`、`proof_sha256`、`archive_sha256` | 对应本次板名、修订、原生 proof.json 和制造 ZIP 的 SHA-256。两层合成试片改用试片清单原始字节的 SHA-256 作为 proof，另核 ZIP。附表的原始摘要见 `input_sha256` |
| `units` | 必须完整声明 `length=mm`、`current=mA`、`voltage=uV`、`resistance=uohm`、`temperature=degC` |
| `loop`、`supply`、`return` | 唯一命中的计划回路。两侧各填网名 `net` 和有序的两个物理盘 ID `pads`，依次匹配计划的 power 和 ground。还要匹配端点归网、单层无孔实铜、完整接入和连通组件 |
| `bundle.path`、`at`、`bus_layers` | 选择 `supply` 或 `return` 及其一个近端物理盘，列出公共节点所在的板内物理铜层序号，从顶层 1 起严格递增。另一侧须为单层直连 |
| `bundle.vias` | 每个支路包含唯一 `id`、实钻中心 `xy_mm`、物理层跨 `span`。v0、v1 等是本版板图 vias 顺序从零起算的制造核验 ID。只支持金属化圆形通孔。单次 1 至 64 孔 |
| `bundle.common_via` | 除下述 WM 专用情景外，若另一端盘未直接接到公共节点，须填唯一共用孔 ID 并把它计入该侧共用电阻。不得同时算为孔束支路。直接接入时省略 |
| `bundle.common_slot` | 仅 WM 的指定回流情景必填 `J1.SH1`，与 `common_via` 互斥。镀槽计入共用回阻，不算支路，未验证共用槽开路 |
| `bundle.assume_equipotential` | 只在明确为 true 时计算。假设公共面和近端可各按等电位处理，只有指定负载取流。多层公共面还须有设计平面依据和相同孔集 |
| `temperature_degC`、`resistance_source`、`limit_source` | 工作温度与非空的阻值、适用限值来源。来源文字由输入方提供，工具没有核实对应的外部试验、规格或温度降额 |
| `load_mA`、`budget_uV`、`limit_each_mA` | 给定正负载电流、回路压降上限和所有支路共用的单孔电流上限。等于上限算合格 |
| `common_uohm`、`via_uohm` | 共用供电、回流和串联接触电阻分别填 `supply`、`return`、`contacts`，各计一次。每个支路按 ID 填工作温度下含该孔引线、孔壁和独占接点的总电阻。电阻均须为正 |
| `drop_one` | true 逐个移除一个孔束支路并重算，false 只算正常。未模拟共用段、多孔同时开路或动态故障 |

工具逐层从实际扣钻铜岛复核完整孔壁。近端岛的全部过孔必须与所报支路集合一致，每支都要接至相同公共岛。已同岛旁路、混岛、漏孔、额外共享节点、网络短接器、跨层焊盘、网状铜面等超出这一模型时拒绝计算。网状电阻分布需要独立节点求解。输出 `evidence` 记录端点、支路、层跨、钻序和各层铜岛。岛号只在该次重建的单个网络内有效，`root` 对应实铜检查中的连通组件。

## 计算和拒绝条件

每个工况只对存活集合计算。令每支电导 Gᵢ = 1/Rᵢ，分流 Iᵢ = I × Gᵢ / ΣG，回路总降 ΔU = I × (R共 + 1/ΣG) / 1000，输入 mA 和 µΩ 时输出 µV。工况的 `branches` 逐孔列坐标、电流、超限量和判定，`failed`、`survivors` 标明开路和存活孔。用有理数逐项核对 ΣIᵢ = I 后再显示近似小数。精确输入见 `assumptions.exact`，输出的 `*_exact` 字符串给出整数或分数。为限制极端输入和逐孔重算的输出规模，非零数的首位有效数字所处十进制指数须在 −24 到 24 间，最多 36 位有效数字。

- 退出 0 表示本次启用的检查没有拒绝项，原有警告仍应复核。
- 退出 1 保留已算出的所有故障工况。单孔与回路分别报 `VIA_OVER`、`DROP_OVER`。开路报 `OPEN`，守恒异常报 `KCL`。缺证报 `UNKNOWN`，错版或实体不符报 `MISMATCH`，拓扑超范围报 `OUT_OF_SCOPE`。缺值不补零。
- 退出 2 表示附表格式、参数或单位错误。供回路径与过孔绑定失败时不能凭一张自报电阻表得出通过结论。

原生记录、孔径和名义铜图无法给出实际镀厚、制造偏差、接点变化、温度和持续时间的影响。还需独立的四线压降、热测与相应首件验证。

~~~text
python -B -X utf8 examples/current/generate.py
python -B -X utf8 -m unittest discover -s tests -p test_current.py -v
~~~
