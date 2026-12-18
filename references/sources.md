# 教材来源与下载说明

## 已保留的能力（公开、无登录）

| 能力 | 脚本 | 说明 |
|---|---|---|
| 任意直链 PDF 下载 | `scripts/fetch.py` | Range 断点续传、重试退避、`%PDF-` 头 + `%%EOF` 尾 + Content-Length 实际字节比对 + 可选 `--expect-size`；416 时若 `.part` 已完整则校验转正 |
| smartedu 公开元数据解析 | `scripts/resolve_smartedu.py` | 详情页 URL / contentId → 公开镜像 JSON → `ti_items[ti_format=pdf].ti_storages` 镜像直链；`--probe` 只取 1KB 判断 401/403，不登录、不携带凭证 |

smartedu 参考信息（原项目记录，平台接口可能变化，本版未联网验证）：

- 详情页：`https://basic.smartedu.cn/tchMaterial/detail?contentType=assets_document&contentId=<uuid>&catalogType=tchMaterial&subCatalog=tchMaterial`
- 公开元数据：`https://s-file-{1,2,3}.ykt.cbern.com.cn/zxx/ndrv2/resources/<type>/details/<contentId>.json`
- 资源类型：`tch_material`（旧）/ `assets_document`（新，多数教材）；其它 `elite_lesson`、`syncClassroom`
- 文件地址：`ti_items[].ti_storages[]`，形如 `https://r{1,2,3}-ndr-private.ykt.cbern.com.cn/...pdf`；常见需要登录（401），部分公开
- 平台电子课本多为页图拼装、**没有文字层**：下游会自动尝试 OCR；没有 OCR 引擎时页面标 `ocr_pending`

`--probe` 输出字段：`status`、`content_type`、`need_login`（仅 401）、`forbidden`（403，多为镜像/域名用错，不是登录问题）。

## 文件名清洗（已修复）

`resolve_smartedu.py` 的 `sanitize_filename()` 现在会：
- 把 `\ / : * ? " < > |`、控制字符与换行替换为 `_`；
- 不再误伤字母（旧版正则会把字母 `r` 替换为 `_`，例如 `Reader` → `Reade_`）；
- 处理结尾点/空格、超长截断（120 字符）与 Windows 保留名（CON/PRN/AUX/NUL/COM1…）。

## 已移除：登录态页面内取数

原项目的 `fetch_in_page.js`（把脚本注入已登录页面、读取 localStorage 凭证并按未公开 MAC 方案签名请求私有 CDN）在审计中被评为 **D 类不建议使用**，本适配版**不再包含**，SKILL 流程也不依赖它。

原因：违反平台条款/账号受限风险、读取用户凭证、平台私有接口随时变更、且 WorkBuddy 默认不具备在用户已登录页面上下文注入 JS 的能力。

## 使用边界

- 只处理用户自己提供、且有权访问的链接或本地文件；
- 不绕过付费墙、不破解 DRM、不批量爬站；
- 不使用 `--header` 在命令行传 token（会进历史/日志）；`fetch.py` 检测到 Authorization/Cookie/X-ND-AUTH 等头时会给出警告；
- 下载内容仅供个人学习，不得再分发。
