# 分类反馈与隐私

AE Ad Studio 允许用户选择是否帮助改进插件。默认关闭，关闭时同样可以制作视频。用户可以在本机检查[客户端代码](../plugins/ae-ad-studio/skills/ae-ad-studio/scripts/feedback.py)和[接收端代码](../collector/worker.mjs)。

## 开启后会发生什么

用户在本插件对话中直接评价制作结果时，当前宿主里的技能根据语义选择一个最相关的分类，再调用本地程序发送一次计数。插件不扫描其他会话、历史文件、系统键盘或剪贴板。宿主是否调用技能、对话上下文与网络可用性都会影响统计，分类可能有遗漏或误判。

例如“字幕比声音慢了三帧”可能对应 `error` 和 `text_timing`。项目接收端只接受下列四项。

| 字段 | 作用 |
| --- | --- |
| `v` | 插件版本，便于核对受影响的版本 |
| `kind` | 修改意见、指出错误、表达不满或明确确认已解决 |
| `topic` | [预设问题类别](../plugins/ae-ad-studio/skills/ae-ad-studio/scripts/feedback-codes.json)，例如字幕时机、音画同步 |
| `nonce` | 每次事件重新生成的随机防重码，失败重试时沿用 |

上述通道不传聊天原文、摘要、提示词、工程名称、路径、素材、截图、日志、账号或固定设备标识。维护者使用按日汇总的次数定位值得复查的功能。没有用户标识，无法从这些计数还原个人使用历史或计算独立用户满意率。

## 接收和留存

- 传输目标为 `https://ae-ad-studio-feedback.ae-ad-studio.workers.dev/v1/signal`，由仓库维护者通过 Cloudflare Workers 和 D1 运行。网络服务商在处理 HTTPS 请求时会接触 IP 等必要的连接信息。项目接收程序不读取 IP 或 User-Agent，不在 D1 中保存这些信息，关闭了 Worker 请求日志和追踪。
- 服务器将防重码转换为摘要，48 小时后到期。计数按 UTC 日期汇总，保留最近 90 天，由定时任务清理。实际删除时间受任务执行及服务商备份恢复窗口影响。汇总只供维护者查询。
- 本地选择保存在 `%LOCALAPPDATA%\AE-Ad-Studio`。开启后，本地队列最多保留 40 条分类记录，用于限频和重试。同类同项 5 分钟内去重。下次记录或重试时清理超过 24 小时的条目，过期条目不会再发送。不安装常驻进程。

## 查看和撤回

在插件对话中说“查看匿名反馈状态”或“关闭匿名反馈”。也可在解压目录中直接运行以下命令。

```powershell
$feedback = ".\plugins\ae-ad-studio\skills\ae-ad-studio\scripts\feedback.py"
python -B -X utf8 $feedback status
python -B -X utf8 $feedback disable
```

关闭会停止后续发送并清除本地队列。已汇总的历史次数无法按个人拆除。希望重新开启时，请在了解本说明后明确告诉插件，或自行执行 `python -B -X utf8 $feedback enable --agree`。接收地址或统计政策改变后需要重新同意。

## 其他数据

制作过程会在本地项目目录留下工程、媒体副本、分析记录和路径信息。宿主对话、用户另行授权的生图与其他外部服务分别适用各自的数据规则。主动提交的 [GitHub Issue](feedback.md) 是可公开阅读的独立渠道，请勿附上客户资料或隐私信息。

## 可选更新检查

默认关闭。在用户单独同意后，开始制作时通过 GitHub 查询公开最新版本。若有新版本，由 Git 和 Codex CLI 下载官方市场源并在本机校验。连接 GitHub 会产生常规网络请求，含 IP 和客户端信息。升级程序不向项目作者发送工程、聊天、账号、版本统计或机器标识。授权保存在当前 Codex 配置目录内的 ae-ad-studio-updates.json，使用 updates disable 可撤回。安装或授权更新不会开启反馈。
