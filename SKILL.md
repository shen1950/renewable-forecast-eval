---
name: renewable-forecast-eval
description: "对风电/光伏出力预测结果与实测数据（CSV）计算评测指标（MAE、RMSE、nRMSE、准确率、合格率、MAPE 零值保护、Bias、相关系数、持续预测基线 skill score、可选方向性/混淆矩阵）并按站点/日/时段分组汇总，同时用启发式规则检查数据泄漏与口径缺失（时间陈旧/乱序/重复、训练测试交叉、特征疑似含实测或未来信息、归一化参数跨集、容量/提前期缺失），输出中文问题清单与 JSON/Markdown 报告；当用户要求评估风光功率预测精度、算预测准确率/合格率、对比持续基线、检查预测评测是否存在数据泄漏或口径问题时使用。不触发于训练预测模型/调参本身、天气数值预报模式运行、单纯的数据清洗或格式转换（非 CSV 的 Excel/数据库/图片不直接处理）、以及替代电网/合同方对考核口径的最终裁定。"
---

# 风光出力预测评测（renewable-forecast-eval）

给风电/光伏发电出力预测结果与实测数据，计算常用考核指标并做防数据泄漏检查。所有脚本仅用 Python 3 标准库，只读输入 CSV，不修改原始数据。

> 路径说明：下文 `<skill_dir>` 指本 `SKILL.md` 所在目录，脚本与参考文件均按相对路径引用。
> **所有泄漏/口径检查都是启发式初筛，不是数据或模型的判决**；每条命中都要结合业务时点与原始记录人工确认。

## 何时用 / 何时不用

| 场景 | 是否使用 |
|---|---|
| “帮我算这份风功率预测的 MAE/RMSE/准确率/合格率” | 使用 |
| “按站点/日/时段分别看预测误差，和持续预测基线比一比” | 使用 |
| “这份训练/测试拼接数据有没有时间交叉、特征泄漏、归一化跨集” | 使用 |
| 合成序列自测（完美预测、持续基线对比、退出码） | 使用 |
| 训练/调参预测模型、生成预测结果本身 | 不使用（本 Skill 只做评测） |
| 单纯的数据清洗、缺失插值、格式转换 | 不使用（请先用专门的数据处理流程） |
| 非 CSV 输入（Excel/数据库/图片/二进制） | 不使用（请先导出为 CSV） |
| 替代当地电网/交易中心/合同方对考核口径或结算的最终裁定 | 不使用（本 Skill 仅给参考口径与计算） |

## 工作流

### 1. 确认输入与口径

先确认（用户已说明就直接继续，不要反复追问）：

- 输入 CSV：首行表头，必须包含时间、预测出力、实测出力三列；
- 时间列：`--time-col` 指定，省略时自动识别 `time/timestamp/datetime/date/ts/时刻/时间`；
- 预测/实测列：`--pred-col` / `--actual-col` 指定，省略时自动识别 `forecast/pred/prediction`、`actual/observed/obs` 等；
- 容量：优先 `--capacity-mw <MW>` 或 CSV 的容量列（容量列逐行生效，`--capacity-mw` 覆盖全局）；都没有时回退 `max(actual)` 并给出 `CAPACITY_MISSING` warn；
- 站点：`--site-col` 指定，省略时自动识别 `site/station/plant` 等，没有则按单站点 `all` 汇总并给出 info；
- 预测类型/提前期：CSV 中可选 `forecast_type`、`lead_time` 列；也可用 `--lead-time` 声明数值。缺失时给出提醒（提前期为 warn）；
- 额外列：未识别为角色列的列默认当作特征列参与泄漏检查；可用 `--feature-cols` 限定，用 `--norm-cols` 显式指定归一化参数列。

### 2. 运行评测脚本

