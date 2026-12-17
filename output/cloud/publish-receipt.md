# 玻尔云端发布回执（renewable-forecast-eval）

- 发布时间：2026-12-17T19:05:22.037Z（UTC，记录于核对回执时）
- 云端名称：`renewable-forecast-eval`
- Skill ID：`2589`
- 版本标签：`1.0.0`
- versionId：`skillver_kxBnEYBR0p4N84tfxPjR0axA`
- sourceDraftRevision：`1`
- 可见性：`private` → `public`（两次命令回执均 `ok:true`）
- 科学空间展示（`scixVisible`）：`false`（平台侧独立开关，CLI 无设置入口，需用户在玻尔网页端确认）
- 认证状态（`certified`）：`false`

## 链路与实际回执

| 步骤 | 命令/产物 | 结果 |
|---|---|---|
| 0. 查重 | `bohr skills list -o json` → `00_duplicate_check.json` | 775 项可见 Skill，无同名冲突（`exact_conflict=false`；仅 1 条无关描述匹配） |
| 打包 | `output/zip/renewable-forecast-eval.zip` | 53,185 字节；根目录 `renewable-forecast-eval/` 共 10 个文件（SKILL.md、README.md、LICENSE、scripts/2、references/4、tests/1） |
| 1. preflight | `bohr skills preflight --file <zip> -o json` → `01_preflight.json` | `ok:true`，`name=renewable-forecast-eval`，`version=1.0.0`，`conflict=null`，`stagingId=0e2ce766-7318-4d2d-87d1-e5a104a7be97` |
| 2. commit | `bohr skills commit --staging-id ... --action create --yes -o json` → `02_commit.json` | `ok:true`，`id=2589`，`draftRevision=1`，`status=drafted` |
| 3. draft get | `bohr skills draft get 2589 -o json` → `03_draft_get.json` | `revision=1`，manifest name=`renewable-forecast-eval`，files=9 |
| 4. publish-check | `bohr skills draft publish-check 2589 --expected-revision 1 -o json` → `04_publish_check.json` | `publishable=true`，`fileCount=9`，`totalSizeBytes=145451`，`checksum=9409c83c17358c4a4e63ffd71c3c6a59a061cf5c6c6cd51ffd1e7137622b7b6c`；`draft_revision / skill_md / manifest / file_integrity / package` 全部 `passed`，`issues=[]` |
| 5. draft publish | `bohr skills draft publish 2589 --expected-revision 1 --yes -o json` → `05_publish.json` | `ok:true`，versionId=`skillver_kxBnEYBR0p4N84tfxPjR0axA`，`legacyVersionLabel=1.0.0`，`publishedAt=2026-12-17T19:05:22.037Z` |
| 6. visibility private | `bohr skills visibility renewable-forecast-eval --visibility private -o json` → `06_visibility_private.json` | `ok:true`，`visibility=private` |
| 7. detail | `bohr skills detail renewable-forecast-eval -o json` → `07_detail_private.json` | `currentPublishedVersionId=skillver_kxBnEYBR0p4N84tfxPjR0axA`，`scixVisible=false` |
| 8. versions list | `bohr skills versions list 2589 -o json` → `08_versions_private.json` | 1 条版本记录：1.0.0 / `skillver_kxBnEYBR0p4N84tfxPjR0axA` |
| 9. visibility public | `bohr skills visibility renewable-forecast-eval --visibility public -o json` → `09_visibility_public.json` | `ok:true`，`visibility=public` |
| 10. 复核 detail | `bohr skills detail renewable-forecast-eval -o json` → `10_detail_public.json` | manifest name=`renewable-forecast-eval`，version=`1.0.0`，`scixVisible=false`，`certified=false`，`currentPublishedVersionId` 同上 |
| 11. 复核 versions list | `bohr skills versions list 2589 -o json` → `11_versions_public.json` | `skill.id=2589`，`skill.name=renewable-forecast-eval`，`skill.visibility=public`；版本 1.0.0 同上 |

## 待用户 / 注意事项

1. `scixVisible=false`：如需在科学空间展示，请在玻尔网页端（agent.bohrium.com/skills）确认并开启。
2. `certified=false`：平台认证状态，CLI 未提供设置入口；若需认证标识请走平台流程。
3. 本次发布全程未启动任何浏览器、未打印或保存任何凭据；仅执行了上述只读/发布命令。
4. 后续更新：重新打包干净暂存目录 → preflight（若同名会给出 conflict/replace 提示）→ 按 playbook 走 draft/visibility 流程。
