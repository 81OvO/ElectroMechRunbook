# 扣钻实铜与走线复核

在包含 `emr.py` 的目录执行。几何检查使用 Shapely 和 NumPy，实测组合为 Shapely 2.2.0、NumPy 2.3.5。缺少依赖时，实铜单测会跳过，`inspect` 会说明缺项并返回 2。命令只读同版文件，不启动编辑器。

```console
python -m pip install -r requirements-geometry.txt
python -B -X utf8 emr.py inspect examples/A/inspect.json --full
python -B -X utf8 emr.py inspect examples/M/inspect.json --full
python -B -X utf8 emr.py inspect examples/B/inspect.json --full
python -B -X utf8 emr.py inspect examples/M4/inspect.json --full
python -B -X utf8 emr.py compare examples/A/inspect.json examples/M/inspect.json
python -B -X utf8 -m unittest discover -s tests -p "test_metal*.py" -v
```

## 看结果

先读整体 `status`、`stages.intake` 的原生严格检查和 `stages.metal.findings`。再用 `--full` 展开实铜证据。以下字段均位于 `stages.metal`。距离为毫米，面积为平方毫米，物理层从顶层 1 开始编号。

| 要回答的问题 | 查看位置 | 判读 |
|---|---|---|
| 哪些端点未连通 | `summary.connected`、`summary.multi`、`summary.opens`，明细 `opens`、`nets`、`terminals` | 分母只计至少两个有名端点的网，单端网另列。即使分子分母相同也可能跨网短接。 |
| 有没有短接或接触风险 | `summary.shorts`、`summary.clearance_contacts`、`summary.incomplete_walls`，明细 `shorts`、`findings` | 一个连通体同时到达异网端点或独立无网盘会失败。近乎零的间隔可能在浮点计算中保留为两片铜，接触诊断仍会失败。不能单凭 `summary.shorts=0` 判定。 |
| 哪两处铜最近 | `clearance.minimum`、`clearance.layer_minima`、`clearance.anonymous_minimum` | 列出网名、层、最近两点及规则余量。仅在同层不同有名网间统计主最小值。没有可比较对象时为 `null`，已短接的混合铜片也无法拆成两个确定网名量距。 |
| 是否重复走线 | `axes.plan`、`axes.cam`、`summary.overlaps` | 前两项分别保留模型和实导线段。能匹配的同一线段对只计一次。正长度精确重合判失败，近重合发警告。 |
| 填充是否吻合 | `artwork.region_screen`、`zones` | 逐层将实导铜区分配给模型填充，核对分片面积和、外框及并集对称差。未声明的正片铜区会报错，仍参与开短路计算。 |

随包样例在上述组合下的实测值如下，最小值按显示精度取舍。片号和等距点的顺序可能随几何库变化。

| 样例 | 多端连通 | 实导直线 | 实钻孔 | 命名铜片 | 同层异网最小净距 mm |
|---|---:|---:|---:|---:|---:|
| A | 4/4 | 37 | 0 | 4 | 0.320000 |
| M | 4/4 | 37 | 0 | 4 | 0.320000 |
| B | 4/4 | 37 | 0 | 4 | 0.320000 |
| M4 | 23/23 | 175 | 77 | 356 | 0.164975 |

例如 M4 顶层的 GND 与 BUS5 相距约 0.164975 mm，减去示例选定的 0.155 mm，名义余量约 0.009975 mm。这一数值未扣除蚀刻和定位偏差。

## 计算方法与边界

1. 从同一份 `gerber.zip` 字节核对摘要并重建图形。支持本例的公制绝对坐标、4 整数位和 5 小数位、直线圆头走线、标准圆形或矩形等闪光、受限圆角矩形及多边形宏、直线闭合的 G36/G37 铜区。按绘制顺序处理正负极性。对未支持的弧线、单位、指令、缺层或有歧义的层集报输入错误。空底层文件可以存在，不能直接缺失底层文件。
2. 按层合并正面积实铜，扣除实钻圆孔与 G85 贯通槽。核对 PTH、NPTH 的类型、位置、孔径和计划重数，附属 Via 钻表仅作交叉核对。无孔设计允许没有钻表。盲埋孔及其他钻铣格式不在此范围。非金属孔切铜会失败。只有完整孔壁接铜见证才作为跨层连接，局部接触单列风险。
3. 按扣钻后铜片建图，再按焊盘给连通体赋网名。模型不补画缺失的铜或孔。仅点接触不计可靠导通。若输入显式声明局部搭接，须验证铜带、切开和绕回路径，只有通过的局部接缝才单列测距，原始接触值保留在 `clearance.raw_minimum`。
4. 实铜布尔运算中的圆形轮廓用弦高目标 0.00005 mm 离散。填充外框按 0.00001 mm 绘图网格筛查，面积和与并集对称差按轮廓周长乘一格筛查，另留浮点噪声限。容差内的局部变化可能漏检。最小净距按扣钻后的多边形边界测量，包含内孔。默认对名义余量 0 至 0.005 mm 的位置预警，低于名义值另列。缺少名义规则时只给几何读数，判为未核完。
5. 近重合要求同层、夹角正弦绝对值不超过 0.01、公共投影大于 0.00002 mm，且投影两端横向偏移均不超过 0.00002 mm。该阈值用于发现几乎重复的直线，不能推断加工精度。

补光灯定位孔的[阻焊外扩](radial.md)单独按开口原语量距。阻焊层中支持的圆闪绘与区域圆弧直接求解，铜层解析器的支持范围见本节第 1 项。

单测会在内存构造独立制造包，覆盖断线、桥接、近重合边界、槽切线、残缺孔环、钻表不一致、漏铜被重复分片抵消等情况。几何筛查保留原生严格报项，不能替代加工公差核对、孔铜质量检验、装配或首件实测。