```bash
python "<skill_dir>/scripts/forecast_eval.py" data.csv --capacity-mw 100 --out-md report.md --out-json report.json

python "<skill_dir>/scripts/forecast_eval.py" data.csv \
  --capacity-mw 100 --site-col site --pred-col forecast --actual-col actual \
  --accuracy-thresholds "0.05,0.10,0.15,0.20,0.25" \
  --window "00:00-06:00,06:00-12:00,12:00-18:00,18:00-24:00" \
  --direction --out-md report.md --out-json report.json

python "<skill_dir>/scripts/forecast_eval.py" data.csv --capacity-mw 100 --json --quiet --fail-on warn
```

常用参数（完整参数见 `--help`）：

| 参数 | 默认 | 说明 |
|---|---|---|
| `input`（位置参数） | 必填 | 输入 CSV 路径 |
| `--capacity-mw FLOAT` | 无 | 额定容量（MW）；提供时覆盖容量列 |
| `--time-col` / `--pred-col` / `--actual-col` / `--site-col NAME` | 自动识别 | 显式指定对应列；指定的列不存在返回退出码 2 |
| `--feature-cols A,B` | 所有未识别角色的额外列 | 只把这些列当作特征做泄漏检查 |
| `--norm-cols A,B` | 按列名启发式识别（norm/scaler/zscore/归一化/标准化等） | 显式指定归一化参数列 |
| `--lead-time FLOAT` | 无 | 声明提前期数值（小时等），用于口径完整性；也可由 `lead_time` 列提供 |
| `--accuracy-thresholds LIST` | `0.05,0.1,0.15,0.2,0.25` | 合格率阈值，容量比例（0,1]，逗号分隔 |
| `--window LIST` | `00:00-06:00,06:00-12:00,12:00-18:00,18:00-24:00` | 时段分组定义，`HH:MM-HH:MM`，逗号分隔，左闭右开；不在任何窗口的行归入 `outside` |
| `--mape-zero-eps FLOAT` | `1e-9` | MAPE 零值保护：`abs(actual) ≤ eps` 的样点不参与 MAPE |
| `--direction` | 关 | 启用方向性准确率与三类混淆矩阵（相对上一时点实测的变化方向） |
| `--direction-deadband FLOAT` | `0.01` | 方向性 deadband（容量比例），绝对变化不超过该值判为 `flat` |
| `--json` | 关 | 标准输出打印 JSON 而非 Markdown |
| `--out-json PATH` / `--out-md PATH` | 不写文件 | 写出 JSON / Markdown 报告（自动创建父目录） |
| `--quiet` | 关 | 不向标准输出打印正文（仍写文件与返回退出码） |
| `--fail-on error\|warn\|info\|never` | `error` | 退出码阈值：存在 ≥ 该严重度的发现返回 1；`never` 恒返回 0 |

### 3. 读取与汇报结果

1. 先看 `summary.verdict`（`pass` / `attention` / `fail`）与 `summary.severity_counts`。
2. 汇报整体指标：MAE、RMSE、nRMSE、准确率、Bias、MAPE（含被排除的零值样点数）、相关系数；有容量时附带各阈值合格率。
3. 汇报基线对比：`persistence.skill_score = 1 - MSE_model / MSE_persistence`（持续基线 = 同站点按时间排序的上一时点实测值，配对样点集与模型同一子集）；同时说明 `n_pairs`。skill_score > 0 表示优于持续基线，= 0 持平，< 0 更差；持续基线 MSE 为 0 时无法定义（输出 null）。
4. 汇报分组：按站点、按日、按时段（`--window` 定义）；`--direction` 时附带方向准确率与混淆矩阵（行=实际方向，列=预测方向，类别 `up/flat/down`）。
5. 泄漏与口径发现按严重度 `error → warn → info` 列出：规则 ID、严重度、位置（行号/列名/站点）、说明、建议；强调 `heuristic: true` 需人工确认。
6. 用户追问公式或口径依据时，引用 `<skill_dir>/references/metrics.md`；追问规则误报时引用 `<skill_dir>/references/leakage-rules.md`。

