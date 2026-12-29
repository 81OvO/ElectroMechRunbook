# 用 `fit` 核对开孔、顶盖和螺柱

从工具根目录运行。只需 Python 标准库。命令只读文件，其他命令可独立使用。

```sh
python -B -X utf8 -S emr.py fit examples/fit/old-opening.json
python -B -X utf8 -S emr.py fit examples/fit/moved.json
```

第一条应退出 1，第二条应退出 0。两次都读取同一组 [A 版](../examples/A/native/readback.json) 和 [M 版](../examples/M/native/readback.json) 的原生重开记录。J1 是顶面四个裸触点。假设检具沿顶窗直进直退，移动触点后继续用旧窗，检具会超出右边缘 **1.94 mm**。窗心也右移 2.54 mm 后，最小边隙恢复到 0.60 mm，比要求多 0.20 mm。

## 先看几何差值

检查入口为 `python -B -X utf8 -S emr.py fit`，后面加表中输入。顶窗用的检具、外壳和落板位置均为模型假设。后三组只用合成尺寸，对应原立项的三类变化。它们没有给 A 或 M 增加高件或安装孔。

| 输入 | 退出码 | 应读到的结果，单位 mm |
|---|---:|---|
| [examples/fit/old-opening.json](../examples/fit/old-opening.json) | 1 | J1 偏心 2.54，最小边隙 −1.94，距 0.40 要求还差 2.34 |
| [examples/fit/moved.json](../examples/fit/moved.json) | 0 | J1 居中，X、Y 边隙均为 0.60 |
| [examples/fit/side-shift.json](../examples/fit/side-shift.json) | 1 | 显示板侧插 J8 在壳 Y 方向偏 1.50，最小边隙 −0.60 |
| [examples/fit/side.json](../examples/fit/side.json) | 0 | 右侧壁窗心由 (12.10, 6.00) 改为 (13.60, 6.00)，最小边隙 0.60 |
| [examples/fit/tall.json](../examples/fit/tall.json) | 1 | 电源板 C7 顶到盖内面以上 0.60，距 0.80 要求还差 1.40 |
| [examples/fit/lid.json](../examples/fit/lid.json) | 0 | C7 高度由 12.10 改为 10.30，最小净空 1.20 |
| [examples/fit/misaligned.json](../examples/fit/misaligned.json) | 1 | 控制板 H1、H3 各偏 0.50、0.60，均超出 0.20 容差 |
| [examples/fit/locked.json](../examples/fit/locked.json) | 1 | 四对同心，P1 相对锁定位置移动 (−0.40, +0.30) |
| [examples/fit/mounts.json](../examples/fit/mounts.json) | 0 | 恢复 H1 与 P1，未锁的 P3 随 H3 同移，四对同心且保留锁定 |
| [examples/fit/unknown.json](../examples/fit/unknown.json) | 1 | J8 方向和 C7 高度待核，U3 仍得到净空 5.25 |

`status` 为 `pass` 才退出 0。冲突或存在待核项时为 `fail`，退出 1。先看 `summary` 中的各状态计数，再按 `checks` 的 `ref` 或 `hole` 和 `post` 找对象。每行 `reasons` 给出原因。数据格式、摘要或引用错误退出 2。以下是名义尺寸的复核图，未按比例绘制。

```text
J1 顶视，壳 X 向右，窗与检具的 Y 中心都为 6.20

旧窗       4.53 |───────── 9.73 ─────────| 14.93
M 版检具           7.67 |─────── 12.27 ───────| 16.87
新窗              7.07 |──────── 12.27 ────────| 17.47

C7 所在点 (30, 9) 的剖面，壳 Z 向上

15.60    增高件顶点
15.00 ─────────────────── 盖内面
14.20 ··················· 预留 0.80 后的上限
13.80    修订件顶点
 3.50 ─────────────────── 板顶面
```

| 孔 / 柱 | 原柱心，壳 XY | 改孔后孔心，壳 XY | 保留锁定的改法 |
|---|---|---|---|
| H1 / P1 | (36, 7) | (35.6, 7.3) | 保持 P1，将 H1 恢复为板坐标 (3, 4) |
| H3 / P3 | (20, 7) | (20, 7.6) | 保持 H3，将 P3 调至壳坐标 (20, 7.6) |

## 用自己的尺寸复核

