# 桌面工作流程

当命令返回 `codex_review.required` 或发现技术疑点，按[自主复核与修正](recheck.md)接手，修正后重新实渲和判读。不得把批量复核分派给用户。

所有路径都由当前任务确定。下文的 PowerShell 示例用 `$cli` 表示本技能目录下 `scripts/ae_studio.py` 的绝对路径，`$P` 是一条广告的项目目录，`$R` 是原视频。执行后读取 JSON 的 `ok`、`data` 或 `error`，检查进程退出码。避免在控制台输出长清单或密钥。

制作细节见 [分层流程](production.md)，测量与证据见 [R01 至 R05](quality.md)、[R06 至 R12](measurements.md)、[R13 原帧、R14 朝向](actors.md) 和 [R15 至 R17 战斗与索引](combat.md)。

## 一　只分析或开始制作

```powershell
python -B -X utf8 $cli doctor
python -B -X utf8 $cli analyze --ref $R --project $P --title "广告工作名"
python -B -X utf8 $cli status --project $P
python -B -X utf8 $cli frames --project $P --label picks --at 0 8 16
```

- `analyze` 只接受不存在的新目录。已有插件项目先 `status`，读取 `project.json`。原文件保留在收到的位置。若已有素材，可在分析命令中多次追加 `--assets "hero=$heroZip" --assets "enemy=$enemyDir"`。支持 ZIP、文件夹、PNG、JPEG、WAV。
- `analysis/timing.json` 保存原时间戳和变帧率取样映射。`motion.json` 保存相邻帧运动线索。观看 `board/index.html` 或查看 `board/sheet-*.jpg`，用 `board/frames.json` 对应帧号。`shots.json` 是机器候选，按实际画面复核切点、遮挡、白闪、冻结、相机和 UI。`frames` 可在任意批次取最多 96 张完整画幅。新取样换标签，禁止覆盖。
- 用自然语言补齐 `analysis/素材需求.md`，逐行填“帧段｜内容与动作｜已有文件｜缺口与影响｜建议放置位置｜可否代做”。用户有本机路径时直接读，无须重复复制。缺失项建议按 `输入/角色`、`输入/敌人`、`输入/美术`、`输入/品牌与声音` 放置。检查原声、Logo、文案、字体的准确性。读不清的必要文字要标待确认。
- 在 `specs/制作要求.md` 记下角色映射、选将次数、场上已有角色、每张卡、选择、后续技能、命中对象、字幕、音效起点、镜头段、禁止改动、最新更正和目审例外。如需补图，标记生成来源和使用版本，为设计师保留原图与提示词。优先准确复用已指定的序列。自动抽帧没有恢复被挡住的分件，需明确哪些补绘或重做。

## 二　选素材与自动 K 帧

```powershell
python -B -X utf8 $cli catalog --project $P --role hero --source $heroZip
python -B -X utf8 $cli asset-frames --project $P --role hero --index $selected --label hero_pose
python -B -X utf8 $cli stage --project $P --role hero --index $selected --asset hero_attack --sequence-use action
python -B -X utf8 $cli track --project $P --label enemy_center --interval 10:32 --box 110 318 76 96 --pin 23 --tolerance 1.2
```

仅供试选、无需作为素材记录的抽帧和角色小样，可在 `frames` 或 `asset-frames` 命令追加 `--temporary`。这些样本单独登记到 `checks`。用于生图的参考、最终分镜和动作依据请使用默认的持久取样，保留原始路径。若临时样本后来被选中，记录原路径到 `输入/内置生图/prompts.json` 或 `specs`。清理时检测到制作记录引用会保留整批并报告。未登记的试选目录不得按名称自动删除。

从 `analysis/assets-hero.json` 的 `items` 挑选正确序列。先查看取出的首帧、中帧和末帧，匹配身份、动作与方向。若独立图标因连续编号被识别成了序列，使用 `stage --member 0` 只取第一张静图，下一张用新素材 id 和相应序号。`index` 从 0 开始。一次 `stage` 只复制要用的一组，报告帧数、画幅、路径并记录哈希。编号跳跃、大小写冲突、可疑路径和尺寸变化先处理。按动作长度决定循环次数。受保护的原序列禁止时间重映射，单次攻击和退场必须完整。移动角色的原画核对后，用 `--drawn-facing left` 或 `right` 登记。退场用 `--sequence-use exit`，在方案里用 `inherit` 对应行进层。切勿把任何素材包编号泛化为固定动作。

