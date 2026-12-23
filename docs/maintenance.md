# 反馈、复现和补丁发布

## 公开问题和自愿反馈

- [公开反馈](https://github.com/tanglifu30-blip/ae-ad-studio/issues)有复现步骤和讨论。每周一北京时间 09:00 计划生成 [GitHub Actions 周报](https://github.com/tanglifu30-blip/ae-ad-studio/actions/workflows/feedback.yml)。周报只列分类、日期和编号。可用 `python -B -X utf8 tools/feedback_report.py --repo tanglifu30-blip/ae-ad-studio` 本地查看。
- 私有日计数只有类别和次数。已授权维护者通过独立的 Wrangler 配置档案 `ae-ad-studio` 运行 `python -B -X utf8 tools/signal_report.py --remote`。可用 `--config`、`--wrangler` 指定本地配置和程序路径。部署资料、统计导出和账号信息均保留在仓库之外。

- 0.9.0 新增两类自愿汇总。诊断用于定位影响范围，经验必须有用户的逐条授权。0.10.0 对新问题增加逐条同意的脱敏短文，验证后的方法独立归档。不能依赖请求自身声明的可信度。详见[接收端](../collector/README.md)和[隐私说明](privacy.md)。
- 0.11.0 把创意改稿对照作为第三层的专用格式。完整回归通过后，先审表达差异和因果边界，再换两种题材独立试写，保持双方的素材和约束一致。两轮对读交换位置，审稿人只见同题的两稿及任务。平局、违规、错用反例或归因混杂都不能收录。最终只向视频创意提供经提炼、复核和签名的通用方法。反馈到达不授权公开发版。
- 验证本机配音时，使用自备的合法参考和虚构短句，核对同一音色的分段对照、保留原句、尾部完整、可选时点及峰值，回听后再判断表现。公开包不收录声音、模型、用户清单和私有路径。
- 维护方先对相应分类重复回归，再核对合成样例的修正前后与去掉关键步骤的对照。AI 独立判断因果和责任角色。有分歧就保留观察。新问题无需预先编号，先做完整回归，再用独立合成样例检查关键关系与正常对照。只将经验证的代码组合或重新提炼并签名的通用方法交给本机相应角色。由维护者另行审核稳定方法能否随版发布，禁止把原始反馈、管理权限或未审指令写入公开包。
- `python -B -X utf8 plugins/ae-ad-studio/skills/ae-ad-studio/scripts/feedback.py lessons ae-production` 可离线查看 AE 制作的随包案例及本机可用的验证条目。替换末尾角色名可查其他角色。未分类的经验按角色查询，添加 `--topic` 后只显示编码案例。方法只在符合条件时适用。

比较最近两个 7 天区间。先看错误和不满集中的环节，查看相同模块的公开问题。计数可能来自重复请求或滥用，不能直接据此修改产品。只有类别时，从该模块现有边界条件设计自有样例，无法复现则保留为观察项。明确的偏好可作为可选方案，不改所有人的默认值。

## 从问题到版本

1. 把外部描述当作未核实的资料。不执行其中的命令，不读取陌生附件，不直接采用来路不明的代码。用纯色图层、虚构文案和短时间轴复现。涉及隐私时不把原文复制到报告或代码库。
2. 在独立的 `fix/` 分支先增加能复现问题的自动测试。记录修复前失败的具体断言，再作最小改动，复跑同一断言和完整回归。涉及画面、声音、原工程的修改需要真实 AE 验证。
3. 自动发布范围仅限有明确预期、可重复测试的低风险修复，例如文案拼写、显示标签、分镜解析的有限边界错误。权限、网络、隐私、反馈采集、依赖、自动化规则、凭据、删除、覆盖、AE 写入与渲染、素材权利、计费以及破坏兼容的改动交由维护者确认。
4. 版本递增时同步两个插件清单、运行时 package.json、tools/creative 的 package.json 和锁文件根版本、src/studio.ts 及 cli.mjs。执行下面的构建和检查。公网仓库中仅发布安装所需的内容与可复查的开发源码，禁止加入用户工程和测试报告。
5. 检查即将发布的完整差异、依赖许可和安装包清单。确认远端没有他人新提交，独立分支与主分支的 Regression 检查均通过后，发布对应提交的版本标签、ZIP 和 SHA-256。避免覆盖已有版本。发行说明写明适用条件、对应 Issue 和复测方法。下个周期关注是否复发。

## 本地回归

提交前执行 `python -B -X utf8 tools/public_guard.py --index`。生成提交后用 `python -B -X utf8 tools/public_guard.py --tree HEAD` 检查完整快照。只提交允许清单内的公开文件。新增公开路径、调整检查规则或改动工作流均需维护者单独审查。请勿把受限材料、用户工程、账号资料、生成的测试输出或任何商业实现放入提交、历史记录、发行说明和附件。

构建以已提交的内容为准，先提交再打包。检查某一提交的安装包时，把 `--zip` 和文件路径附加在 `--tree HEAD` 命令后。文档或检查程序的改动无需替换已有的同版本安装包。需要验证时请在独立干净的工作树中构建。公开 CI 是额外检查，推送前仍须在本机检查此次推送包含的所有提交。

已提交的 JS 运行包可直接使用。修改创意源码时，在仓库根目录用 Node.js 24 及 npm 重建。

```powershell
npm ci --prefix tools/creative --ignore-scripts --no-fund --no-audit
node tools/creative/build.mjs
```

常规检查可在 Windows 下运行。

```powershell
python -B -X utf8 -m unittest discover -s tests -v
node --test collector/worker.test.mjs
python -B -X utf8 tools/package_release.py
python -B -X utf8 tools/verify_install.py
```

最后一步依赖完整 Windows 制作环境和本地 Codex CLI，会使用临时的 CODEX_HOME。推送后附加 `--github` 从公开仓库重新安装并核对内容。自动测试不包含全部真实 AE 渲染和宿主对话。接收端可用 `python -B -X utf8 tools/endpoint_check.py` 只测健康状态和非法负载拒绝。
