# STATUS — renewable-forecast-eval（风光出力预测评测 Skill）

## 目标

开发并发布「风光出力预测评测」Skill（规范名 `renewable-forecast-eval`）：输入风电/光伏出力预测与实测数据 CSV，用纯 Python 标准库计算评测指标（MAE/RMSE/nRMSE/准确率/合格率/MAPE 零值保护/Bias/相关系数/持续基线 skill score/可选方向性），按站点/日/时段分组，并用启发式规则检查数据泄漏与口径缺失；完成单元测试、scix-skill-lint 体检、本机玻尔客户端安装校验、GitHub 公开仓库与玻尔云端发布。

## 当前状态

**已完成并发布。** 公开仓库：<https://github.com/shen1950/renewable-forecast-eval>（`main` 分支，通过 GitHub API 兜底推送）；本机已安装到 `~/.bohrium/skills/renewable-forecast-eval` 并回读逐文件 SHA-256 全部一致；玻尔云端已发布 v1.0.0（Skill ID 2589，versionId `skillver_kxBnEYBR0p4N84tfxPjR0axA`），可见性 private → public 均成功。

## 已完成内容

- `SKILL.md`：frontmatter 仅 `name: renewable-forecast-eval` 与单行 `description`（含触发场景与非触发边界）；正文含何时用/不用、工作流（确认输入口径 → 运行脚本 → 解读汇报 → 调参）、参数表、指标速览、泄漏规则速览、输出格式、退出码、限制与边界、参考文件。
- `scripts/forecast_eval.py`（v1.0.0，纯标准库）：统一 CLI
  - 输入：单个 CSV，必需时间/预测/实测列；自动识别常见英文/中文列名，可用 `--time-col`/`--pred-col`/`--actual-col`/`--site-col` 显式指定；可选容量、提前期、预测类型、split、特征列与归一化参数列；支持 `--capacity-mw`、`--feature-cols`、`--norm-cols`、`--lead-time`。
  - 指标：整体及按站点/按日/按时段（`--window`，默认四段 6 小时，窗口外 `outside`）输出 MAE、RMSE、nRMSE（按容量）、准确率（1 - RMSE/容量）、合格率（`--accuracy-thresholds`，默认 `0.05,0.1,0.15,0.2,0.25`）、Bias、Bias%Cap、MAPE（`--mape-zero-eps` 零值保护并披露 `mape_valid_n`/`mape_zero_n`）、Pearson 相关系数；持续预测基线（同站点上一时点实测）对比输出 `persistence.mse/rmse/mae`、`mse_forecast`、`skill_score=1-MSE_model/MSE_p`、`rmse_skill_score`；可选 `--direction`（含 `--direction-deadband`）输出方向准确率与 3×3 混淆矩阵。
  - 泄漏/质量启发式：`TIME_UNPARSEABLE`/`TIME_DUPLICATE`/`TIME_OUT_OF_ORDER`、`SPLIT_TIME_OVERLAP`/`SPLIT_UNKNOWN_VALUES`、`FEATURE_TARGET_LEAK`/`FEATURE_MATCHES_ACTUAL`/`FEATURE_HIGH_CORR_ACTUAL`、`NORM_PARAM_CROSS_SPLIT`/`NORM_PARAM_SPLIT_DEPENDENT`/`NORM_PARAM_UNVERIFIED`、`CAPACITY_MISSING`/`CAPACITY_ROW_MISSING`/`LEAD_TIME_MISSING`/`LEAD_TIME_ROW_MISSING`/`FORECAST_TYPE_MISSING`/`SITE_MISSING`/`SITE_MISSING_VALUE`、`FORECAST_IDENTICAL_TO_ACTUAL`/`VALUE_MISSING_OR_INVALID`/`VALUE_NEGATIVE`/`VALUE_EXCEEDS_CAPACITY`/`CSV_DUPLICATE_HEADER`。每条 finding 含规则 ID、严重度、类别、位置（行号/列/站点）、说明、建议、`heuristic: true`。
  - 输出：JSON（`schema=renewable-forecast-eval.report`，含 `parameters/summary/overall/by_site/by_day/by_time_window/findings/by_rule/disclaimer`）；Markdown（结论、口径、各分组表、合格率、基线对比、可选方向性、问题清单）；`--json`、`--out-json`、`--out-md`、`--quiet`。
  - 退出码：`0` 完成且未达 `--fail-on` 阈值；`1` 存在 ≥ 阈值发现；`2` 参数或输入错误（文件不存在、空/仅表头/缺列/畸形 CSV、无有效样点、阈值/窗口/容量非法等）。`--fail-on error|warn|info|never`，默认 `error`。
- `references/metrics.md`：逐指标公式、容量/分辨率/预测类型/合格率阈值等口径差异、常见行业做法与标准线索（风电/光伏预测考核办法、NB/T 31046 / NB/T 32005 / GB/T 19964 等，注明需核对现行版本，不硬背书）、MAPE 零值与白天窗口注意事项、Murphy(1988)/Wilks skill score 参考。
- `references/csv-schema.md`：列约定、自动识别、数值/缺失/时间解析、容量与分组口径、示例。
- `references/leakage-rules.md`：全部 24 条规则（ID/严重度/类别/触发条件/位置字段/误报风险）、调参速查与未覆盖范围。
- `references/report-interpretation.md`：JSON 顶层、summary、指标块、findings 字段、Markdown 结构、解读顺序与常见误区。
- `tests/test_forecast_eval.py`：42 项标准库 unittest（全部合成 CSV 与手算校核，离线）。
- `README.md`（中文）、`LICENSE`（MIT）、`.gitignore`、`.wsproject`（`keep_in_root: ["SKILL.md"]`）、`scripts/README.md`。
- `output/`：`lint-summary.md`（脱敏体检摘要）、`smoke_report.md/.json`、`install-sha256.json`、`github-repo-receipt.json`、`github-push-receipt.json`、`cloud/`（00~11 云端原始回执 JSON 与 `publish-receipt.md`）。