另可运行 `camera --project $P --label pan01 --interval 10:32 --pin 23` 估计单镜头位置、缩放和旋转键。检查 `analysis/camera-pan01.json` 的疑点和静态背景。无把握的步骤暂按上帧处理，需校正后再用。以整片时间的键值为准，核准后可在简稿中填 `"camera":{"estimate":"pan01","reviewed":true}`。多个镜头需按段拆分和对齐，防止切点间错误插值。

跟踪框按原片左上角的 x、y、宽、高给出。选择有明确纹理的稳定局部，避免被特效完全遮挡。按单个镜头分段，指定必须保留的关键帧。查看 `analysis/track-标记.json` 的 `keys`、`scores`、`require_review`，遮挡前后手工校正。压缩误差只相对于跟踪采样。跟踪屏幕运动后如另加镜头，需要先还原到场景坐标，避免双倍位移。

跟踪被挡住的物件时，在同一位置找到清晰帧，避开遮挡物，按复核过的框中心补点。以下均为示例。先按素材颜色写出 `$guard` 指向的 JSON，例如 `{"target":[{"B-R":[15,255]}],"min_target":0.20,"occluder":[{"R-G":[32,120],"B":[104,255]}],"max_occluder":0.14}`。颜色条件使用 [测量规则](measurements.md) 的取值方式，可只声明目标或遮挡物。

```powershell
python -B -X utf8 $cli track --project $P --label prop02 --interval 50:92 --box 102 188 46 44 --seed-frame 43 --occluded 50:57 --guard $guard --correct 57 125 210 --correct 73 151 269 --pin 79
python -B -X utf8 $cli camera --project $P --label recoil --interval 70:89 --anchor 40 36 260 82 --max-shift 24 --tolerance 0.1
```

`--seed-frame` 在同一框位取得干净模板，`--correct` 在可见帧给出中心并重置模板，`--pin` 只强制保留已有的点。`--occluded`、`--correct` 可多次给出。遇到身份颜色不符、匹配多解、低置信或命中搜索边界时暂用上一个可信位置，不更新模板。逐帧复核 `reasons`。无法判断的段落先推算运动，再用前后帧和接触条件约束，单列说明。`camera --anchor` 只估算相对第一帧的背景平移，选取起始和结束时都可见的固定纹理，搜索半径大于最大位移。

## 三　建工程、复测、交付

涉及射击时，在动画开工前独立列出每人预期的切换和发射清单，按 [战斗联动](combat.md) 编排。把拾取前后、刚出膛和同帧多目标列为必看片段。`check` 确认结构后再试渲。`publish` 自动输出 `Preview/图层索引.html`，复核时从审片页进入，试查至少一处实际案例。发布后对有绑定的版本追加 `combat --project $P --version V01 --pixels` 并按返回的 `state` 区分完整、局部和失败。

```powershell
$plan = Join-Path $P 'specs/shot01.json'
python -B -X utf8 $cli check --project $P --plan $plan --version V01
python -B -X utf8 $cli repair --project $P --plan $plan --version V01 --out candidate01.json
python -B -X utf8 $cli rough --project $P --plan $plan --label firstPose --at 0 8 14 15 16 22
python -B -X utf8 $cli rough --project $P --plan $plan --label firstMove --interval 8:23
python -B -X utf8 $cli build --project $P --plan $plan --version V01
python -B -X utf8 $cli render --project $P --version V01 --interval 10:32
python -B -X utf8 $cli publish --project $P --version V01
python -B -X utf8 $cli verify --project $P --version V01
python -B -X utf8 $cli audit --project $P --version V01
```

按实际需要选步骤。`repair` 仅在规则指定了唯一可执行修法时使用。新文件位于 `specs`，先看变更和剩余问题，再把 `$plan` 切到确认过的新文件重新检查。`check`、`repair` 和 `build` 可用 `--media` 指向既有工程的素材根，引用保留相对路径。禁止直接覆盖源工程。版本编号只用英文字母、数字、下划线与短横线。

