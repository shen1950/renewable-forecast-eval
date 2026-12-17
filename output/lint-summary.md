# scix-skill-lint 体检摘要（renewable-forecast-eval）

体检工具：`projects/01-agent-tooling/scix-skill-lint/scripts/skill_lint.py`（离线只读启发式）。
说明：原始报告含本机绝对路径，未随仓库提交；下表为脱敏摘要。两次体检均加 `--run-tests` 运行 `tests/` 下 42 项标准库 unittest（全部通过）。

| 体检对象 | error | warn | info | 结论 | 说明 |
|---|---:|---:|---:|---|---|
| 工作副本（项目目录） | 0 | 3 | 1 | PASS | 3 条 warn 均为 `CLOUD003`（目录含 `_scratch`、`output`、`tests/__pycache__`，不随云端包上传）；info 为 `TEST001`（发现测试文件） |
| 干净暂存包（`_scratch/cloud-stage/renewable-forecast-eval`） | 0 | 0 | 1 | PASS | 仅保留 `SKILL.md`、`README.md`、`LICENSE`、`scripts/`、`references/`、`tests/` 共 10 个文件；info 为 `TEST001`；ZIP 上传前复检一次 |

脚本检查：`scripts/forecast_eval.py` 编译 ok、`--help` ok；全部依赖为 Python 标准库。
frontmatter 检查：name=`renewable-forecast-eval` 符合 kebab-case 且与目录名一致；description 单行、含触发线索与非触发边界；`scripts/`、`references/` 引用路径均存在；未命中绝对路径、邮箱、手机号、密钥扫描规则。

补充：暂存包内核验 10 个文件、约 142 KiB（压缩后约 51 KiB），远低于单文件 1 MiB / ZIP 20 MiB 上限。
