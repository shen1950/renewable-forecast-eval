# scripts 说明

本目录只有一个通用 CLI，仅依赖 Python 3 标准库，不写入输入 CSV。

## forecast_eval.py

风光出力预测评测与防数据泄漏检查。

```bash
python scripts/forecast_eval.py INPUT.csv [options]
```

### 常用选项

| 选项 | 说明 |
|---|---|
| `--capacity-mw FLOAT` | 额定容量（MW），覆盖 CSV 容量列 |
| `--time-col` / `--pred-col` / `--actual-col` / `--site-col NAME` | 显式指定列；省略时按常见列名自动识别 |
| `--feature-cols A,B` | 限定参与泄漏检查的特征列 |
| `--norm-cols A,B` | 显式指定归一化参数列 |
| `--lead-time FLOAT` | 声明提前期数值 |
| `--accuracy-thresholds LIST` | 合格率阈值（容量比例，默认 `0.05,0.1,0.15,0.2,0.25`） |
| `--window LIST` | 时段分组（`HH:MM-HH:MM`，默认四段 6 小时） |
| `--mape-zero-eps FLOAT` | MAPE 零值保护阈值（默认 `1e-9`） |
| `--direction` / `--direction-deadband FLOAT` | 方向准确率与 3×3 混淆矩阵 |
| `--json` / `--out-json PATH` / `--out-md PATH` / `--quiet` | 输出控制 |
| `--fail-on error\|warn\|info\|never` | 退出码阈值（默认 `error`） |

### 退出码

- `0`：完成且无 ≥ `--fail-on` 的发现
- `1`：完成但存在 ≥ `--fail-on` 的发现
- `2`：参数或输入错误（文件不存在、CSV 空/缺列/畸形、无可评测样点等）

### 输出

- JSON：`schema="renewable-forecast-eval.report"`，含 `summary/overall/by_site/by_day/by_time_window/findings/by_rule` 等。
- Markdown：总体结论、指标口径、整体/站点/日/时段表、合格率、持续基线对比、可选方向性、问题清单与免责声明。

### 相关文档

- `../references/metrics.md`：指标公式与行业口径
- `../references/csv-schema.md`：CSV 输入约定
- `../references/leakage-rules.md`：泄漏规则与误报风险
- `../references/report-interpretation.md`：报告字段解读