任选上表文件为起点。UTF-8 JSON 顶层保留 `schema` 为 `fit-v1`、`unit` 为 `mm` 及 `frame`。可加 `description` 注明假设。按需组合 `opening`、`lid`、`mounts`，至少保留一项。长度及坐标取绝对值不超过 100000 的数值，最多六位小数。尺寸和已知高度须大于零，最低留隙及公差可为零。输入的位数不表示回读、加工或量测精度。

从板顶面看，X 向右，Y 向上，Z 指向顶盖。`frame.origin` 是板顶面原点在壳内的 [X, Y, Z]。`frame.rotation` 取整数 0、90、180 或 270 度。先绕 +Z 逆时针旋转，再加原点平移。示例侧板旋转 90° 后，板上 +X 映至壳 +Y，板上 −Y 映至壳 +X。

### 开孔

- `ref` 和 `panel` 标识接口与面板。`before`、`after` 是移动前后插接轴上的板坐标 [x, y, z]。以原生回读为准时，用下述 `native` 替代这两个字段。
- `direction` 是从板侧向外看的插接方向，`normal` 是壳侧外法线。支持 ±X、±Y 和 +Z。方向转到壳坐标后不符报 `direction_mismatch`，缺方向或填 `null` 报 `unknown_direction`，两者都不推算边隙。
- `old_window` 与 `window` 分别为旧窗心和本次窗心，`size` 是净窗全尺寸。壳的 ±X 面用 [Y, Z]，±Y 面用 [X, Z]，顶面用 [X, Y]。`envelope` 取全插拔行程的最大矩形外廓。侧插填横宽与竖高，顶插按板 X、Y 填全尺寸，转 90° 或 270° 时程序交换两边。
- `delta` 等于当前投影减窗心，`offset` 是径向偏心，须不大于 `tolerance`。逐轴边隙为 (净窗尺寸 − 包络尺寸) ÷ 2 − |偏差|。最小值 `gap` 须不小于 `clearance`。`margin` 为最小值减要求，`shortfall` 为短缺量。`suggest_window`、`suggest_size` 给出居中位置及居中后的最低尺寸。
- `checks` 中的开孔行按当前窗判断。子项 `before` 复核原接口配旧窗，`reuse` 复核新接口配旧窗，供比较。`board_shift` 沿板 XYZ 计，`window_shift` 沿开孔平面两轴计。

[原生请求](../examples/fit/moved.json) 的 `native.before` 与 `native.after` 各自用相对目录、版号和 `proof.json` 的 SHA-256 关联同板两次记录。适配器只处理这类 `native-v1` 顶面未旋转矩形裸触点阵列。复核工程文件、保存与重开摘要、父版关系、计划及回读摘要，并比对板框、位号、脚网和各盘位移。锚点取 `readback.json` 的 `after.position`，从 mil 乘 0.0254 转成 mm，再量化至 0.001 mm 核对计划。A 为 (7.73, 3.20)，M 为 (10.27, 3.20)。盘心另按回读的 0.1 mil 步长对照。这项检查不重新运行 EDA，也不重做电气或制造验收。

### 顶盖

`lid.z` 为盖内面绝对高度，`clearance` 为最低留隙。`parts` 每行给位号 `ref`、板侧检查点 `xy`、相对板顶面的装配高度上界 `height`。净空等于盖内面 Z 减板面 Z 再减装配高度。缺高度或填 `null` 记 `unknown_height`，其余位号继续计算。`summary.lid_min` 汇总已知件的最小净空和所有并列位号，`complete` 为假时仍有高度待补。

### 孔柱与锁定

将原版配对、坐标系、容差和是否锁定单独保存为[基准文件](../examples/fit/reference/mounts.json)。在 `mounts.reference` 引用相对路径与已核定的 SHA-256。基准由使用者独立保管。若同时替换文件及所信任的摘要，仅凭新输入无法证明原锁定保留。

`pairs` 各行只填 `hole`、`post`、板侧孔心 `xy`、壳侧柱心 `post_xy`。配对必须完整且唯一。径向偏心按壳内孔心减柱心求长，判定直接比较平方值。原版 `locked` 为真时，柱心相对基准的 `lock_delta` 两轴都必须为零。锁定柱先恢复原位，再按 `suggest_hole_xy` 反算板侧孔心。可调柱允许在移孔和按 `suggest_post_xy` 移柱之间择一复核。

**实物仍需复核。** 另核壳体基准、运动轨迹、壁厚和圆角、卡扣及线束干涉、内筋、板翘、孔径与螺钉配合、装配公差和首件测量。模型没有验证原三款产品，也不能据此判定可加工、可装机或安全使用。
