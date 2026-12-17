# 输入 CSV 约定（schema）

`scripts/forecast_eval.py` 接受单个 CSV 文件，首行为表头，逗号分隔，UTF-8（含 BOM）或 GB18030 编码。

## 1. 列约定

| 角色 | 必需 | 默认自动识别列名（不区分大小写，先精确后忽略大小写） | 显式参数 | 说明 |
|---|---|---|---|---|
| 时间 | 是 | `time`, `timestamp`, `datetime`, `date`, `ts`, `时刻`, `时间` | `--time-col` | 需可解析为日期时间，用于按日/时段分组与持续基线排序 |
| 预测出力 | 是 | `forecast`, `pred`, `prediction`, `predicted`, `predicted_power`, `预测`, `预测值` | `--pred-col` | 数值；缺失/非数值行会被剔除并告警 |
| 实测出力 | 是 | `actual`, `observed`, `obs`, `truth`, `actual_power`, `真实`, `实测`, `实测值` | `--actual-col` | 数值；与预测列不能是同一列 |
| 站点 | 否 | `site`, `station`, `plant`, `farm`, `场站`, `站点` | `--site-col` | 缺失时按单站点 `all` 汇总并给出 info；空站点值归入 `(missing)` |
| 容量 | 否 | `capacity`, `capacity_mw`, `installed_capacity`, `cap_mw`, `装机容量`, `容量` | 无（用 `--capacity-mw` 覆盖） | 逐行生效；无效/缺失行回退；CLI `--capacity-mw` 提供时全局覆盖 |
| 提前期 | 否 | `lead_time`, `lead`, `leadtime`, `horizon`, `提前期`, `预见期` | `--lead-time` 数值声明 | 仅用于口径完整性检查与报告参数 |
| 预测类型 | 否 | `forecast_type`, `type`, `prediction_type`, `source`, `预测类型` | 无 | 如日前/超短期；用于口径完整性检查 |
| 划分 | 否 | `split`, `set`, `dataset`, `subset`, `role`, `数据划分`, `划分` | 无 | 取值识别：`train/training/训练/训练集`、`test/testing/valid/validation/val/eval/holdout/测试/测试集/验证/验证集`；其余记为 unknown 并提示 |
| 特征列 | 否 | 除上述角色列外的所有额外列 | `--feature-cols A,B` 限定 | 用于特征泄漏检查（名称/恒等/高相关） |
| 归一化参数列 | 否 | 特征列中列名匹配 `norm*/normaliz*/scaler*/zscore*`、含 `归一化/标准化/均值/标准差` 的列 | `--norm-cols A,B` 显式指定 | 用于归一化参数是否跨集检查 |

说明：

- 表头重复列名会给出 `CSV_DUPLICATE_HEADER` 警告，取首次出现的列作为角色列。
- 指定了 `--time-col/--pred-col/--actual-col/--site-col` 但列不存在时返回退出码 2。
- 行字段数与表头列数不一致、引号未闭合等畸形 CSV 返回退出码 2。

## 2. 数值与缺失

- 预测值与实测值按 `float` 解析；以下标记视为缺失：空串、`na`、`n/a`、`nan`、`null`、`none`、`-`、`--`、`?`（不区分大小写）。
- 缺失或不可解析的预测/实测行不参与指标计算，汇总为 `VALUE_MISSING_OR_INVALID`（warn）；若没有任何有效样点返回退出码 2。
- 容量列中非正数、非数值或缺失视为无效容量：若组内至少一行有有效容量，缺失行回退 `max(actual)`（info `CAPACITY_ROW_MISSING`）；若全部无有效容量则触发 `CAPACITY_MISSING`（warn）。

## 3. 时间解析

依次尝试：

1. ISO 8601 / `datetime.fromisoformat`（支持 `YYYY-MM-DD`、`YYYY-MM-DD HH:MM[:SS]`、`YYYY-MM-DDTHH:MM[:SS]`、带 `Z` 或 `±HH:MM` 时区；带时区的值换算为 UTC 后去掉时区）；
2. `%Y-%m-%d %H:%M:%S`、`%Y-%m-%d %H:%M`、`%Y-%m-%dT%H:%M:%S`、`%Y-%m-%dT%H:%M`；
3. `%Y/%m/%d %H:%M:%S`、`%Y/%m/%d %H:%M`、`%Y-%m-%d`、`%Y/%m/%d`；
4. `%Y%m%d%H%M`、`%Y%m%d`。

解析失败的行会给出 `TIME_UNPARSEABLE`（error），并从分组与指标中剔除；其余有效行继续计算。按日分组使用解析后的日期（`YYYY-MM-DD`）；时段分组使用解析后的时:分。

## 4. 分组口径

- **按站点**：站点列存在时按站点分组（空值归 `(missing)`）；否则站点列不存在时单组 `all`。
- **按日**：按解析时间的本地日期字符串 `YYYY-MM-DD` 分组（带时区输入已换算 UTC）。
- **按时段**：由 `--window` 定义，逗号分隔的 `HH:MM-HH:MM`，左闭右开；默认四段 `00:00-06:00, 06:00-12:00, 12:00-18:00, 18:00-24:00`。只输出有样点的时段；不落在任何窗口内的样点归入 `outside`。
- 每个分组独立计算全部指标与持续基线（持续基线配对仍先按站点全局时间排序，再按分组取属于该组的样点）。

## 5. 编码与格式

- 编码：先按 UTF-8（含 BOM）解码，失败再尝试 GB18030；空文件、仅表头、无数据行、空表头均返回退出码 2。
- 空行（所有单元格为空/空白）被忽略。
- CSV 解析使用 `csv.reader(..., strict=True)`；每条数据行必须与表头列数一致。

## 6. 示例

```csv
time,site,forecast,actual,capacity,lead_time,forecast_type,temperature,wind_speed
2026-01-01 00:00,S1,21,20,100,24,day_ahead,5.0,9.1
2026-01-01 01:00,S1,24,25,100,24,day_ahead,6.0,8.2
2026-01-02 00:00,S2,48,50,200,4,intraday,4.0,7.0
```

若含 `split` 列，可在每行附加 `train`/`test`/`valid` 等取值；特征列与归一化参数列可按需附加，不添加也不影响核心指标计算。