`rough` 仅在独立临时目录构建并复开 AE。抽帧时 `--at` 最多给 256 个严格递增帧号，返回的 `selected` 是短片各帧对应的原时间。连续段使用 `--interval`，两者均省略则渲整片并做分层、事件、位置与震屏检查。成功后只保留登记在 `checks` 中的试看片，不产生新版本。试做无需对外发片，不代表已交付。失败时查看独立工作区并修稿。

`build` 先做结构与素材检查，再用隔离的 AE 进程制作 `versions/V01/AE/Master.aep`。`render` 只产生分段审片件，可用 `--comp` 指定合成名。`publish` 在全新目录解压工程包，核查素材引用，从 MASTER 渲染。选用原始 AAC 音轨时逐包校验，否则以对齐的 WAV 输出 AAC，原片无声时保持静音。`verify` 逐项读取当前交付包并和工程目录、依赖清单比对，返回最近一次 AE 验收证据。有转向时，执行 `actors --native --pixels`，查实际工程中的身体、挂件和方向，再按原画独立测量可见画面。检查指定的外部 AEP 时使用 `inspect-aep --aep $path`，只接受可信用户工程，不改原件。它核对文件引用及结构，无法单凭引用首帧确定整个序列完整。

复测旧版时可追加 `audit --rules $extra --details`，逐点给出证据。不要写入已封存文件夹。项目内原始来源丢失时先看 `verify`，区分本地工程依赖、外部原件和能否重新取证。所有测量均使用真实左右两路源，不能把对照视频拆成两栏再拿它自己作证。时间基统一按有理数换算。验证修订短片时按原采样率独立取段，不能沿用为整片推算的浮点秒数。

`versions/V01` 下的 `Preview/逐帧审片.html` 可本地打开。空格播放，左右箭头逐帧，Shift 加方向键约一秒，L 循环当前段。若有「待复核」按钮，逐个跳转检查未测片段、黑白场、停顿及听审点。结合 `验收记录.md`、`checks.json` 和 `frames --version V01` 核查。出现合成、缺字体、存盘、渲染等错误，检查独立工作区的 `ERROR_*.aep` 及报告。禁止强关用户的 AE。恢复时保留现有文件，新构建换版本号。

## 四　局部修订

基于可重建的 `versions/V01/source.json` 另存 `specs/revision.json`，明确允许变化的合成、素材和半开帧区间。避免修改共享合成造成首批人物也被替换。新稿执行 `check` 和 `build` 后按范围交付。

```powershell
python -B -X utf8 $cli publish --project $P --version V02 --previous V01 --allow comp/card_mid --interval 46:67
```

多段和多项分别重复 `--interval`、`--allow`。新增资产用 `asset/素材id`。验收约定、来源或例外发生变化时，另核对 `qa/checks`、`qa/review`、`qa/exceptions` 的差异并显式声明允许项。禁止为通过验收删除规则或放宽门槛。仅当用户明确要求整片改动时才使用 `--full-scope`。交付左上版右新版的修订对照和带前后余量的短片。首次选将、先前修正、共享预合成和音轨需回归验证。若用户手改 AEP，先检查和保护，不能从旧 JSON 重建并覆盖。

## 五　认可与收尾

```powershell
python -B -X utf8 $cli approve --project $P --version V01 --confirm APPROVE-V01
python -B -X utf8 $cli cleanup-plan --project $P
```

以上仅在用户明确选定 V01 时适用。可选回早期版本。没有删除授权时停在清单，清单含目标、跳过项、预计字节、定稿版本和收据。用户已明确要求清理时，核对结果与授权完全一致后使用这次返回的 `receipt`。以下会永久删除清单中核实归属的项目文件。

```powershell
python -B -X utf8 $cli cleanup --project $P --version V01 --receipt $receipt --confirm CLEAN-EXCEPT-V01
```

