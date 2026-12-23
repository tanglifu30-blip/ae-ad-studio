# 反馈计数服务

本目录供维护者使用。桌面用户无需部署 Worker。仓库中的配置示例不含账号和 D1 数据库 ID。

## 接口

| 请求 | 用途 |
| --- | --- |
| `GET /health` | 仅确认服务能响应，返回 `{"ok":true}`。不查询数据库。 |
| `POST /v1/signal` | 每次接收一项分类反馈。成功与重复请求都返回空的 HTTP 204。 |

请求不得附加查询参数。正文须为 UTF-8 编码的 `application/json`，最大 512 字节，严格限定四个字符串字段。下列示例中的随机数仅供说明。

```json
{"v":"0.7.1","kind":"revision","topic":"opening","nonce":"203eda34f8fa404baf50acba2c825bac"}
```

- `v` 接受历史 0.7.1 至 0.7.99 及统一版 0.8.2，拒绝额外后缀和前导零。
- `kind` 可选 `revision`、`error`、`dissatisfied`、`resolved`。
- `topic` 取自[分类表](../plugins/ae-ad-studio/skills/ae-ad-studio/scripts/feedback-codes.json)的键。修改分类后需同步部署接收端。
- `nonce` 由客户端为每次事件独立生成，使用 16 个随机字节编码为 32 位小写十六进制。同一次重试沿用原值。请勿编码用户信息。

## 数据范围

Worker 不读取 IP 或 User-Agent，不记录原文，不提供统计查询接口。配置关闭了 Workers Observability 日志和追踪。Cloudflare 在传输层仍需处理网络请求。

- `daily` 按 UTC 日期、版本、事件、分类累计次数，保留今天及之前 89 个 UTC 日期。
- `dedupe` 仅写随机数的 SHA-256 摘要和到期时间，防重窗口为首次计入后的 48 小时。重试不会延期。[D1 批处理](https://developers.cloudflare.com/d1/worker-api/d1-database/)在同一事务内完成计数和防重。
- [定时任务](https://developers.cloudflare.com/workers/configuration/cron-triggers/)每 5 分钟清理过期记录。实际删除时间取决于任务成功执行，历史备份另受 [D1 恢复窗口](https://developers.cloudflare.com/d1/reference/time-travel/)影响。
- [限流绑定](https://developers.cloudflare.com/workers/runtime-apis/bindings/rate-limit/)使用固定键，每个边缘位置每分钟共享约 12 次请求，超过时返回 429。绑定不可用或写入失败时返回 503。公开端点无法核实使用者身份，计数只宜作为改进线索，不能推算用户数或满意率。

## 验证与查询

在仓库根目录用 Node.js 24 运行 `node --test collector/*.test.mjs`。测试使用内存 SQLite 和模拟的绑定，不访问网络，也不验证线上部署。

接入自有环境时，先在私有部署配置中将 `DB` 绑定到目标数据库，确认限流命名空间示例值与同一账号内的其他服务不冲突。使用 [schema.sql](schema.sql) 初始化两张表和到期索引。请勿将私有部署配置或统计导出提交到公开仓库。

已获授权的维护者可在已配置的私有环境中使用 [Wrangler D1 命令](https://developers.cloudflare.com/d1/cli-commands/)查询，如下例按版本和分类查看最近七个 UTC 日期的计数。

```powershell
wrangler d1 execute ae-ad-studio-feedback --profile ae-ad-studio --remote --command "SELECT v, kind, topic, SUM(n) AS total FROM daily WHERE day >= date('now', '-6 days') GROUP BY v, kind, topic ORDER BY total DESC"
```
