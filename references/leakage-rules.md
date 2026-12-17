# 泄漏与口径启发式检查规则

所有规则都是**启发式初筛**（每条 finding 带 `heuristic: true`），命中不等于确认泄漏，未命中也不代表没有问题。`location` 中行号为数据行号（从 1 开始，不含表头）；`rows` 最多列前 30 个，并附 `row_count` 与 `rows_truncated`。

## 规则总表

| 规则 ID | 默认严重度 | 类别 | 触发条件（本工具实现） | 主要位置字段 |
|---|---|---|---|---|
| `TIME_UNPARSEABLE` | error | time | 时间列无法按约定格式解析 | `rows` |
| `TIME_DUPLICATE` | warn | time | 同一站点（或单站点）内相同时间戳出现多次 | `rows`、`detail.groups` |
| `TIME_OUT_OF_ORDER` | warn | time | 按文件原顺序看，同一站点后一行时间早于前一行 | `rows` |
| `SPLIT_TIME_OVERLAP` | error | leakage | 提供了 split 列且同一站点 train 与 eval（test/valid）时间区间相交 | `rows`、`detail.sites` |
| `SPLIT_UNKNOWN_VALUES` | info | leakage | split 列出现既非 train 也非 test/valid 的取值 | `column` |
| `FEATURE_TARGET_LEAK` | warn | leakage | 特征列名匹配 `actual/observed/truth/label/target/y_true/residual/error/leak/future/实测/实际/真实/未来` 等 | `column` |
| `FEATURE_MATCHES_ACTUAL` | error | leakage | 某数值特征在 ≥3 个有效样点上全部与实测值相等（容差 `1e-9*max(1, abs(actual))`） | `rows`、`column` |
| `FEATURE_HIGH_CORR_ACTUAL` | warn | leakage | 某数值特征在 ≥5 个有效样点上与实测值 Pearson `abs(r) ≥ 0.999`（且未触发恒等规则） | `column`、`detail` |
| `NORM_PARAM_CROSS_SPLIT` | warn | leakage | 疑似归一化参数列在 train 与 eval 上都存在且**全部取值恒定相同**（疑似用全量数据拟合后跨集复用） | `column`、`detail.constant_value` |
| `NORM_PARAM_SPLIT_DEPENDENT` | info | leakage | 疑似归一化参数列在 train/eval 上取值不同（看似按集统计，仍需确认仅由训练集拟合） | `column` |
| `NORM_PARAM_UNVERIFIED` | info | leakage | 检测到疑似归一化参数列但缺少 train/eval 的 split 信息 | `column` |
| `CAPACITY_MISSING` | warn | metadata | 未提供 `--capacity-mw` 且无有效容量列；nRMSE/准确率/合格率回退 `max(actual)` | 无（参数级） |
| `CAPACITY_ROW_MISSING` | info | metadata | 部分行缺少有效容量，已用回退容量计算 | `rows` |
| `LEAD_TIME_MISSING` | warn | metadata | 无提前期列（或列全为空）且未提供 `--lead-time` | 无（参数级） |
| `LEAD_TIME_ROW_MISSING` | info | metadata | 提前期列存在但部分行为空 | `rows` |
| `FORECAST_TYPE_MISSING` | info | metadata | 无预测类型列或该列全空 | 无（参数级） |
| `SITE_MISSING` | info | metadata | 未提供站点列，按单站点 `all` 汇总 | 无（参数级） |
| `SITE_MISSING_VALUE` | info | metadata | 站点列存在但部分行为空，归入 `(missing)` | `rows` |
| `FORECAST_IDENTICAL_TO_ACTUAL` | warn | leakage | 有效样点 ≥3 且全部预测值与实测值相等 | `rows` |
| `VALUE_MISSING_OR_INVALID` | warn | data | 部分行预测或实测缺失/非数值，已剔除 | `rows` |
| `VALUE_NEGATIVE` | warn | data | 预测或实测出现负值（小于 `-1e-9`） | `rows` |
| `VALUE_EXCEEDS_CAPACITY` | warn | data | 预测或实测超过所在行容量 × 1.001 | `rows` |
| `CSV_DUPLICATE_HEADER` | warn | data | 表头存在重复列名（取首次出现列） | `detail.duplicates` |

## 分规则说明与误报风险

### 时间类

- **`TIME_DUPLICATE`**：多站点文件在不同站点同一时间出现不算重复；同一站点重复时间会同时影响持续基线与分组聚合。若输入本身是“多预测版本堆叠”（同站点同时间多条不同模型输出），可先按预测类型/模型拆文件，避免误报为脏数据。
- **`TIME_OUT_OF_ORDER`**：按**文件原顺序**逐站检查；如果输入按站点交错但每站内部仍递增则不会触发。按站点排序的检查只影响该站点的乱序判定；工具仍会按排序后的时间计算持续基线，但指标本身与顺序无关。
- **`SPLIT_TIME_OVERLAP`**：区间相交即判 error，包含仅有区间交叉（无完全相同时间戳）与存在完全相同时间戳两种情况（`exact_duplicate_times` 给出精确重复数）。如果 split 表示的是“不同模型/不同场景”而非训练测试划分，请避免使用 train/test 字面取值或改名，以免误判。
- **`TIME_UNPARSEABLE`**：该行被剔除并计为 error；若时间列用了非常规格式，先预处理或在 CSV 中转换。时区感知输入会换算为 UTC，可能改变按日/时段的归组边界，请确认口径。