### 4. 常见调参

- 站点容量不同：保留 CSV 容量列，不要用全局 `--capacity-mw` 覆盖；阈值按每行自带的容量换算。
- 只看白天光伏：用 `--window "06:00-18:00"`（具体时段按当地日照/考核口径调整），窗口外样点计入 `outside` 且不进入该时段分组。
- 特征列很多但不希望被自动当特征：用 `--feature-cols` 限定；列名像归一化参数但其实是普通特征时，用 `--feature-cols` / `--norm-cols` 明确边界。
- 想降低零值对 MAPE 的影响：调大 `--mape-zero-eps` 或改用 MAE/nRMSE/合格率作为主指标。
- 方向性太平凡（多数样本判为 flat）：调小 `--direction-deadband`；噪点多则调大。

## 指标速览

| 指标 | 定义（本工具口径） |
|---|---|
| MAE | `mean(abs(forecast - actual))` |
| RMSE | `sqrt(mean((forecast - actual)^2))` |
| nRMSE | `RMSE / 容量`（展示为百分比 `nRMSE_pct = 100 × nRMSE`） |
| 准确率 | `1 - nRMSE`（`accuracy_pct = 100 × accuracy`），基于 RMSE 口径 |
| 合格率 | 误差 `abs(forecast - actual) ≤ 阈值 × 容量` 的样点占比；按 `--accuracy-thresholds` 逐个阈值输出 |
| MAPE | 对 `abs(actual) > eps` 的样点 `mean(abs(e)/abs(actual)) × 100%`；零/近零实测值样点计数排除 |
| Bias | `mean(forecast - actual)`；`bias_pct_cap = 100 × Bias / 容量` |
| 相关系数 | forecast 与 actual 的 Pearson r；任一方差为 0 时无定义（null） |
| skill_score | `1 - MSE_model / MSE_persistence`（配对样本上计算）；另有 `rmse_skill_score = 1 - RMSE_model / RMSE_persistence` |
| 方向性 | 以同站点上一时点实测为基准，`Δactual` 与 `Δforecast` 分别按 deadband 分为 `up/flat/down`，统计方向准确率与 3×3 混淆矩阵（可选） |

公式、常见行业口径与地区/标准差异的说明见 `<skill_dir>/references/metrics.md`。

## 泄漏与口径规则速览

| 类别 | 规则 ID | 默认严重度 |
|---|---|---|
| 时间 | `TIME_UNPARSEABLE`(error)、`TIME_DUPLICATE`、`TIME_OUT_OF_ORDER`(warn) | 见左 |
| 训练/测试 | `SPLIT_TIME_OVERLAP`(error)、`SPLIT_UNKNOWN_VALUES`(info) | 见左 |
| 特征泄漏 | `FEATURE_TARGET_LEAK`、`FEATURE_HIGH_CORR_ACTUAL`(warn)、`FEATURE_MATCHES_ACTUAL`(error) | 见左 |
| 归一化 | `NORM_PARAM_CROSS_SPLIT`(warn)、`NORM_PARAM_SPLIT_DEPENDENT`、`NORM_PARAM_UNVERIFIED`(info) | 见左 |
| 口径缺失 | `CAPACITY_MISSING`、`LEAD_TIME_MISSING`(warn)、`CAPACITY_ROW_MISSING`、`LEAD_TIME_ROW_MISSING`、`FORECAST_TYPE_MISSING`、`SITE_MISSING`、`SITE_MISSING_VALUE`(info) | 见左 |
| 数据异常 | `FORECAST_IDENTICAL_TO_ACTUAL`、`VALUE_MISSING_OR_INVALID`、`VALUE_NEGATIVE`、`VALUE_EXCEEDS_CAPACITY`、`CSV_DUPLICATE_HEADER` | warn |

