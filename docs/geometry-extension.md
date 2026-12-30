# 混合装配几何与孔槽核验

本扩展通过 `plan.json` 中的 `"geometry": "land-v1"` 启用，沿用 [inspect-v1 输入包](intake.md) 和 `emr.py inspect`、`compare`。原有板例保持原来的输入格式。

**验证范围仅限离线格式与名义几何。** [缩样生成器](../examples/geometry/fixture.py) 独立生成模拟的原生记录、回读、网表、坐标、Gerber 和钻表。它只构造读取器测试输入，生成的工程不能作为设计稿或制造资料。证据脚本明确禁止执行，版本标有 `+synthetic`，检查报告标记 `synthetic: true`、`release: false`。这些样件不能证明真实专业版 CLI 的孔槽序列化、严格检查、保存重开或跨版本兼容性。真实工程仍须记录同版 CLI 命令、输入、原报、输出和返回状态，按实导资料核对字段与工艺。

## 从零复现

在工具目录执行。先准备 [几何依赖](../requirements-geometry.txt)，把三个目的目录替换为各自全新的空闲路径。生成器遇到已存在的目录会停止。测试运行时使用临时目录。

~~~sh
python -B -X utf8 examples/geometry/fixture.py P ../coupon-P
python -B -X utf8 examples/geometry/fixture.py M ../coupon-M
python -B -X utf8 examples/geometry/fixture.py D ../coupon-D
python -B -X utf8 emr.py inspect ../coupon-D/inspect.json --full
python -B -X utf8 emr.py compare ../coupon-P/inspect.json ../coupon-M/inspect.json
python -B -X utf8 emr.py compare ../coupon-M/inspect.json ../coupon-D/inspect.json
python -B -X utf8 -m unittest discover -s tests -p "test_geometry*.py" -v
~~~

| 缩样状态 | 电气铜盘 | 逻辑端 | 实装位号 | 顶膏窗 | 顶面 / 底面阻焊窗 |
|---|---:|---:|---:|---:|---:|
| P | 26 | 25 | 3 | 17 | 28 / 6 |
| M | 33 | 31 | 6 | 24 | 35 / 6 |
| D | 33 | 31 | 3 | 17 | 35 / 6 |

三份输入独立生成，无可核验的父子保存历史。P 到 M 的 J2 沿 +X 移 2.54 mm，另增 Q2、R8、C7。D 保留 M 的铜、孔和位置，撤下三件，逐盘抑制 Q2.E1、Q2.E2、Q2.C、R8.1、R8.2、C7.1、C7.2 共 7 窗。缩样没有完整产品功能，数量仅适用于这三份输入。

## 输入约定

- 显式声明两层、顶面放置、矩形板框、直线走线。尺寸和位置为整数微米，`pose` 是锚点 X、Y 和逆时针角度，限 0、90、180、270 度。图元的局部 `at`、`size` 和 `slot` 随封装一起转动，绝对 `pads[].rect` 按转后的外接矩形另列。盘宽高和钻槽宽高在板模型里保留局部值，`poly` 为变换后的轮廓。API 显示值按 0.1 mil 对照，铜几何采用已由原生数据和计划交叉核对的尺寸。
- `edge` 限制铜和钻边到板框，`hole_gap` 限制孔间净距，`npth_gap` 限制非金属化孔到铜，`annular` 限制槽环及名义过孔环，`gap` 为铜间距，`mask` 为阻焊单边外扩。全部限值由计划指定，示例值只用于测试。两层通孔过孔沿用 `via`、`drill` 和 `vias`。含任意铜面、跨层盲埋孔、单独封装图元、任意旋转或差分回流任务的输入超出该格式。
- `parts` 每个物件声明 `ref`、`template`、`footprint`、`mpn`、`value`、`pose`、`box`、`locked`、`fit`、`first`、`pins` 和 `locators`。`first` 为全量贴片表的首盘坐标索引。每个电气盘独立指定 `id`、`terminal`、`net`、`at`、`size`、`shape` 和 `process`。形状包括矩形 `rect`、圆 `circle`、矩圆 `oval`。手焊槽另加 `slot`，给出包含两端圆弧的总宽、高。只有实装 TOP 盘能指定 `paste_inset_um`，按每边内缩整数微米，默认 0，两倍内缩量必须小于短边。以 600 × 700 µm 的矩形盘为例，单边内缩 50 µm，膏窗为 500 × 600 µm。
- 未连接的物理盘在原生脚网中保留空 `net`，计划另有 `isolation`，取 `NC/位号.盘号` 或 `OPEN/位号.盘号`。原理图回读必须为 `noConnect=true`，此盘不得进入标网导线、网表的网络集合或计划走线。扣钻铜图中用该独立标识检测误接，无公共 NC 网。其它逻辑端各自需有标网导线，单端网沿用原有边界记录。
- 机贴窗按盘核对。TOP 且 `fit=true` 才要求印膏，禁印盘在原生与首存、重开回读中都应有足以消去整窗的负膏扩展。实际 CAM 另查残膏、漏窗、错位和轮廓。暂只接受一盘一窗。顶底面工艺扩展要求各自两侧同值，适用开窗面由盘类型决定。孔、边、塞孔、钢网厚度、套准或加工偏差没有实测保证。