## 验证结果

- 单元测试：`py -3 -m unittest discover -s tests -p "test_*.py" -v` → **42 tests OK**（约 8.3s，Windows 环境；安装副本加 `-B` 复跑同样 42 OK）。
- scix-skill-lint：
  - 工作副本 `--run-tests`：**error=0 / warn=3 / info=1**，warn 均为 `CLOUD003`（`_scratch`、`output`、`tests/__pycache__` 不应随包上传），info 为 `TEST001`；脚本编译 ok、`--help` ok。
  - 干净暂存包 `_scratch/cloud-stage/renewable-forecast-eval` `--run-tests`：**error=0 / warn=0 / info=1（仅 TEST001）**；10 个文件、ZIP 53,185 字节。
- 本机安装：`~/.bohrium/skills/renewable-forecast-eval/`（10 个文件：SKILL.md、README.md、LICENSE、scripts/README.md、scripts/forecast_eval.py、references 4 份、tests/test_forecast_eval.py）；与暂存包逐文件 SHA-256 比对 **0 处不一致**（`output/install-sha256.json`）。从项目外目录用安装副本跑 `_scratch/smoke-run/sample.csv`，退出码 0，输出 `output/smoke_report.md/.json`（6 样点、2 站点，整体 MAE=2.6667、RMSE=2.9439、skill_score=0.9914，findings 为空）。
- GitHub：API 创建公开仓库 `shen1950/renewable-forecast-eval`（HTTP 201，`private=false`，`default_branch=main`）。`git push -u origin main` 失败：`curl 28 Failed to connect to github.com:443 after 21086 ms`；单独探测 `https://github.com` 12s 超时不可达，而 `api.github.com` 200。按不循环重试原则改用 GitHub Git Data API 兜底：Contents API 初始化 `README.md`（初始 commit `4dc9a1b386f1cad2178bc6cedfaa305faded0fee`）→ 创建 16 个 blob/tree/commit → 更新 `refs/heads/main`，远端 commit `d49272909dcd3d1946628bdfe16c1a7d7dbb49ad`（见 `output/github-push-receipt.json`）。后续新增文件（STATUS、云端回执等）再以同样 API 方式追加提交。
- 玻尔云：查重 775 项可见 Skill 无同名；ZIP 链路 preflight（stagingId `0e2ce766-7318-4d2d-87d1-e5a104a7be97`，conflict null）→ commit --action create --yes（id 2589，draftRevision 1）→ draft get（revision 1，files 9）→ publish-check（publishable=true，9 文件，145,451 字节，5 项 passed，issues=[]）→ draft publish（versionId `skillver_kxBnEYBR0p4N84tfxPjR0axA`，1.0.0，publishedAt 2026-12-17T19:05:22.037Z）→ visibility private `ok:true` → visibility public `ok:true`；`versions list` 显示 `skill.visibility=public`。详见 `output/cloud/publish-receipt.md`。

## 已知坑 / 限制

- 所有泄漏/质量检查为启发式初筛，可能误报/漏报；每条 finding 标注 `heuristic: true`。`FEATURE_TARGET_LEAK` 只看列名关键词（如 `observed_*` 合法实况特征可能误报）；`NORM_PARAM_*` 只看列取值形态，无法证明统计量来源。
- 持续基线为 1-step（同站点上一时点实测），不随提前期自动切换滞后；整文件载入内存，无流式处理。
- 容量缺失时回退 `max(actual)` 并给出 `CAPACITY_MISSING` warn，回退口径下的 nRMSE/准确率/合格率仅作临时参考；分组容量为组内有效容量均值，逐行合格率按每行容量判定。
- `scixVisible`（科学空间展示）与 `certified` 为平台侧独立状态，CLI 未提供设置入口，当前均为 `false`。
- 本机 `github.com:443` 当前不可达（`api.github.com` 正常），本地 `git push` 未成功；远端 `main` 由 GitHub API 写入，本地 `git` 历史（commit `fd02dff`）与远端历史（初始化 commit `4dc9a1b` + API commit）不同 SHA，内容一致。网络恢复后如需用 git 同步，请先 `git fetch` 后手动对齐，勿直接 force push 覆盖远端记录。
- `.bohrium` 经 Python `os.lstat` 与 PowerShell 属性双重复核为真实目录（非 Junction），本次只按授权在 `skills/` 下新建 `renewable-forecast-eval`，未改动 `.bohrium` 其他目录及其他点目录；全程未启动任何浏览器。
- `lint-working`/`lint-cloud-stage` 原始报告含本机路径，已加入 `.gitignore` 不随仓库提交；仅提交脱敏 `output/lint-summary.md`。

## 待用户事项

1. 在玻尔网页端（agent.bohrium.com/skills）确认是否需要开启 `scixVisible`（科学空间展示）；如需认证标识（`certified`）走平台流程。
2. 若希望 README 增加 GitHub 链接/示例数据，或调整默认阈值/口径，可在工作副本修改后重跑测试、重新打包并更新云端版本（同名更新走 preflight → replace 流程）。
3. 本地仓库与远端 commit SHA 不一致（如上），后续若在网络可达环境继续用 git 开发，建议先对齐历史。