每条规则的含义、触发条件、位置格式与误报风险见 `<skill_dir>/references/leakage-rules.md`。

## 输出格式

- **JSON**（`--json` / `--out-json`）：顶层 `schema`（`renewable-forecast-eval.report`）、`schema_version`、`tool`、`generated_at`、`parameters`、`summary`、`overall`、`by_site`、`by_day`、`by_time_window`、`findings`、`by_rule`、`disclaimer`。每个指标块含 `n`、`mae`、`rmse`、`nrmse`、`nrmse_pct`、`accuracy`、`accuracy_pct`、`bias`、`bias_pct_cap`、`mape`（及 `mape_valid_n`/`mape_zero_n`）、`correlation`、`capacity_mw`、`qualified_rates`/`qualified_rates_pct`、`persistence`、可选 `directional`。每条 finding 含 `rule_id`、`severity`、`category`、`title`、`location`（`rows`/`column`/`site` 等）、`message`、`suggestion`、`heuristic: true`，部分带 `detail`。
- **Markdown**（默认标准输出 / `--out-md`）：总体结论、口径说明、整体指标、按站点、按日、按时段、合格率、持续基线对比、可选方向性、问题清单表与免责声明。
- 行号为**数据行号（从 1 开始，不含表头）**；持续时间以输入时间戳原样解析（带时区的 ISO 时间会换算为 UTC 再去掉时区）。

完整字段与报告解读见 `<skill_dir>/references/report-interpretation.md`；CSV 约定见 `<skill_dir>/references/csv-schema.md`。

## 退出码

| 退出码 | 含义 |
|---|---|
| `0` | 评测完成，且没有达到 `--fail-on` 阈值的发现（默认 `--fail-on error`） |
| `1` | 评测完成，存在严重度 ≥ `--fail-on` 的发现 |
| `2` | 参数或输入错误（文件不存在、CSV 为空/缺列/畸形、无可评测样点、阈值/窗口/容量非法等） |

## 限制与边界

- **纯标准库**，只处理 CSV 文本表格；不做 Excel/数据库/二进制格式解析。
- **启发式可能误报/漏报**：特征名关键词、相关度、归一化参数、时间重叠都只是线索；例如 `observed_temp` 这类在预报时刻已知的观测特征可能被 `FEATURE_TARGET_LEAK` 提醒，需要人工确认。
- **持续基线是 1-step 口径**：使用同站点按时间排序的上一时点实测值，不考虑提前期长度；多步提前期场景请自行改用对应滞后的基线。
- **正常化参数跨集检查**只依据“疑似归一化参数列在 split 间的取值形态”，无法证明统计量来源，需人工复核。
- **容量缺失时的回退**（`max(actual)`）只用于临时参考，nRMSE/准确率/合格率在回退口径下不能直接对外报考核结果。
- **考核口径差异**：各地电网/交易规则/合同的准确率、合格率定义与阈值不同；本工具默认口径不背书任何特定标准，使用前请对照现行规则，必要时自行换算。
- 大文件整表载入内存；无流式处理与抽样参数。

## 参考文件

| 文件 | 用途 |
|---|---|
| `references/metrics.md` | 指标公式、常见行业口径、地区/标准差异与引用线索 |
| `references/csv-schema.md` | 输入 CSV 列约定、自动识别、编码/时间/缺失解析、分组与容量口径 |
| `references/leakage-rules.md` | 全部检查规则 ID、严重度、触发条件、误报风险与调参建议 |
| `references/report-interpretation.md` | JSON/Markdown 报告字段解读与汇报清单 |
| `scripts/forecast_eval.py` | 统一 CLI：评测指标、分组、基线对比、泄漏启发式检查 |
| `scripts/README.md` | 脚本参数与退出码简明说明 |
| `tests/test_forecast_eval.py` | 合成序列标准库单元测试（`python -m unittest discover -s tests -v`） |
