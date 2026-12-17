# renewable-forecast-eval — 风光出力预测评测 Skill

纯 Python 标准库实现的风电/光伏出力预测评测工具：输入预测与实测 CSV，计算 MAE、RMSE、nRMSE、准确率、合格率、MAPE（零值保护）、Bias、相关系数、持续预测基线 skill score（可选方向性/混淆矩阵），按站点/日/时段分组汇总，并用启发式规则检查数据泄漏与口径缺失。可独立作为 CLI 使用，也可作为 Agent Skill 加载。

> 所有泄漏/口径检查均为**启发式初筛**，不是数据或模型的判决；每条命中需结合业务时点人工确认。脚本只读，不修改原始 CSV。

## 功能概览

| 维度 | 内容 |
|---|---|
| 整体指标 | MAE、RMSE、nRMSE（按容量）、准确率（1 - RMSE/容量）、Bias、MAPE（零值保护并披露排除数）、Pearson 相关系数 |
| 合格率 | 按 `--accuracy-thresholds` 逐个阈值统计 `abs(forecast - actual) ≤ 阈值 × 容量` 的样点占比，支持逐行容量列 |
| 基线对比 | 1-step 持续预测（同站点上一时点实测）的 MSE/RMSE 与 `skill_score = 1 - MSE_model / MSE_persistence`、RMSE skill |
| 分组汇总 | 整体、按站点、按日、按时段（`--window` 定义，默认四段 6 小时，窗口外归 `outside`） |
| 方向性（可选） | `--direction` 输出方向准确率与 3×3 混淆矩阵（`up/flat/down`，行=实际、列=预测，含 deadband） |
| 时间检查 | `TIME_UNPARSEABLE`(error)、`TIME_DUPLICATE`、`TIME_OUT_OF_ORDER`(warn) |
| 训练/测试交叉 | 提供 split 列时检查同站点 train 与 eval 时间区间相交 → `SPLIT_TIME_OVERLAP`(error) |
| 特征泄漏 | 列名疑似含实测/未来信息 → `FEATURE_TARGET_LEAK`(warn)；特征数值与实测完全一致 → `FEATURE_MATCHES_ACTUAL`(error)；与实测近完全相关 → `FEATURE_HIGH_CORR_ACTUAL`(warn) |
| 归一化参数 | 疑似归一化参数列在 train/eval 间恒定相同 → `NORM_PARAM_CROSS_SPLIT`(warn)；随 split 变化/缺 split 信息 → info |
| 口径缺失 | 容量缺失、提前期缺失 → warn；部分行缺失、预测类型/站点缺失 → info |
| 数据异常 | 预测与实测完全相同、缺失/非数值、负值、超过容量、重复表头 → warn |
| 输出 | JSON（`--json` / `--out-json`）、Markdown（默认 / `--out-md`）、`--quiet` |

完整规则见 `references/leakage-rules.md`。

## 目录结构

```text
renewable-forecast-eval/
├── SKILL.md                    # Skill 入口（frontmatter name + 单行 description + 工作流）
├── README.md / LICENSE
├── scripts/
│   ├── forecast_eval.py        # 统一 CLI（纯标准库）
│   └── README.md
├── references/
│   ├── metrics.md              # 指标公式、行业口径、地区/标准差异
│   ├── csv-schema.md           # CSV 输入约定与解析规则
│   ├── leakage-rules.md        # 泄漏与口径检查规则、误报风险
│   └── report-interpretation.md# 报告字段与解读
├── tests/
│   └── test_forecast_eval.py   # 标准库 unittest（合成序列手算校核）
├── output/                     # 体检/冒烟/发布回执等交付记录
└── _scratch/                   # 一次性中间产物（不随包上云）
```

## 安装

无需第三方依赖，Python 3.8+ 即可（纯标准库）。

- 作为 Skill：把整个 `renewable-forecast-eval/` 目录放到 Agent 的 skills 目录（例如 `~/.bohrium/skills/` 或所用 Agent 的 skill 目录约定）。
- 作为命令行工具：直接运行 `scripts/forecast_eval.py`。

## 用法

```bash
# 基础：输出 Markdown 到标准输出
python scripts/forecast_eval.py data.csv --capacity-mw 100

# 写出 JSON + Markdown 报告
python scripts/forecast_eval.py data.csv --capacity-mw 100 --out-json report.json --out-md report.md

# 多站点 + 自定义阈值与时段 + 方向性
python scripts/forecast_eval.py data.csv \
  --site-col site --pred-col forecast --actual-col actual \
  --accuracy-thresholds "0.05,0.10,0.15,0.20,0.25" \
  --window "00:00-06:00,06:00-12:00,12:00-18:00,18:00-24:00" \
  --direction --out-md report.md --out-json report.json

# 标准输出 JSON、静默模式、以 warn 作为失败阈值
python scripts/forecast_eval.py data.csv --capacity-mw 100 --json --quiet --fail-on warn
```

### 常用参数