| `template` | 物理与电气约定 | 装配约定 |
|---|---|---|
| `usb-c-12` | A1+B12 与 B1+A12 接地，A4+B9 与 B4+A9 接 VBUS，A5、B5 各接 CC1、CC2。B8、B7、A6、A7、B6、A8 各自 NC。SH1 至 SH4 四个金属化槽逐个接地，两个 Ø0.60 mm 定位孔不进入电气盘表 | 12 个 TOP 盘机贴，4 个 HAND 槽补焊。同一位号同时保留机贴行和逐盘手焊列表。定位孔及槽均需两面开阻焊，禁印膏 |
| `dual-emitter` | E1、E2 都接 GND，同属原理图端 E。C 独立。原理图、JLCEDA.net 及 Protel2.net 按两个逻辑端核对，PCB 回读、PAD_NET、坐标和扣钻实铜逐一核三个物理盘 | 3 个 TOP 盘随实装状态一起切换，DNP 仍须逐盘验铜与禁膏 |
| `probe-5` | 1 至 5 依次为 V33、SWDIO、GND、SWCLK、NRST，沿 +X 每隔 2540 µm 一盘 | PROBE，顶面无孔、无膏、无料号，必须列入 `profile.assembly.non_bom_features`。不占实装或 DNP 件数 |
| `smd` | 每个物理盘对应一个逻辑脚，未连接盘单独声明 | TOP，按 `fit` 确定实装和禁膏 |

### 合成原生记录

封装内 PAD 对贴片盘使用层 1、`hole=null`，对槽孔和定位孔使用层 12。壳槽以 `plated=true`、`hole={holeType:SLOT,width,height}` 及矩形或矩圆外盘表示。定位孔以 `plated=false`、`hole={holeType:ROUND,width,height}` 和 `defaultPad=null` 表示，无 PAD_NET 及电气网。尺寸用 mil，孔和盘均居中，额外孔偏移、独立转角、未知 PAD 字段或分层异形盘会阻断检查。电气盘回读在 `detail`，孔型与尺寸在 `hole` 数组。定位孔单独保存在 `after[].locators`，按元件 ID 加局部 PAD ID 对应。本段描述可复测的合成输入约定，真实 CLI 字段待逐项取证。不得为通过检查删孔、并盘、去除保护或跳过实导文件。

## 读报告

1. `stages.intake.geometry_check` 的 `terminals` 从逻辑端回查每个铜盘，`processes` 给出 TOP、HAND、PROBE 和 DNP 各自盘号，`locators` 单列无电气端的孔。全量 `pnp.csv` 与 `mil.csv` 保留所有位号，`placement.machine` 列出应机贴件，`placement.hand` 列出补焊盘。可另附 `native/machine.csv` 并纳入摘要，按 UTF-16LE 制表分隔全量毫米坐标的机贴子集逐格比对。缺表时 `machine_verified=false`，未证实际派装。
2. `stages.metal.mechanical` 保留钻表两端、刀径、金属化属性、接铜层和几何差值。GKO 板框要求四条中心线与原生轮廓一致。孔边用整段钻轴到目标的净距减半径，越界值为负。逐面从矩形或矩圆铜闪光与实际 G85 端点复算槽环。扣钻后，两层都要找到完整的孔壁边界才可建立该处连接，NPTH 不能提供电气连接。孔壁镀厚和真实连续性仍需独立验收。
3. `stages.assembly.inventory` 保留逐窗中心、轮廓及归属。定位孔有独立机械开口归属，无虚构电气网络。把 M 的膏层换入 D 会命中 7 个 DNP 窗。把 F1.1 窗挪到 Q2.E2，顶膏总数仍为 17，报告应同时给出漏印和禁印残膏。丝印只查实导墨迹覆盖及空层，字形、朝向含义与可读性需另核。
4. [正反测试](../tests/test_geometry_lands.py) 对变异输入重新计算文件和回读摘要，再检查插错的实际几何、网表或开窗。摘要只保证所给文件的对应关系，无法独立证明来源。检查通过只限声明的数据与规则，未覆盖的制造工艺、真机重开、首件和安全判断仍需后续验证。
