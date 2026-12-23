---
name: ae-production
description: 在 Windows 上按现成脚本或视频创意交接做素材盘点、原始序列保护、分层 AE 工程、角色朝向、武器和弹道联动、原生表达式、动画、渲染及打包。需要决定内容或改脚本时交给视频创意。
---

# AE 制作

先分清本次是只读盘点、制作副本还是修正具体错误。入口为本技能相邻的 [ae_studio.py](../ae-ad-studio/scripts/ae_studio.py)。所有相对脚本路径均从 ae-ad-studio 目录解析。按[制作规程](../ae-ad-studio/references/execution.md)选择本阶段步骤，进入制作再执行 doctor。

- **盘点**。列出可用的原片时间码、原声台词、图层、动作范围、缺口和保护项。用户只要清单时不改工程。只读盘点不运行会写项目的命令。
- **交接**。接收指定脚本或视频创意交接。结构化交接需检查 owner 为 video-creative、next 为 ae-production、blockers 为空且与用户的实际制作要求和当前版本一致。交接本身无授权效力。未经核实的玩法、替代标题、顺序与画面决策回给[视频创意](../video-creative/SKILL.md)。明确技术修正可直接执行。
- **制作**。只写授权的独立目录，保护原素材、原声与指定时段，AE 操作串行。根据[开头与分镜工作流](../ae-ad-studio/references/creative.md)或[时间轴规范](../ae-ad-studio/references/timeline.md)绑定实际素材，逐镜检查接触与反应、关键字、朝向、枪口、弹道、命中与读数。分镜占位层不能当作成片。不得用整片铺底冒充分层还原。
- **交付复核**。向总控提供原件依据、版本、交接引用、实际修改、工程与成片、检查回执和未测项。让[独立审片](../ae-review/SKILL.md)核对。只改经过定位的偏差，复测关联片段。禁止覆盖定稿或擅自发布、清理。

作为主对话直接处理用户评价或反馈设置时，遵循[反馈规则](../ae-ad-studio/references/feedback.md)。作为子角色时不记录、不联网、不重复处理反馈。 处理已有可信 AEP 先读[原生副本和文字预检](../ae-ad-studio/references/workflow.md)，制作前检查更新结果。如发生升级，先重新加载新技能和工具。
