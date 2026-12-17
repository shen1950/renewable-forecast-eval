# 报告字段与解读

## 1. JSON 顶层结构

```text
schema             固定 "renewable-forecast-eval.report"
schema_version     报告结构版本 "1.0"
tool               {"name": "renewable-forecast-eval", "version": "..."}
generated_at       UTC 时间戳（秒级）
parameters         本次运行参数（输入文件名、列映射、容量来源、阈值、窗口、MAPE eps、方向性开关、fail_on 等）
summary            汇总（样点数、站点数/天数/时段数、容量、严重度计数、findings 总数、verdict）
overall            整体指标块
by_site            按站点分组的指标块字典（键为站点名；无站点列时为 "all"）
by_day             按日分组的指标块字典（键 "YYYY-MM-DD"）
by_time_window     按时段分组的指标块字典（键为 --window 标签；窗口外有样点时附加 "outside"）
findings           发现项列表
by_rule            规则 ID -> 命中条数
disclaimer         免责声明
```

## 2. summary

| 字段 | 含义 |
|---|---|
| `n_rows_total` | CSV 数据行总数（不含表头与全空行） |
| `n_rows_evaluated` | 同时具备有效时间、预测值、实测值的样点数 |
| `n_rows_skipped` | 被剔除的行数（时间不可解析或预测/实测缺失/非数值等） |
| `n_sites` / `n_days` / `n_windows` | 分组数（`n_windows` 不含 `outside`） |
| `capacity_mw` | 整体分组使用的容量（逐行容量时为组内均值） |
| `capacity_source` | `cli`（--capacity-mw）、`column`（容量列）、`fallback_max_actual`（无容量回退 max(actual)）、`none`（无容量且实测全为零/无效） |
| `severity_counts` | `{"error": n, "warn": n, "info": n}` |
| `findings_total` / `max_severity` | 发现项总数 / 最高严重度等级（0 无、1 info、2 warn、3 error） |
| `verdict` | `pass`（无发现）、`attention`（仅有 warn/info）、`fail`（存在 error） |
| `verdict_cn` | 中文结论 |

## 3. 指标块（overall / 各分组）

| 字段 | 含义 |
|---|---|
| `n` | 该组有效样点数 |
| `mae` | 平均绝对误差（MW） |
| `rmse` | 均方根误差（MW） |
| `nrmse` / `nrmse_pct` | RMSE / 容量（比例 / 百分比） |
| `accuracy` / `accuracy_pct` | 1 - nRMSE（比例 / 百分比，可能为负，不截断） |
| `bias` / `bias_pct_cap` | 平均偏差（MW）/ 占容量百分比 |
| `mape` / `mape_valid_n` / `mape_zero_n` | MAPE（%）；参与 MAPE 的样点数；因 `abs(actual) <= eps` 被排除的样点数 |
| `correlation` | Pearson r；无法定义时为 `null` |
| `capacity_mw` | 该组用于归一化的容量（组内有效容量均值）；无容量时为 `null` |
| `qualified_rates` / `qualified_rates_pct` | 以阈值字符串（如 `"0.05"`）为键的合格率比例 / 百分比；无可用容量时值为 `null` |
| `persistence.n_pairs` | 有上一时点实测可配对的样点数 |
| `persistence.mae` / `rmse` / `mse` | 持续基线在配对样点上的误差（MW / MW / MW²） |
| `persistence.rmse_forecast` / `mse_forecast` | 模型在同一配对样点集上的 RMSE / MSE |
| `persistence.skill_score` / `rmse_skill_score` | `1 - MSE_forecast/MSE_persist` / `1 - RMSE_forecast/RMSE_persist`；基线误差为 0 时为 `null` |
| `directional`（仅 `--direction`） | `n_pairs`、`deadband_frac`、`accuracy`、`confusion`（行=实际方向、列=预测方向，类别 `up/flat/down`）。无配对时整个字段为 `null` |

## 4. findings 字段

每条 finding：

