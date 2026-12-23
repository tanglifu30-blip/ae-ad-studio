<img src="plugins/ae-ad-studio/assets/keyframe.png" width="84" alt="AE Ad Studio">

# AE Ad Studio · 游戏广告制作

在 Windows 上用 Codex 策划分镜，调用本机 After Effects 制作可编辑的游戏广告。可以先比较多个开头，再决定哪一版进入制作。

[下载最新版本](https://github.com/tanglifu30-blip/ae-ad-studio/releases/latest) · [反馈问题](https://github.com/tanglifu30-blip/ae-ad-studio/issues/new/choose) · [分类反馈与隐私](docs/privacy.md) · [版本记录](CHANGELOG.md)

| 你要完成的事 | 插件可以提供什么 |
| --- | --- |
| 改一条定稿的开头 | 从已核实的动作、选择和成长过程设计 1 至 3 版开头，标记回接帧和受保护区间 |
| 检查五列脚本 | 拆分镜号、时段、画面、口播和字幕，标记时长异常，按规则提示文案风险 |
| 处理口播改稿 | 对齐首稿、未奏效的中间稿和认可稿，区分本次喜好与可复用的写法 |
| 用本机 IndexTTS2 配音 | 按全文预判多音字和专名，逐段导演情绪和停连，生成备选，试听后对齐画面。引擎、模型与获准音色自行准备 |
| 制作可编辑工程 | 基于分层素材安排图层、关键帧、表达式和字幕，在独立副本中制作并检查 |
| 审片交付 | 按实际工程渲染、生成左右对照和图层索引，复查指定区间的画面和声音 |

## 安装

**反馈由你选择。** 新安装默认不发。匿名计数和诊断分别开启，解决经验每次都要先预览再同意。说“关闭匿名反馈”可停止全部反馈。详见[隐私说明](docs/privacy.md)。

## 四个协作角色

- **项目总控** 统筹交接、保护项与验收。宿主支持委派时可以独立调度，否则按相同分工依次执行。
- **视频创意** 负责全部创意决策。随包提供 17 条创意结构和 11 份方法手册，覆盖平台写法、开篇、发散筛选、反套路与口语化。创意工具可以离线工作。额外资料须在本机单独配置。
- **AE 制作** 负责可信 AEP 副本、动态文字、原始素材、动画、渲染与打包。
- **独立审片** 核对实渲结果、原声与受保护片段。素材授权、审美定稿与真实投放效果仍需分别确认。

本地 MCP 提供六个工具，包含结构检索、可选笔记、开头编排、分镜、风险初筛和制作交接。只需创意时不用启动 AE。先看[创作方法](plugins/ae-ad-studio/skills/video-creative/SKILL.md)和[制作规程](plugins/ae-ad-studio/skills/ae-ad-studio/references/execution.md)。

需要支持插件的 Codex 桌面环境和 CLI、Git、Node.js 22.13 或更高版本。准备好依赖后在 PowerShell 执行下面两条命令。安装前可检查[插件源码](plugins/ae-ad-studio)。

```powershell
codex plugin marketplace add tanglifu30-blip/ae-ad-studio
codex plugin add ae-ad-studio@ae-ad-studio-community
```

也可以从 Releases 下载名称以 `ae-ad-studio-` 开头的版本 ZIP 和同名 `.sha256`，用 `Get-FileHash` 核对文件。解压到固定目录，在包含 `.agents` 和 `plugins` 的目录中执行下面两条命令。

```powershell
codex plugin marketplace add .
codex plugin add ae-ad-studio@ae-ad-studio-community
```

打开新的本地对话，必要时重启桌面端。避免同时启用其他同名插件。创意服务及其运行依赖已打包，用户无需执行 npm 安装。

**第一次试用**可以只运行下面这条请求，先检查分镜功能。

> 使用 $ae-ad-studio 检查这段 4 秒脚本，整理两镜分镜，告诉我哪里可能读不完。只给方案，不启动 AE。
>
> | 1 | 0-1s | 两扇门同时出现 | 把所有果子都送回果园 | 选哪扇门？ |
>
> | 2 | 1-4s | 蓝门打开 | 走蓝色 | 蓝门打开 |

## 制作成片前

准备 Python 3.11+、OpenCV、NumPy、Pillow、FFmpeg 和 ffprobe，以及获得授权的 Windows 版 Adobe After Effects。可在自己的 Python 环境运行 `python -m pip install opencv-python numpy pillow`。对照视频需要带 drawtext 的 FFmpeg、微软雅黑粗体、Consolas Bold 和 Segoe UI Bold。AE 安装在非标准目录时，可将 `AE_STUDIO_HOST` 指向对应的 Support Files 文件夹。

从仓库或解压目录运行下面的环境检查。请勿公开粘贴完整检查结果，里面可能包含本地路径。

```powershell
python -B -X utf8 .\plugins\ae-ad-studio\skills\ae-ad-studio\scripts\ae_studio.py creative doctor
```

准备好有权使用的素材后，可以这样说。

> 使用 $ae-ad-studio 在新副本中做三个 3 秒开头。先确认能用的画面、动作帧和接回位置。后面的画面与原声保持不变，交付可编辑 AEP、对照视频和核验记录。

只有 MP4 时，先拆镜和盘点可用素材。单个视频无法自动恢复原工程全部图层。复用正文和逐帧一致性检查取决于源工程、编码及可用素材。文案初筛无法判断广告平台审核结果。

## 接入已有 AE 工程

可以提供可信 AEP、保持相对路径的素材目录、目标合成和对应成片，无需手写工程描述文件。插件在新副本中建立索引，支持明确指定的静态文字改稿、工程迁移和渲染。暂不支持任意工程的无损反向生成。新时间轴增加了动态文字安全区预检、可修复问题的候选稿，以及名牌去底板的自动取样与实渲验证。参见[操作步骤与限制](plugins/ae-ad-studio/skills/ae-ad-studio/references/workflow.md)。

## 别让人物从头喊到尾

例如“现场先很轻松，发现出错时慌一下，最后一句想笑又笑不出来。用我指定的本机 IndexTTS2 试录，台词不要改，给我同音色对比。” 视频创意按人物在每一刻知道什么来拆段。制作交付每段 WAV、完整干声和时间表，审片要听到转折、错音和实际停顿。只要试听就不启动 AE。

第一次中文试录前，视频创意会逐字读稿，按上下文标记易错音。比如“你还要还书吗？”里先读 hái，再读 huán。没有本机词表也照常工作。已有指定音按具体词义和位置保留，确实无法确定的专名才会先询问。只改变合成读音，保留汉字稿件和字幕。直接使用命令行时由会话模型先处理 `preflight` 的结果，中文合成需传 `--review`。操作见[配音分工和试录](plugins/ae-ad-studio/skills/video-creative/references/voice-direction.md)。

## 反馈与更新

从 0.9.0 起，本机安装与 GitHub 安装共用同一套[三层反馈规则](plugins/ae-ad-studio/skills/ae-ad-studio/references/feedback.md)。旧版明确开启的计数不会顺便开启诊断。三层都可以不用。

| 你想做什么 | 可直接对 Codex 说 |
| --- | --- |
| 查看三层状态及是否有草稿 | 查看匿名反馈状态 |
| 只统计版本、类别和评价类型 | 开启匿名计数 |
| 另提供故障、场景和影响等级 | 开启结构化诊断 |
| 核实某次修正的总结 | 这处已经解决，给我看拟分享的经验 |
| 停止所有发送、队列和预览 | 关闭匿名反馈 |

从 0.10.0 起，**新问题也能分享**。你明确确认具体修复且有复测依据时，对话里的 AI 自动总结触发条件、异常、最终有效动作和复测结果。能完整表达的继续只发代码。出现新问题、新操作或新证据时，先生成脱敏短文，无需选类别。

你会先看到拟发全文。只有在后续消息明确同意这一版，维护方和其 AI 才能收到并复验。开放摘要在接收库保留 7 个 UTC 日期。少见情况仍可能被辨认，请仔细检查。改一个字也需重新确认，可随时拒绝。证据不足的方法不自动入库。

0.11.0 支持[从多次改稿中学习](plugins/ae-ad-studio/skills/video-creative/references/revision-comparison.md)。例如改短了句子仍听不懂是谁在行动，换人时补出身份后才听清。你认可这个修改后，AI 可以整理“动作换人时点明身份”的适用场景和例外。拟分享的只有脱敏结构对照，不附各版原稿、原句或声音。你可以拒绝。另行同意后，维护方用新题材试写、换序盲评和反例检查。平局或单纯个人口味不入库。文字比较无法证明实际投放表现。

每个角色都能离线查询随包案例。验证通过的新方法先进入维护方相应角色的本机库，经发布审核后可随新版分发。已安装的版本不会远程改写你的技能文件。需要公开讨论时可另行提交[公开问题](docs/feedback.md)，请勿附上客户资料。

用 GitHub 插件源安装的用户可执行 `codex plugin marketplace upgrade ae-ad-studio-community` 刷新源，再在插件管理页核对已安装版本。使用 ZIP 的用户请下载新版并解压到新目录。先保留原工程与旧版本，升级后用测试副本复核。

插件免费使用，无购买入口。现有本地功能无需注册作者的账号或连接订阅服务。未来如推出可选的付费服务，将另行说明功能、价格、数据范围和使用条件。参见[免费版与后续服务](docs/editions.md)。

所需宿主、软件、字体及素材需另行具备使用条件。项目独立开发，与 Adobe、OpenAI 无官方隶属关系。第三方运行库的许可见[依赖声明](plugins/ae-ad-studio/creative/server/THIRD_PARTY_NOTICES.txt)。

[制作工作流](plugins/ae-ad-studio/skills/ae-ad-studio/references/creative.md) · [维护及回归](docs/maintenance.md)

### 可选的使用前更新

从 0.7.4 起，使用官方 GitHub 默认分支安装的用户可告诉 Codex “同意在使用 AE Ad Studio 前自动升级”。默认关闭，首次切换到支持本功能的版本需手动升级一次。用户明确同意后，技能在本机执行 ae_studio.py 的 updates enable --agree，随后每次任务开始的 doctor 检查 GitHub 正式版。updates status 查看状态，updates disable 撤回同意。固定标签、本地 ZIP 和其他来源不会自动换源。更新和匿名反馈可分别选择。

新版先在临时目录安装，核对发布标签、市场来源和插件文件后调用 Codex 市场升级。启用后，下载子进程也可沿用宿主指定的本机回环 HTTP 代理，只接受本机 IPv4 回环地址和明确端口。普通网络错误延后，升级校验失败时尝试恢复市场和插件缓存。遇到断电、占用或系统权限拒绝写回，需要保留恢复目录并核查。已打开的对话可能需要重新加载或新建会话。