### 特征泄漏类

- **`FEATURE_TARGET_LEAK`**：只看列名关键词。合理特征（如 `observed_irradiance` 在数值天气预报或实况特征中可能合法、`forecast_error` 若用于事后分析而非模型输入）可能误报；确认该列在**预测发布时刻**是否已知。
- **`FEATURE_MATCHES_ACTUAL`**：数值恒等是强信号（不依赖列名），但仍可能因合成测试数据或复制粘贴产生；如确为自测可忽略，生产数据应视为 error 处理。
- **`FEATURE_HIGH_CORR_ACTUAL`**：高相关也可能是强物理代理（例如晴朗无云时辐照度与光伏出力高度相关，或容量恒定的满发场景）；阈值 0.999 较严格但仍建议人工核查特征的时间可得性。非数值特征列不参与该检查。
- **`FORECAST_IDENTICAL_TO_ACTUAL`**：完美预测合成自测会命中；真实数据出现时优先排查列错位或把实测当预测。

### 归一化参数类

- 默认只对“未识别为角色列的额外列”做检查；列名匹配 `norm/normaliz*/scaler*/zscore/归一化/标准化/均值/标准差` 的列为候选，可用 `--norm-cols` 显式指定。普通特征名（如 `mean_temperature`）**不会**匹配该启发式，需要时用 `--norm-cols` 指定。
- 判断依据仅是取值形态（是否在 split 间恒定相同/不同），无法证明统计量实际由哪部分数据算得；恒定相同判 warn 是提醒“不要用全量统计量”，取值不同也并不自动合规。
- 若数据本身不含任何归一化参数列，但你在外部做了标准化/归一化，本工具**不会**发现；请在报告或流程中另行声明。

### 口径缺失类

- `CAPACITY_MISSING` 与 `LEAD_TIME_MISSING` 为 warn：影响 nRMSE/准确率/合格率/Bias% 解释及预测口径可比性。`FORECAST_TYPE_MISSING`、`SITE_MISSING` 等为 info，不阻塞退出码（默认 `--fail-on error`）。
- 容量列若以 `cap` 等未列入自动识别的名称出现，请用 `--capacity-mw` 或在运行前确认列名；否则会被当作普通特征列并触发容量缺失告警。

### 数据异常类

- **`VALUE_NEGATIVE`**：含储能、厂用电等场景的电站可能允许负出力/负预测，此时可忽略该 warn；也可用 `--fail-on` 控制是否影响退出码。
- **`VALUE_EXCEEDS_CAPACITY`**：容量口径（直流/交流侧、开机容量）不同或单位错位都会触发；先核对容量与单位。
- **`VALUE_MISSING_OR_INVALID`**：样点被剔除后指标样本量减少，汇报时必须说明 `n_rows_evaluated` 与跳过数；大量缺失时应先修复数据源。

## 误报控制与调参速查

| 场景 | 建议 |
|---|---|
| 只是自测完美预测 | 预期会出现 `FORECAST_IDENTICAL_TO_ACTUAL`，用 `--fail-on never` 或忽略该 warn；不要把自测结论当真实精度 |
| 列名含 observed/actual 但预测时刻可得 | 读取 finding 后人工确认；若明确合法，可用 `--feature-cols` 把该列排除出自动特征集合（或接受 warn） |
| 多模型/多预测版本混在同一文件 | 先按模型拆文件或加预测类型列分别评测，否则时间重复与 split 判定易误报 |
| 负出力合法 | 接受 `VALUE_NEGATIVE` warn，或从评测口径中过滤 |
| 特征与实测高度相关但属合法实况特征 | 核查预测发布时间点；确认后在报告中说明 |
| 归一化参数列命名特殊 | 用 `--norm-cols` 显式指定，避免漏检或误把普通特征当参数 |

## 重要提醒

- 本工具**不检查**：外部文件（如单独保存的 scaler/标准化器）是否在测试集上拟合、数据划分是否按时间块/站点/天气过程做严格隔离（只检查时间区间重叠）、训练代码是否用了未来窗口聚合特征、站点之间是否存在跨站泄漏、标签延迟与数据可得性。需要结合代码审阅与数据管线记录一起判断。
- 若发现 `error` 级规则（`SPLIT_TIME_OVERLAP`、`FEATURE_MATCHES_ACTUAL`、`TIME_UNPARSEABLE`），默认退出码为 1，应先处理后再用评测指标做结论。