```json
{
  "rule_id": "FEATURE_MATCHES_ACTUAL",
  "severity": "error",
  "category": "leakage",
  "title": "特征列数值与实测值完全一致",
  "location": {"rows": [1, 2, 3], "row_count": 3, "rows_truncated": false, "column": "actual_obs"},
  "message": "…",
  "suggestion": "…",
  "heuristic": true,
  "detail": {"…": "可选，规则相关"}
}
```

- `location` 可能含 `rows`（数据行号）、`row_count`、`rows_truncated`、`column`、`site` 中的若干项；参数级发现可能为空对象 `{}`。
- `detail` 仅在部分规则中出现：`TIME_DUPLICATE`（`groups`）、`SPLIT_TIME_OVERLAP`（`sites` 含各站 train/eval 时间范围与精确重复时间数）、`FEATURE_HIGH_CORR_ACTUAL`（相关系数与样本数）、`NORM_PARAM_CROSS_SPLIT`（恒定值）、`CSV_DUPLICATE_HEADER`（重复列名）。
- 所有规则详见 `references/leakage-rules.md`。

## 5. Markdown 报告结构

1. 标题与概要：输入文件、评测样点数、容量及来源、总体结论、发现项计数；
2. “指标口径”行：公式速查与阈值、MAPE 零值保护、持续基线说明；
3. “整体指标”表与合格率表、持续基线对比表（开启方向性时附加方向准确率表）；
4. “按站点”“按日”“按时段”三节，每节复用同样的指标表；
5. “防数据泄漏与口径检查”：严重度 / 规则 ID / 位置 / 说明 / 建议 表格；
6. 末尾启发式初筛与口径差异免责声明。

Markdown 中数值显示保留 4 位小数（百分比 2 位），精确值以 JSON 为准。

## 6. 解读顺序与常见误区

1. **先看 `summary`**：`n_rows_skipped` 很大时先别信指标，检查 `VALUE_MISSING_OR_INVALID` / `TIME_UNPARSEABLE`。
2. **再看 `verdict` 与 findings**：有 error（尤其 `SPLIT_TIME_OVERLAP`、`FEATURE_MATCHES_ACTUAL`）时，先修复泄漏/时间问题再看精度，否则指标无效。
3. **看容量来源**：`capacity_source` 为 `fallback_max_actual` 时，nRMSE/准确率/合格率是回退口径，不能当作考核结果；务必补真实容量重算。
4. **组合解读 MAE/RMSE/准确率/合格率/Bias**：准确率与合格率不等价；Bias 可揭示系统性高报/低报；相关系数高但 RMSE 大说明存在尺度/偏移问题。
5. **看 skill_score 与 n_pairs**：`skill_score <= 0` 说明模型没有超过“上一时点实测”这个朴素基线；`n_pairs` 明显小于 `n` 时（如首行无配对、站点频繁切换、数据稀疏）谨慎解读。
6. **MAPE 必须同时看 `mape_zero_n`**：零值样点被排除；若排除比例很高（如光伏夜间），MAPE 不能代表整体表现，优先用 MAE/nRMSE/合格率。
7. **分组的稳定性**：按日/时段分组样本很少时（尤其单日只有几个点），指标波动大，不要把偶然的高低当成模型规律；持续基线在每组内仍使用组外配对关系，跨日边界处的配对属于正常口径。
8. **方向性指标**：deadband 改变了平坦类占比，混淆矩阵要连同 `deadband_frac` 一起报告；样本太少（如 <10 个配对）时方向准确率参考价值有限。
9. **启发式告警需人工确认**：`observed_*` 类特征名、强相关特征、恒定归一化参数都可能误报；同样，未命中也不代表没有数据泄漏（见 `references/leakage-rules.md` 末尾的未覆盖范围）。
10. **口径差异**：对外汇报时注明容量口径、阈值来源、时间分辨率、预测类型/提前期与是否剔除特殊状态；不同口径之间不要直接比较。详细口径说明见 `references/metrics.md`。
