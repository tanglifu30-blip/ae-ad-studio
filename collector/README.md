# 匿名计数、诊断和经验接收

本目录供维护者使用。桌面用户无需部署 Worker。仓库中的配置示例不含账号和 D1 数据库 ID。

## 接口

| 请求 | 用途 |
| --- | --- |
| `GET /health` | 仅确认服务能响应，返回 `{"ok":true}`。不查询数据库。 |
| `POST /v1/signal` | 每次接收一项分类反馈。成功与重复请求都返回空的 HTTP 204。 |
| `POST /v2/diagnostic` | 单独同意的诊断分类。 |
| `POST /v2/lesson` | 已确认解决并逐条同意的编码方法。 |
| `POST /v3/lesson` | 已确认解决并逐条同意的脱敏短文，无需问题编号。 |

所有 POST 要求 HTTPS。请求不得附加查询参数。正文须为 UTF-8 编码的 `application/json`，前三个接口最大 512 字节，开放摘要最大 3072 字节。拒绝压缩体、重复字段、转义和未知字段。下列四字段示例仅适用于第一层，随机数仅供说明。

```json
{"v":"0.7.1","kind":"revision","topic":"opening","nonce":"203eda34f8fa404baf50acba2c825bac"}
```

- `v` 接受历史 0.7.1 至 0.7.99、统一版 0.8.2 及 0.9.0 至 0.10.99，拒绝额外后缀和前导零。
- `kind` 可选 `revision`、`error`、`dissatisfied`、`resolved`。
- `topic` 取自[分类表](../plugins/ae-ad-studio/skills/ae-ad-studio/scripts/feedback-codes.json)的键。修改分类后需同步部署接收端。
- `nonce` 由客户端为每次事件独立生成，使用 16 个随机字节编码为 32 位小写十六进制。同一次重试沿用原值。请勿编码用户信息。

## 两种可选的详细汇总

两个 v2 接口接受 0.9.0 至 0.10.99。客户端和接收端共用[受限词表](../plugins/ae-ad-studio/skills/ae-ad-studio/scripts/case-catalog.json)，服务端根据 `issue` 推导 `topic` 和 `role`，禁止客户端覆盖。成功和防重命中均返回 204。

- 诊断要求 `v, policy, kind, issue, context, impact, nonce`，策略为 `diagnostics-v1`。
- 经验要求 `v, policy, confirmed, consent, issue, context, steps, proof, nonce`，策略为 `lesson-v1`。`confirmed` 必须是布尔真，`consent` 必须是 `once`，`steps` 必须含一到四个互异且适用于当前问题的有序代码。验证方式、场景也要与问题相符。
- 公开接口不能证明请求一定来自官方客户端或真实用户。所有候选都不受信任。拒绝以用户输入生成指令或写入文件。复验和维护授权在接收服务之外，公开接口没有发布或写技能的权限。

## 开放摘要

`/v3/lesson` 单独接受 0.10.0 至 0.10.99。除 `v`、`nonce` 外，必须提供 `policy` 为 `open-lesson-v1`、`confirmed` 为布尔真，以及 `consent` 为 `once-redacted-text`。正文只能有以下四项，客户端不得附加身份、分类、角色、日志、附件或指令。

| 字段 | 内容 |
| --- | --- |
| `context` | 适用场景，4 至 120 字 |
| `problem` | 原有异常，6 至 160 字 |
| `solution` | 1 至 6 个有序动作，每项 4 至 120 字 |
| `verification` | 复测方法与实际结果，6 至 180 字 |

合计不超过 720 字。使用简体中文和必要的英文技术名词。接收端和客户端使用[共用检查规则](../plugins/ae-ad-studio/skills/ae-ad-studio/scripts/summary-guard.json)。规则检查不能代替用户核对。接收端只做字段和风险筛查，没有模型或执行权限。签名核验只用于本地已验证方法，不表示接收端可鉴别匿名投稿者。

## 数据范围

Worker 不读取 IP 或 User-Agent，不接收原始对话和日志，不提供公开查询接口。授权短文是可读文本。配置关闭了 Workers Observability 日志和追踪。Cloudflare 在传输层仍需处理网络请求。

- `daily` 按 UTC 日期、版本、事件、分类累计次数，保留今天及之前 89 个 UTC 日期。
- `diagnostic_daily` 和 `lesson_daily` 分别按日与代码组合累计，保留今天及之前 29 个 UTC 日期。三层各自统计，禁止相加推算人数。
- `open_lesson` 存放 UTC 日期、版本和脱敏短文。保留今天及之前 6 个 UTC 日期。同日同版相同短文合并。每日最多 128 种组合。达到容量后新内容会被拒绝，失败时不补发。维护人员和其 AI 服务可能读取短文。验证后另行提炼的通用方法可长期保存。
- `dedupe` 仅写随机数的 SHA-256 摘要和到期时间，防重窗口为首次计入后的 48 小时。重试不会延期。[D1 批处理](https://developers.cloudflare.com/d1/worker-api/d1-database/)在同一事务内完成计数和防重。
- [定时任务](https://developers.cloudflare.com/workers/configuration/cron-triggers/)每 5 分钟清理过期记录。实际删除时间取决于任务成功执行，历史备份另受 [D1 恢复窗口](https://developers.cloudflare.com/d1/reference/time-travel/)影响。
- [限流绑定](https://developers.cloudflare.com/workers/runtime-apis/bindings/rate-limit/)使用固定键，每个边缘位置每分钟共享约 12 次请求，超过时返回 429。绑定不可用或写入失败时返回 503。公开端点无法核实使用者身份，计数只宜作为改进线索，不能推算用户数或满意率。

## 验证与查询

在仓库根目录用 Node.js 24 运行 `node --test collector/*.test.mjs`。测试使用内存 SQLite 和模拟的绑定，不访问网络，也不验证线上部署。

接入自有环境时，先在私有部署配置中将 `DB` 绑定到目标数据库，确认限流命名空间示例值与同一账号内的其他服务不冲突。使用 [schema.sql](schema.sql) 先初始化五张表、到期索引及容量限制，再发布 Worker。从 0.9.0 升级只增加短文表和相应触发器。建表脚本可以重复执行。请勿将私有部署配置或统计导出提交到公开仓库。

已获授权的维护者可在已配置的私有环境中使用 [Wrangler D1 命令](https://developers.cloudflare.com/d1/cli-commands/)查询，如下例按版本和分类查看最近七个 UTC 日期的计数。

```powershell
wrangler d1 execute ae-ad-studio-feedback --profile ae-ad-studio --remote --command "SELECT v, kind, topic, SUM(n) AS total FROM daily WHERE day >= date('now', '-6 days') GROUP BY v, kind, topic ORDER BY total DESC"
```