删除前先用独立副本重开，重新计算清单和哈希。删除前后都将当前 AEP、打开说明和每份媒体与工程 ZIP 逐一比对。删除后再重开、修改副本、试渲、比较、统计实际空间。旧版本、已登记的试看片、失败缓存和淘汰版检查报告按清单处理，保留选定版的验收记录。附加的少量具名 AE 网络诊断日志仅在验证保留版时单列，原件不删。待删项仍须完全匹配原清单。未知、手改、链接、共享文件及旧流程未登记的目录不自动处理。遇到变化重新盘点，不能通过改清单、重登记或解除保护强行清理。保护 `media`、`specs`、输入库和用户工作文件。不要清空系统回收站。报告实测删除项、跳过项、物理空间变化和复核结果。

### 让定稿验收独立于草稿

- 将正式验收资料放在明确的 `验收/定稿编号` 下。文件夹名只用于定位，核验 `version`、工程摘要和成片来源。原版与新版本的对照片应能独立播放。旧目录内的定稿证据按内容归位，保留被引用的慢放、层号表和原图。更新导览，清点所有链接，再实际打开页面检查视频切换、首尾帧、逐条跳转和 PNG 解码。
- 用 `--temporary` 标记纯试选和淘汰版本候选的只读复核。不要边渲染边打开中间输出。文件仍被占用时先查看返回的 `pending_cleanup`，待释放后重新盘点，不能重建已经成功交付的版本。绝不按通配符删除。核对每次运行的清单归属和摘要，发现新文件、手改或引用就保留。
- 旧项目中的非登记目录不参与自动清理。对用户已明确授权的旧草稿和临时材料，单独核实制作来源、定稿依赖及审核链接，建立逐文件清单并再次比对。无法确认归属的文件保留并说明。在清理后重跑 `verify`、`actors` 和导览测试，报告删除的逻辑字节与实际释放空间的区别。

## 接入外部 AE 工程

只处理用户信任并授权打开的本机工程。AE 在打开时可能读取既有的绝对路径、表达式或第三方效果。先准备可信的本地媒体根目录，保留相对目录结构。需要目标合成和参考片的时长、画幅、帧率一致。工具只在新的输出目录操作副本，不修改用户原工程，也不将其转换为可完整重建的时间轴。

~~~powershell
python -B -X utf8 $cli adopt --aep $aep --media $media --ref $R --comp "MASTER" --out $new
~~~

查看新目录的 native-index.json，按合成找到图层名称、AE 层号、入出点、关键帧数量、表达式标记和静态文字。若用户要求改字，使用原输入和另一新目录，追加以下参数，层号按实读索引填写。若仅需交付原版可单独追加 --deliver。

~~~powershell
python -B -X utf8 $cli adopt --aep $aep --media $media --ref $R --comp "MASTER" --out $delivery --edit-comp "MASTER" --layer 2 --text "出发" --fit --deliver
~~~

--fit 只缩小可安全修改的静态点文字以适配原局部范围。锁定文字、动态文字、共享分支、素材歧义、无法确认的序列或代理需要人工核实。--deliver 将参考片整轨音频用于成片，从独立解压副本实渲，并输出 AE工程.zip、Preview 和 delivery.json。仅交付验证完成且已经过内容复核的文件。原生接入没有验证所有嵌套动效、遮挡、第三方依赖和视觉意图。不要把工作目录、脚本或本机路径索引作为客户工程附件。

## 文字与名牌

check、repair 和 build 默认检查新时间轴的可见文字，基于本机字体、动画、描边、位置和旋转估算安全区域。上下左右默认各预留相应画幅尺寸的 4%。无法安全测量会暂停。repair 只在复验通过时将调整写入新候选文件。半透明遮挡等不确定项会标为需要看图。对于明确指定的 badge 去底板规则，保留 remove、keep 和 text 即可。可推断时自动选稳定取样帧与保护区域，主合成额外用黑白底测不透明度。嵌套名牌只做支持的关层差分。若物件始终运动或无净空，先提供经确认的显式 visual。自动取样不会覆盖已有设置。

开头变体使用独立命令，新稿通过后用新路径重新 build 并生成匹配的审片索引。

~~~powershell
python -B -X utf8 "$SK/creative_bridge.py" fit-text --baseline $baseline --plan $plan --spec $art --output $newArt
~~~