| 参数 | 默认 | 说明 |
|---|---|---|
| `input` | 必填 | 输入 CSV 路径（首行表头） |
| `--capacity-mw FLOAT` | 无 | 额定容量（MW）；提供时覆盖容量列 |
| `--time-col` / `--pred-col` / `--actual-col` / `--site-col NAME` | 自动识别 | 显式指定时间/预测/实测/站点列 |
| `--feature-cols A,B` | 所有未识别角色的额外列 | 限定特征列范围（用于泄漏检查） |
| `--norm-cols A,B` | 按列名启发式识别 | 显式指定归一化参数列 |
| `--lead-time FLOAT` | 无 | 声明提前期数值（口径完整性用）；也可由 `lead_time` 列提供 |
| `--accuracy-thresholds LIST` | `0.05,0.1,0.15,0.2,0.25` | 合格率阈值，容量比例 `(0,1]` |
| `--window LIST` | `00:00-06:00,06:00-12:00,12:00-18:00,18:00-24:00` | 时段分组定义 `HH:MM-HH:MM`，左闭右开 |
| `--mape-zero-eps FLOAT` | `1e-9` | MAPE 零值保护阈值：`abs(actual) ≤ eps` 的样点不参与 MAPE |
| `--direction` / `--direction-deadband FLOAT` | 关 / `0.01` | 开启方向性与混淆矩阵；deadband 为容量比例 |
| `--json` / `--out-json PATH` / `--out-md PATH` | 关 / 不写 / 不写 | 输出控制（自动创建输出父目录） |
| `--quiet` | 关 | 不打印正文，仍写文件并返回退出码 |
| `--fail-on error\|warn\|info\|never` | `error` | 存在 ≥ 该严重度的发现时退出码 1；`never` 恒 0 |

### 输入 CSV

最少需要时间、预测、实测三列；推荐同时提供容量、站点、提前期、预测类型列（或 `--capacity-mw` 与 `--lead-time`）。默认自动识别 `time/forecast/actual/site/capacity/lead_time/forecast_type/split` 等列名（含常见中文名），详见 `references/csv-schema.md`。

```csv
time,site,forecast,actual,capacity,lead_time,forecast_type
2026-01-01 00:00,S1,21,20,100,24,day_ahead
2026-01-01 01:00,S1,24,25,100,24,day_ahead
```

## 指标口径

- `MAE = mean(abs(forecast - actual))`；`RMSE = sqrt(mean((forecast - actual)^2))`
- `nRMSE = RMSE / 容量`；`准确率 = 1 - nRMSE`（百分比展示时 ×100，不截断负值）
- `合格率 = abs(forecast - actual) ≤ 阈值 × 容量` 的样点占比
- `MAPE` 仅统计 `abs(actual) > --mape-zero-eps` 的样点，并输出 `mape_valid_n` / `mape_zero_n`
- `Bias = mean(forecast - actual)`；`Bias%Cap = 100 × Bias / 容量`
- 相关系数为 Pearson r；方差为 0 时无定义（null）
- `skill_score = 1 - MSE_model / MSE_persistence`（在配对样点集上计算；持续基线 = 同站点上一时点实测）
- 方向性（可选）：相对上一时点实测的变化方向按 deadband 分为 `up/flat/down`

公式、常见行业口径（含风电/光伏考核常见做法与标准线索）与地区/标准差异见 `references/metrics.md`。默认合格率阈值只是示例，**不代表任何标准的推荐值**，请按当地电网/交易规则与合同口径传入并注明来源。

## 退出码

| 退出码 | 含义 |
|---|---|
| `0` | 评测完成，且没有达到 `--fail-on` 阈值的发现（默认 `error`） |
| `1` | 评测完成，存在严重度 ≥ `--fail-on` 的发现 |
| `2` | 参数或输入错误（文件不存在、CSV 为空/缺列/畸形、无可评测样点、阈值/窗口/容量非法等） |

## 测试与体检

```bash
# 标准库单元测试
python -m unittest discover -s tests -p "test_*.py" -v

# 可选：用工作区 scix-skill-lint 体检本 Skill 目录
python ../scix-skill-lint/scripts/skill_lint.py . --run-tests
```

测试覆盖：基础指标手算校核（MAE/RMSE/nRMSE/准确率/合格率/Bias/MAPE 零值保护）、逐行容量与回退容量、多站点/按日/时段分组、自定义列名、PERFECT 预测与持续基线 skill score、方向性混淆矩阵、各泄漏启发式命中与干净数据不误报、空/缺列/畸形 CSV、`--fail-on` 与退出码、JSON/Markdown 输出与 `--quiet`。

## 限制与边界

- **纯标准库、仅 CSV**：不做 Excel/数据库/二进制格式解析；大文件整表载入内存。
- **启发式可能误报/漏报**：列名关键词、相关度、归一化参数、时间重叠只是线索；需要人工确认。
- **持续基线为 1-step 口径**：使用同站点上一时点实测，不按提前期自动切换滞后。
- **归一化跨集检查只依据列取值形态**：无法证明统计量来源，也不检查外部 scaler 文件或跨站泄漏。
- **容量缺失回退 `max(actual)`**：仅临时参考，不能当考核结果。
- **考核口径差异**：准确率/合格率定义与阈值因地区、电网、合同与预测类型而异，本工具不背书任何特定标准；请对照现行规则使用。

## 许可

MIT，见 `LICENSE`。
