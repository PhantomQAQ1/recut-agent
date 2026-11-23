# ReCut（开镜）· 迭代计划书 v2.0

| 项 | 内容 |
|---|---|
| 文档版本 | v2.0（迭代规划，非功能基线） |
| 日期 | 2026-11-23 |
| 状态 | 待评审 |
| 上游文档 | [PRD.md](PRD.md)（v1.0，功能基线，2026-11-17） |
| 代码基线 | `d730d17`（`main`；工作区另有未提交的 `poster/`、`build.ps1`） |
| 参考 | whiteboard-teacher-video、penshot 0.4.8、知乎长文（**未能获取，见 2.4**） |
| 覆盖周期 | 2026-11-23 → 2027-03-14（16 周） |
| 一句话 | 把 ReCut 从「分镜文本工作台」推进成「开镜台」：**在花钱生成之前，先把镜头开一遍**。 |

> **开镜**：影视术语，指正式开拍前的取景与试机。这里借作产品隐喻——在把预算交给视频模型之前，先低成本地把这条片子「放一遍」，看节奏、看连续性、看哪里站不住。

---

## 1. 复盘：我们现在到底有什么

### 1.1 能力现状（以代码为准）

| 模块 | 状态 | 实证 |
|---|---|---|
| 正向两阶段生成 | ✅ | `forward_agent`（编剧 a1 / 导演 a2 / 适配 a3）+ `forward_adapter`；`/plan` → `/shot` → `/refine` |
| 逆向解析 | ✅ | `reverse-storyboard-mcp`（硬切分镜 + 逐镜证据），`REVERSE_ENGINE=mcp`，不可用自动回退内置抽帧 |
| 角色 / 标签资产 | ⚠️ | 只有文字锚点 + 配色，**没有参考图**；`characters.consistency` 空置 |
| 故事板编辑 | ✅ | 重排 / 撤销 50 步 / 快捷键 / 镜头级角色绑定 / 锚点命中提示 |
| 导出 | ⚠️ | Markdown、CSV 可靠；剪映草稿「占位图 + 文字轨」，**未在真实剪映验证** |
| 部署 | ✅ | 多阶段 Dockerfile、魔搭创空间手册、`/api/bootstrap` 持久化自检 |
| 数据搬迁 | ✅ | `/api/v1/data/export` 与 `/import`（v1） |
| 观测 / 埋点 | ❌ | 无任何事件记录，只有 uvicorn 日志 |
| 时间轴 / 预览 | ❌ | 无。分镜是静态卡片 |
| 连续性 | ⚠️ | 只有「锚点命中了几镜」的**提醒**，不是**记忆** |
| 资产交接 | ❌ | 提示词是孤岛，首帧要用户自己生、自己传 |
| Agent 协议 | ⚠️ | 逆向有 MCP；正向只是可复制的 Python 包 |

### 1.2 文档与代码的偏差（v1.0 已经落后于实现）

| v1.0 PRD 写的 | 代码实际 | 影响 |
|---|---|---|
| 「模型接入待配置」 | 已切魔搭 API-Inference，含 `response_format` 降级与突发限流退避（`fdcb6ce`、`1bdf04e`、`7e4eabe`） | 文档低估了完成度，对外沟通失真 |
| 「公网部署未开始」 | 已有 Docker 镜像、创空间手册、`/api/bootstrap` | 同上 |
| 「逆向等距抽 6 帧，可用 PySceneDetect 改进」 | 已接 `reverse-storyboard-mcp` 硬切 | 已知限制项过时 |
| 「59 项测试」 | 实测收集 **80 项**（见 1.4） | 基线数字不准 |
| 「一次性 `/generate` 前端未用」 | 仍存在，且内部已复用同一 Agent | 两条路径并存，后续会分叉 |

> 结论：v1.0 应当被降级为「功能快照」，不再作为验收依据。本文件接替它的**规划**职责。

### 1.3 三个卡点（用户视角，不是功能清单）

**卡点一：看不见节奏。**
用户拿到 8 张卡片、每张 4 秒，脑子里拼不出 32 秒的成片是什么样。他只能去生视频——而可灵/即梦是按秒计费的。**改一个镜头的代价是「重新生成一遍」而不是「重新看一遍」**，于是用户倾向于不改，最终交出一版自己也不满意的片子。

**卡点二：提示词是孤岛。**
`prompt` 生成得很好，但用户还得：打开即梦 → 粘提示词 → 生图 → 下载 → 回到 ReCut → 上传首帧。中间任何一步断掉，`reference_image_id` 就是空。系统不知道"这一镜的素材到底有没有"。

**卡点三：一致性靠自觉。**
现在的锚点命中统计是「你漏写了，我标黄」。它不回答更难的问题：**第 5 镜的服装和第 3 镜冲突吗？道具在第 7 镜被烧掉了，第 8 镜怎么又出现了？故事时间有没有倒流？** 这些不在任何数据结构里。

### 1.4 基线实测（2026-11-23，本机）

| 项 | 结果 | 说明 |
|---|---|---|
| `pytest` 收集 | **80 项** | `forward_agent`、`reverse_mcp`、`data_port` 带来了新增覆盖 |
| 指向工作区 DB/上传目录 | 77 通过 / 2 失败 / 1 错误 | 3 项均为目录权限，与业务逻辑无关 |
| 默认临时目录 | 50 项 error | 沙箱拒绝在 `%TEMP%` 创建 sqlite 文件；**非代码缺陷，但暴露测试对环境有隐式依赖** |
| 前端 | 仅 `vue-tsc` 类型检查 | 无任何自动化测试 |
| CI | 无 | 回归全靠手动 |

**这直接进入 v1.1 的范围**：测试要能在干净环境里一条命令跑完，否则后面三个版本没有安全网。

---

## 2. 外部参考：只搬机制，不搬功能

三个链接里有两个可以完整读取。下面的拆解刻意停在「机制」层——直接抄功能会得到一堆不属于这个产品的部件。

### 2.1 whiteboard-teacher-video：把画面当成时间的纯函数

这是一个「讲解稿 → 手绘会动的画面」的 skill，核心不是画得好，而是**渲染足够便宜，便宜到可以反复试错**。

| 机制 | 它怎么做的 | 为什么重要 |
|---|---|---|
| **画面 = `renderAt(t)`** | 页面代码就是 `t` 的函数，与「之前播过什么」无关 | 改一页只重渲这一页（≤1 分钟），不需要重跑生成 |
| **代码逐笔绘制** | rough.js 手绘线条 + 文字逐字写入，讲到哪里画到哪里 | 零生图 API 成本；且"手绘感"比"精确"更像人做的 |
| **音画对齐** | 先配音拿到真实时长，再让分镜时长服从音频（`voice.js` 由脚本生成） | 视频的硬约束是时间，不是文案 |
| **质检闭环** | `lint` 只查硬错误 → 每页抓图 → **逐页用眼睛看** → 再改 | 作者明确写：lint 全绿 ≠ 画面对 |
| **交付节奏** | 先出残片（渲一页 1 分钟）→ 先交付 → 收反馈 → 再改 | 完美主义是交付的敌人 |

**不搬的**：本地 Chromium 渲染管线、frametell 引擎（AGPL-3.0-only）、130MB 依赖、29 个组件库。ReCut 是 Web 应用，用户浏览器就是渲染器；引擎许可也不该污染一个可能商用的项目。

### 2.2 penshot 0.4.8：声明式指令 + 资产交接 + 连续性

它解决的是「剧本太长模型吃不下」「角色换装视频不连贯」「多模型适配复杂」。

| 机制 | 它怎么做的 | 为什么重要 |
|---|---|---|
| **只出指令，不出图** | 默认不调用任何生图/生视频 API，只产出 `asset_plan` 与镜头提示词 | 把成本留在下游，自己保持轻 |
| **资产交接协议** | 下游生成后回填 `asset_manifest`，按 `asset_id` 解析，改名走 `asset_id_map` | 提示词「带着清单走」，链路不断 |
| **连续性守护** | 三级记忆 + Chroma 向量检索 + 快照 + 三视图 | 一致性是数据问题，不是提示词问题 |
| **时长适配** | 按模型限制切分，接受 ±10% 偏差 | 不同平台时长上限不同，不能写死 |
| **多端** | SDK / REST / MCP / A2A / LangGraph | 分发不靠 UI，靠协议 |
| **可追溯** | 每个片段能双向回溯到原剧本位置 | 改稿时知道改哪一句 |

**不搬的**：LangGraph 多智能体编排、Chroma、Redis。ReCut 是单机 SQLite、单项目 ≤24 镜、单人维护——为 24 个镜头引入向量库和消息队列，是拿运维成本换不需要的精度。

### 2.3 迁移决策表

| 机制 | 来源 | 落到 ReCut 的形态 | 决策 |
|---|---|---|---|
| 确定性 `renderAt(t)` | whiteboard | Timeline IR + Canvas 解释器 | **搬（核心）** |
| 逐笔绘制 | whiteboard | DrawOp DSL（受限白名单） | **搬，大幅降复杂度** |
| TTS 驱动时长 | whiteboard | `duration_ms` 重定时 | **搬** |
| lint + 抓图人眼 | whiteboard | animatic lint + 三帧校验面板 | **搬** |
| 本地 Chromium 渲染 | whiteboard | — | 不搬（改前端录制） |
| frametell 引擎 | whiteboard | — | 不搬（AGPL + 体积） |
| 29 个可复用组件 | whiteboard | 先做 6 个基础 op | 缓搬（v2.0 再看） |
| 声明式指令 / `asset_plan` | penshot | Storyboard → Asset Plan | **搬** |
| `asset_manifest` 回填 | penshot | `recut.manifest/1` | **搬，改文件协议** |
| 三级记忆 + 向量检索 | penshot | 结构化 Continuity Ledger | **改造**（不引向量库） |
| 多智能体 LangGraph | penshot | 单后端串行 + 并发 3 | 不搬 |
| REST / MCP / A2A / SDK | penshot | MCP + REST | 部分搬（A2A 缓） |

### 2.4 资料可达性说明

知乎链接 `zhuanlan.zhihu.com/p/2083941467861542148` **未能读取**。已尝试：直连、`appview` 移动页、`api.zhihu.com`、`www.zhihu.com/api/v4`、Bing 站内检索、第三方代理，全部返回 403 / 参数异常。本文档**未纳入该文内容**。

如果其中包含硬性约束（例如指定的商业模式、竞品边界或技术选型），请评审时补充——它可能影响 §3.2 的 H1 判定和 §6 的形态选择。

---

## 3. 方向：从「分镜表」到「开镜台」

### 3.1 定位重述

> **ReCut 不做「生成」，做「生成之前的决定」。**
>
> 输入一句创意，输出一条**能在 3 分钟内看一遍、改一改、再拿去生成**的分镜时间轴。

这句话把三件事钉死了：

1. **不碰生成成本**。不接生图/生视频 API，只出指令和清单（penshot 的边界）。
2. **必须有「看」的能力**。文本分镜只有「读」，读不出节奏；所以要 animatic（whiteboard 的边界）。
3. **改的代价必须接近零**。单镜重渲 5 秒 vs 重新生成 1 分钟 + 花钱，这是产品存在的理由。

### 3.2 三条可证伪假设

每个版本对应一条假设。假设不成立，就砍掉那个版本，不硬推。

| 编号 | 假设 | 验证方式 | 杀掉的条件（Kill） |
|---|---|---|---|
| **H1** | 生成前能看到 animatic，会把「首版通过率」（基线待测，先验估计 <30%）提到 ≥60%，平均返工轮次降 ≥1 | v1.2 后 10 个项目 A/B：有/无 animatic 的「导出前修改次数」 | 修改次数降幅 <10% → 说明瓶颈不在节奏，转向 H3 |
| **H2** | 提示词带着资产清单和回填协议走，能把「拿到分镜 → 素材齐备」的时间压 ≥50% | v1.3：`shot.ready` 的中位耗时 | 压缩 <20% → 资产交接不是痛点，砍掉 manifest 的自动化，只留导出 |
| **H3** | 冲突能被自动检出，跨镜返工率降 ≥50% | v1.3：audit 命中数 vs 人工确认率 | 命中率 <50% 或误报 >40% → 退回「建议模式」，不做闸门 |

### 3.3 边界

**继续不做**（沿用 v1.0）：不生成图/视频；不做通用剪辑器；不做模型训练；不做多租户协作。

**新增不做**（本计划明确拒绝，写下来是为了防止中途被"顺手做了"）：

| 拒绝的事 | 理由 |
|---|---|
| 多智能体对话式创作 | 成本不可控、结果不可测；单人维护扛不住调试 |
| 引入 Remotion / React | 前端是 Vue，双栈意味着两套构建、两套心智 |
| 向量数据库（Chroma 等） | ≤24 镜，结构化账本 + 规则注入足够；省掉一个常驻服务 |
| 服务端 Chromium | 魔搭免费 CPU（2vCPU/8G）装不下，也不能保证冷启动 |
| 通用时间轴剪辑器 | 与剪映/达芬奇正面竞争，且不是本产品的价值所在 |

---

## 4. 路线图总览

### 4.1 版本表

| 版本 | 主题 | 周期 | 核心交付 | 闸门（Go/No-Go） |
|---|---|---|---|---|
| **v1.1** | 收口 | W1–W2 | 真链路验收、剪映结论、草稿兜底、`purpose` 留存、埋点、CI | 10 个真实梗概，8 个可直接导出 |
| **v1.2** | 开镜（animatic）★ | W3–W6 | Timeline IR、4 套风格、逐笔绘制、TTS 对齐、mp4/srt 导出、lint | 30 秒成片 ≤60 秒出片；单镜重渲 ≤5 秒；生图成本 = 0 |
| **v1.3** | 连续性 + 资产交接 | W7–W10 | Continuity Ledger、Asset Plan / Manifest、平台能力表、audit | 12 镜冲突检出 ≥90%；manifest 往返无损 |
| **v1.4** | Agent 原生 + 批量 | W11–W13 | `recut-mcp`、任务队列、版本历史与 diff | 外部 Agent 完成一次端到端；批量 5 项目无人工 |
| **v2.0** | 编排（探针制） | W14–W16 | 生成任务清单、结果回填、一致性评分（可选） | 有付费意愿证据，否则停在 v1.4 |

> **闸门规则**：任一版本未过闸门，不进入下一版本，先补课。宁可少一个版本，不要多一堆半成品。

### 4.2 甘特（按周）

```
        W1  W2  W3  W4  W5  W6  W7  W8  W9  W10 W11 W12 W13 W14 W15 W16
v1.1    ██  ██
v1.2            ██  ██  ██  ██
v1.3                            ██  ██  ██  ██
v1.4                                            ██  ▒▒  ██
v2.0                                                        ██  ██  ██
评审          ◆               ◆               ◆           ◆           ◆
```

`██` = 全速；`▒▒` = 春节（2027-02-06 前后）按 50% 产能计；`◆` = 闸门评审。

| 周 | 起止 |
|---|---|
| W1–W2 | 11/23–12/06 |
| W3–W6 | 12/07–01/03 |
| W7–W10 | 01/04–01/31 |
| W11–W13 | 02/01–02/21 |
| W14–W16 | 02/22–03/14 |

---

## 5. v1.1 收口（W1–W2）

### 5.1 目标与非目标

**目标**：把「能演示」变成「能交付」。不新增用户可见的大功能。
**非目标**：不做 animatic，不做连续性，不动数据模型。

### 5.2 Epic 与需求

| 编号 | 需求 | 优先级 | 验收标准 |
|---|---|---|---|
| FR-1.1.1 | 真实模型全链路验收：梗概 → 计划 → 逐镜展开 → 微调 → 导出 | P0 | 10 个真实梗概跑通，记录 P50/P95 耗时与失败原因 |
| FR-1.1.2 | 剪映草稿真实导入验证（Windows 剪映当前版本） | P0 | 给出明确结论：可用 / 需改字段 / 放弃。**不再以"未验证"状态进入 v1.2** |
| FR-1.1.3 | 导出降级策略：剪映不可用时，主推「素材包 + shots.md + srt」 | P0 | 一个 zip 内含首帧、分镜表、字幕，剪映/达芬奇都能手工接 |
| FR-1.1.4 | 本地草稿兜底（localStorage） | P1 | 崩溃/断网/误关页签后重进，提示"恢复未保存的改动"，且不覆盖服务端更新版本 |
| FR-1.1.5 | 计划里的 `purpose`（叙事功能）保留到卡片 | P1 | 展开后卡片显示"这一镜的功能"；重排/微调不丢 |
| FR-1.1.6 | 「跳过计划直接出卡」开关 | P2 | 复用 `/storyboard/generate`，默认关闭 |
| FR-1.1.7 | 事件埋点（本地 JSONL） | P0 | `logs/events.jsonl`：`{ts,user,event,props}`；覆盖 plan/expand/refine/export/error |
| FR-1.1.8 | 测试可在干净环境一条命令跑完 | P0 | `conftest` 支持 `RECUT_TEST_DIR`；CI 跑 pytest + `vue-tsc` |
| FR-1.1.9 | 前端 smoke（Playwright，3 条） | P1 | 登录 → 生成计划 → 展开一镜 → 导出，全部通过 |

### 5.3 验收

- 10 个真实梗概：≥8 个无需手工修数据即可导出
- 剪映结论落纸，写进 `docs/DEPLOY-modelscope.md` 或 `docs/EXPORT.md`
- CI 绿灯（pytest 80 项 + 3 条 smoke）
- 埋点能回答：一次完整创作花多久、哪一步最容易失败

---

## 6. v1.2 开镜：确定性预览（W3–W6）★

这是整个计划的重心。做完它，ReCut 才和"分镜表生成器"区分开。

### 6.1 为什么是 animatic

三个数字说明问题：

- 8 镜 × 4 秒 = 32 秒成片。用户要判断这 32 秒成不成立，目前唯一的办法是**花 32 秒的生成费**去试。
- 一镜改一次 = 一次生成调用。改 5 次 = 5 次调用。
- 而一条 animatic 的边际成本是 **0**（浏览器渲染 + 免费 TTS），重渲一镜 **≤5 秒**。

**把「验证节奏」的成本从「一次生成费」降到「5 秒」，这是本版本全部的价值。**

### 6.2 Timeline IR：新契约

Timeline 是 **shots 的投影**，不是替代品。shots 仍是唯一事实来源（用户编辑的对象），timeline 可随时重算。

```jsonc
{
  "schema": "recut.timeline/1",
  "aspect": "9:16",              // 9:16 | 16:9 | 1:1
  "fps": 30,
  "duration_ms": 31200,
  "style_pack": "storyboard",    // study | storyboard | chalk | tech
  "audio": { "backend": "edge", "voice": "zh-CN-YunxiNeural", "speed": 1.0 },
  "shots": [
    {
      "shot_id": 1,
      "start_ms": 0,
      "duration_ms": 4200,       // 计划 4000，TTS 后重定时
      "retimed": true,
      "caption": { "zh": "深夜，雨落在古戏班的灯笼上", "en": "..." },
      "layers": [
        { "kind": "bg",   "fill": "#1E1B4B" },
        { "kind": "draw", "ops": [ /* DrawOp[] */ ] },
        { "kind": "image","src": "upload:42", "kenburns": { "from": 1.0, "to": 1.08 } }
      ],
      "audio": { "src": "/api/v1/projects/12/animatic/tts/1.mp3", "dur_ms": 4200 }
    }
  ]
}
```

关键设计：

| 决定 | 理由 |
|---|---|
| `duration_ms` 用整数毫秒，不用 `"04s"` 字符串 | TTS 对齐会产生 4370ms 这种值；`Shot.duration` 继续作为"计划时长"不动，向后兼容 |
| `start_ms` 显式写死，不靠累加 | 单镜重渲时不必重算全片，也方便定位 |
| `retimed` 标记 | 时长被音频改动过就标出来，UI 提示"这一镜从 4.0s 拉到 4.4s" |
| `aspect` 进 timeline 而非全局配置 | 竖屏短剧和横屏预告片可能来自同一批镜头 |

**存储**：新表 `project_timelines`，不进 `projects.storyboard`（那个 512KB 上限不该被时间轴挤爆）。

### 6.3 DrawOp DSL：让模型画，但不让它乱画

模型不生成图片，生成**一段受控的绘图脚本**。这是 whiteboard「代码逐笔绘制」的移植，但砍到只剩 6 个操作。

```jsonc
{ "op": "stroke", "shape": "path", "points": [[0.2,0.6],[0.5,0.3],[0.8,0.7]],
  "width": 3, "t0": 0.0, "dur": 0.6, "ease": "outCubic" }
{ "op": "circle", "at": [0.5,0.5], "r": 0.12, "t0": 0.2, "dur": 0.4 }
{ "op": "arrow",  "from": [0.3,0.4], "to": [0.7,0.4], "t0": 0.5, "dur": 0.3 }
{ "op": "text",   "content": "天命人", "at": [0.5,0.75], "size": 56,
  "perChar": 0.04, "t0": 0.6 }
{ "op": "highlight", "rect": [0.2,0.7,0.6,0.1], "t0": 1.2, "dur": 0.4 }
{ "op": "wipe", "dir": "left", "t0": 0.0, "dur": 0.25 }
```

**安全与确定性约束**（写进校验器，不靠提示词）：

- 坐标全部归一化到 `0..1`，与分辨率解耦
- `t0` / `dur` 单位为秒，相对本镜起点
- 禁止随机、禁止网络、禁止 `eval`、禁止任意 JS
- 每镜 op ≤ 24，全片 op ≤ 160
- `t0 + dur` 必须落在本镜时长内
- 校验失败 → **回退到模板**：按 `scene`（lantern/curtain/sparks）+ `palette` + 标题，套一个参数化模板，保证"永远有画面"

**为什么不用 LLM 直接生成 SVG 字符串**：字符串不可校验、不可局部重绘、容易被注入奇怪内容。结构化 op 可以逐条校验、逐条重试、逐条动画。

### 6.4 渲染与导出路径

```
[编辑]  shots (源)  ──derive──▶  timeline (投影)
                                      │
[预览]  AnimaticPlayer.vue  ── canvas 2D ── renderAt(t) 纯函数
                                      │
[导出]  canvas.captureStream(30) + AudioContext
              │
              ├─ MediaRecorder(webm/vp9) ──POST──▶ 后端 ffmpeg ──▶ mp4(H.264) + srt
              │
              └─（降级）10fps 抓帧 ──zip──▶ 后端 ffmpeg 合成
```

| 决策 | 说明 |
|---|---|
| 渲染在浏览器 | 服务端不装 Chromium；用户机器就是渲染农场；单镜重渲天然只影响一镜 |
| 编解码交给 ffmpeg | `media.py` 已在探测 `ffmpeg`，复用，不引新依赖 |
| 降级路径必须有 | 老浏览器或 Safari 对 MediaRecorder 支持不一；抓帧方案慢但一定能出片 |
| `renderAt(t)` 是纯函数 | 可直接用 vitest 做帧快照测试，不需要浏览器——这解决前端"无自动化测试"的老问题 |

**性能预算**：30 秒 @30fps = 900 帧；每帧 op ≤160；单帧渲染 ≤16ms（中端笔记本）。移动端自动降为 24fps / 720p。

### 6.5 四套风格 Pack

风格不是皮肤，是**视觉语法**：线宽、留白、字体、转场、是否逐笔。

| Pack | 观感 | 适合 | 关键参数 |
|---|---|---|---|
| `study` | 白板马克笔、暖白底 | 讲解、知识、口播 | 线宽 3–5、圆头、慢速书写 |
| `storyboard` | 分镜板、灰底速写 | 短剧、二创、提案 | 线宽 2、硬边、快切 |
| `chalk` | 黑板粉笔、颗粒 | 悬疑、解说、复古 | 线宽 2、噪点纹理、低饱和 |
| `tech` | 暗色线稿、网格底 | 科幻、产品、赛博 | 线宽 1、青绿高亮、扫描线 |

与现有 8 套 palette 的关系：palette 决定底色，pack 决定线条与节奏。两者正交，可组合。

### 6.6 音画对齐（TTS）

三种后端，按可用性降级：

| 后端 | 成本 | 依赖 | 说明 |
|---|---|---|---|
| `edge` | 0 | 外网（微软 TTS） | 默认；中文音色可选；**失败要能静默降级** |
| `user` | 0 | 用户上传 mp3/wav | 自己配音的用户 |
| `none` | 0 | 无 | 只出画面 + 字幕，静音 animatic |

**重定时规则**（penshot 的时长适配 + whiteboard 的音画对齐）：

```
tts_ms = 音频真实时长
planned_ms = int(shot.duration[:-1]) * 1000
if abs(tts_ms - planned_ms) / planned_ms > 0.25:
    duration_ms = tts_ms + 200      # 留 200ms 呼吸
    retimed = true
```

UI 上给一个「把重定时结果写回计划」的显式按钮——**不自动改用户的计划时长**，这与现有"锚点只提示不自动改写"的约定一致。

### 6.7 质检：lint + 三帧人眼

lint 只查机器能判的硬错误：

| 规则 | 判定 |
|---|---|
| L1 时长一致性 | `Σ duration_ms` 与 shots 计划偏差 > 400ms |
| L2 阅读速度 | 字幕字数 / 时长 > 9 字/秒（中文） |
| L3 景别单调 | 连续 3 镜同景别 |
| L4 文字溢出 | 按字号估算宽度超出安全区 |
| L5 空画面 | 某镜 ops 为空且无 image 层 |
| L6 无音轨 | 全片无 audio（允许，但提示） |
| L7 转场缺失 | 相邻镜头 palette 跳变且无 `wipe`/`fade` |

**三帧校验面板**：自动抽首/中/尾三帧，铺在时间轴下方。用户扫一眼就知道"这镜是不是空的"。可选调用 `vision.py` 给三条意见，但不做自动评分——**lint 全绿 ≠ 画面对**，这句要写进 UI 文案。

### 6.8 需求清单

| 编号 | 需求 | 优先级 | 验收标准 |
|---|---|---|---|
| FR-1.2.1 | Timeline 派生接口与存储 | P0 | `POST /timeline` 幂等；同输入同输出（sha256 可比） |
| FR-1.2.2 | `AnimaticPlayer`（canvas，`renderAt(t)`） | P0 | 30 秒 900 帧播放不掉帧（≥28fps） |
| FR-1.2.3 | DrawOp 校验器 + 模板回退 | P0 | 非法 op 100% 拦截；回退后必有画面 |
| FR-1.2.4 | 四套风格 Pack | P1 | 同一分镜切换 pack，视觉差异肉眼可辨 |
| FR-1.2.5 | TTS 三后端 + 重定时 | P0 | edge 不可用时自动降级，不阻断导出 |
| FR-1.2.6 | 导出 mp4 + srt | P0 | 30 秒片 ≤60 秒出片（含转码） |
| FR-1.2.7 | 降级导出（抓帧 zip） | P1 | 老浏览器也能出片 |
| FR-1.2.8 | animatic lint（L1–L7） | P1 | 7 条规则各有单测 |
| FR-1.2.9 | 三帧校验面板 | P1 | 抽帧 ≤2 秒，点击可定位到对应镜头 |
| FR-1.2.10 | 竖屏 / 横屏 / 方形 | P0 | 9:16、16:9、1:1 均可导出，剪映草稿 canvas 同步 |
| FR-1.2.11 | `renderAt` 帧快照测试（vitest） | P1 | 关键帧 3 张快照，回归即红 |

### 6.9 验收

- 一段 8 镜 30 秒的分镜，从点「开镜」到拿到 mp4 ≤ 60 秒
- 改一镜 → 重渲 ≤ 5 秒（只重算该镜）
- 全流程生图 API 调用次数 = 0
- 三个浏览器（Chrome / Edge / Safari）至少两个能导出
- lint 误报率 < 20%（人工抽检 20 条）

### 6.10 v1.2 明确不做

- 不做配音的情感/角色区分（一个项目一个音色）
- 不做背景音乐（版权与时长对齐都复杂）
- 不做转场特效库（只有 cut / wipe / fade）
- 不做 3D、不做粒子、不做真实照片合成（那是生成模型的事）

---

## 7. v1.3 连续性账本与资产交接（W7–W10）

### 7.1 Continuity Ledger

替代 penshot 的「三级记忆 + 向量检索」，用**结构化账本 + 规则注入**。规模 ≤24 镜，不需要相似度检索。

```jsonc
{
  "schema": "recut.continuity/1",
  "characters": [{
    "id": "char_1", "name": "天命人",
    "immutable": ["golden circlet", "brown fur", "monkey warrior"],
    "mutable": { "costume": "玄铁甲胄", "wound": "左肩", "mood": "暴怒" }
  }],
  "scenes": [{ "id": "scene_1", "name": "古戏班", "facts": ["夜", "雨", "灯笼"], "locked": true }],
  "props": [{ "id": "prop_1", "name": "残卷", "state": "燃", "holder": "char_1" }],
  "beats": [{ "shot": 1, "story_time": "子时", "location": "scene_1" }],
  "constraints": ["不出现现代物品", "不出现第二个人类角色"]
}
```

### 7.2 注入与回写

**注入**（每镜展开时）：

1. `immutable` + `constraints` —— **每次全量注入**（最容易忘、最致命）
2. 相关 `mutable` —— 按该镜绑定的 `character_ids` / `scene_id` 取
3. 上下文 —— 前一镜的 `mutable` 快照（"上一镜他左肩在流血"）
4. 本镜 `story_time` 与 `location`

**回写**（展开后）：模型额外输出 `state_delta`，schema 校验后并入账本；冲突不覆盖，生成 issue 交给人。

> 只信任前端的原则不变：模型返回的 `character_ids` 依旧被丢弃，绑定关系只由用户产生。

**已落地（G1 人物锚点，v1.1）**：上述注入点①②已经实现，作为 Continuity Ledger 的前置能力。

- 数据层：`tags` 增加 `prompt_token`（英文，给模型）/ `lock_level`（immutable·identity·mutable·style）/ `anchor_enabled`；中文 `name` 仅用于界面，避免中文词污染 `runwayPrompt`。
- 编译层：`backend/anchor_kit.py` 是唯一锚点编译入口，把「角色 + 标签 + `prompt_anchor`」编译成 `CharacterAnchor{immutable, identity, mutable, sources}`，并按 immutable > identity > mutable 裁剪。`style` 级标签不进人物锚点，避免每镜光影被锁死。
- 注入层：生成 / 计划 / 展开 / 微调 / 反向五条链路统一渲染「【人物锚点 · 不得改写】」独立块 + Not-Do 清单（不再用「prompt 必须以锚点开头」的硬前缀）；展开与微调按该镜 `character_ids` 做**镜头级过滤**，只注入本镜出场角色。
- 审计层：前端 `consistency.ts` 实现 R7（角色缺席）与 R1 的轻量版（相邻出场镜之间丢失固定外观 token → 判定为人物突变），只提示不改写。
- 兼容：只有扁平 `anchors` 的老项目合成一个匿名角色走同一套锚点块；`character_ids` 为空时退回项目级全量注入。

尚未落地的部分：`mutable` 状态的 `state_delta` 回写、场景 / 道具 / beats 账本、R2–R6 审计规则。

### 7.3 审计规则

| 规则 | 严重度 | 说明 |
|---|---|---|
| R1 外观冲突 | high | 提示词与 `immutable` 矛盾（如"没有头箍"） |
| R2 道具状态矛盾 | high | 同一镜内"残卷已烧"与"残卷完好"并存 |
| R3 时间倒流 | medium | `story_time` 非单调（回忆/闪回需显式标注） |
| R4 突变无转场 | medium | 服装/伤痕跨镜突变且无说明 |
| R5 平台超限 | high | 时长/比例/首尾帧超出目标平台能力 |
| R6 禁用物 | high | 命中 `constraints` 关键词 |
| R7 角色缺席 | low | 绑定了角色但提示词未出现其锚点（已有能力的收编） |

输出：`{rule, severity, shots[], message, fix_hint}`，可一键"应用到这一镜"（仍需用户确认）。

### 7.4 Asset Plan 与 Manifest

**Asset Plan**（ReCut 产出，用户拿去生图）：

```jsonc
{ "schema": "recut.asset-plan/1",
  "assets": [
    { "asset_id": "char_1_front", "kind": "character_sheet", "owner": "char_1",
      "view": "front", "prompt": "…", "negative": "…", "size": "1024x1024",
      "status": "pending" },
    { "asset_id": "scene_1_wide", "kind": "scene_plate", "owner": "scene_1",
      "prompt": "…", "size": "1920x1080", "status": "pending" }
  ] }
```

**Manifest**（用户回填，ReCut 校验）：

```jsonc
{ "schema": "recut.manifest/1", "project_id": 12,
  "assets": [
    { "asset_id": "char_1_front", "path": "assets/char_1_front.png", "sha256": "…" }
  ],
  "shots": [
    { "shot": 1, "first_frame": "asset://char_1_front", "clip": "clips/1.mp4" }
  ] }
```

导入流程：校验 `asset_id` 存在 → 校验 sha256 → 落 `uploads`（已有按 sha256 去重）→ 写 `shot.reference_image_id` → 镜头状态 `draft → ready`。

**为什么用文件协议而不是 API 直连**：ReCut 不承接生成成本，也不替用户保管密钥；文件是最低耦合的交接方式，且天然可离线、可审计。

### 7.5 平台能力表（配置化）

代码里**不硬编码**任何平台的时长/比例限制——它们变得比代码快。改为 `backend/platform_caps.json`（可热改），并在 `/api/v1/platforms` 暴露：

```jsonc
{ "kling":  { "durations": [5, 10], "aspects": ["16:9","9:16","1:1"],
              "first_frame": true, "last_frame": true, "lang": ["zh","en"] },
  "jimeng": { "durations": [5, 10], "aspects": ["16:9","9:16"],
              "first_frame": true, "last_frame": false, "lang": ["zh"] } }
```

> 表中数值为 2026-11 的公开信息，**需在使用前核实**；文件里每项带 `verified_at` 字段，过期则 UI 提示"能力表可能过时"。

### 7.6 需求与验收

| 编号 | 需求 | 优先级 | 验收 |
|---|---|---|---|
| FR-1.3.1 | Ledger CRUD + 注入 + 回写 | P0 | 展开时注入字段可审计（日志可见） |
| FR-1.3.2 | 审计 R1–R7 | P0 | 每条规则有正/负样本测试 |
| FR-1.3.3 | Asset Plan 生成与导出 | P0 | 3 角色 + 2 场景，清单可直接投喂即梦 |
| FR-1.3.4 | Manifest 导入与校验 | P0 | 往返无损；错误 asset_id 明确报错 |
| FR-1.3.5 | 平台能力表 + 超限拦截 | P1 | 超限 100% 拦截并给拆镜建议 |
| FR-1.3.6 | 分幕（acts）支持，单幕 ≤8 镜、总 ≤24 镜 | P1 | 24 镜项目可正常生成与导出 |
| FR-1.3.7 | 镜头状态机 draft/ready/generated/approved | P1 | 状态在故事板与导出中可见 |

**验收**：12 镜、3 角色的项目，人工植入 5 处冲突，audit 检出 ≥90%；manifest 导入导出 3 轮后数据一致。

---

## 8. v1.4 Agent 原生与批量（W11–W13）

### 8.1 `recut-mcp`

把已有能力暴露成 MCP 工具，让 Claude / DSH / Cursor 直接调用。分发杠杆远大于再做一个页面。

| 工具 | 入参 | 出参 |
|---|---|---|
| `recut.plan` | idea, style, platform, duration | plan（含每镜简报） |
| `recut.expand` | project_id, plan, index | shot |
| `recut.refine` | shot, instruction | shot（候选，不落库） |
| `recut.audit` | project_id | issues[] |
| `recut.animatic` | project_id, style_pack | job_id → mp4 |
| `recut.export` | project_id, format | 文件路径 |

资源：`recut://projects/{id}/storyboard`（只读 JSON）。
鉴权：个人访问令牌（PAT），不与浏览器会话混用。

### 8.2 任务队列与预算

新表 `jobs`，单机串行 + 并发 2，用于：批量开镜、批量审计、mp4 转码。

- 每个任务带 `budget_tokens`，超预算即中止（防止死循环烧钱）
- 失败重试 2 次，指数退避
- 同一项目同时只允许 1 个渲染任务（避免 ffmpeg 抢占 CPU）

### 8.3 版本历史与 diff

`project_versions` 表：每次手动保存或闸门操作留快照（不存每一步编辑，避免膨胀）。

- 列表视图：时间、标签、镜头数、变更摘要
- diff：字段级（哪个镜头的哪个字段变了），支持"恢复到这一版"
- 与现有撤销栈的关系：撤销管"这一次会话"，版本管"跨天"

### 8.4 需求与验收

| 编号 | 需求 | 优先级 | 验收 |
|---|---|---|---|
| FR-1.4.1 | `recut-mcp` 六个工具 | P0 | 用外部 Agent 跑通一次"创意 → mp4" |
| FR-1.4.2 | jobs 表 + 预算 + 重试 | P0 | 故意超预算的任务被中止且状态可查 |
| FR-1.4.3 | 版本历史 + diff + 回滚 | P1 | 回滚后 storyboard 与快照 sha256 一致 |
| FR-1.4.4 | 批量开镜（多项目） | P2 | 5 个项目排队，无需人工干预 |

**验收**：在 DSH 里用自然语言完成一次端到端；批量 5 个项目全部产出 mp4。

---

## 9. v2.0 编排（W14–W16，探针制）

**触发条件（三者满足其二才启动）**：

1. v1.2 闸门通过，且 H1 成立（返工轮次确实下降）
2. 有 ≥3 个真实用户每周重复使用
3. 有明确的付费意愿信号（愿意为"少生成几次"付钱）

**三个探针**（每个 ≤1 周，失败即停）：

| 探针 | 做什么 | 成功标准 |
|---|---|---|
| P1 生成任务清单 | 导出"可直接投喂即梦/可灵批处理的任务包"（含首帧、提示词、时长） | 用户拿它跑完一次全片生成 |
| P2 结果回填与挑选 | 同一镜多版本结果回填，按首帧一致性排序 | 用户采纳系统排序的前 2 个 |
| P3 一致性评分 | SFace（Apache-2.0）ONNX，比对首帧与角色参考图 | 与人工判断一致率 ≥75% |

**明确不做**：不自己调生成 API、不做时间轴剪辑、不做素材市场。

---

## 10. 数据模型与迁移

### 10.1 新增表

| 表 | 关键字段 | 说明 |
|---|---|---|
| `project_timelines` | project_id, schema, payload, sha256, created_at | 每项目保留最近 5 版 |
| `continuity` | project_id, payload, version, updated_at | 单行，乐观锁 |
| `assets` | project_id, asset_id, kind, owner, prompt, negative, status, upload_id | 与 `uploads` 区分：这是"计划中的资产" |
| `manifests` | project_id, payload, applied_at | 导入记录，便于回溯 |
| `jobs` | user_id, project_id, kind, payload, status, attempts, budget_tokens, error | 队列 |
| `project_versions` | project_id, version, storyboard, label, created_at | 快照 |

### 10.2 `projects.storyboard` 扩展（向后兼容）

```jsonc
{
  "schema": "recut.storyboard/2",
  "idea": "…", "style": "…", "model": "…",
  "character_ids": [1, 2],
  "extras": ["…"],
  "aspect": "9:16",
  "style_pack": "storyboard",
  "acts": [{ "name": "第一幕", "shot_ids": [1, 2, 3] }],
  "shots": [ /* 每镜新增可选：story_time, scene_id, state_delta, status */ ],
  "plan": { }
}
```

### 10.3 迁移与兼容

| 项 | 处理 |
|---|---|
| 旧项目无 `schema` | 读取时按 v1 处理，写回时补 `recut.storyboard/2` |
| 无 `aspect` | 默认 `16:9`（与现有剪映草稿一致） |
| 无 `acts` | 视为单幕，`shot_ids` = 全部镜头 |
| 无 `status` | 默认 `draft` |
| storyboard 上限 | 512KB → 768KB（timeline 独立存表，不占额度） |
| 前端 `lib/types.ts` | 与 `schemas.py` 同步更新（已有约定：字段逐一对应） |

---

## 11. API 变更

### 新增

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/v1/projects/{id}/timeline` | 派生/重算时间轴（幂等） |
| GET | `/api/v1/projects/{id}/timeline` | 读取最近一版 |
| POST | `/api/v1/projects/{id}/animatic/render` | 上传 webm/帧包 → mp4 + srt |
| POST | `/api/v1/projects/{id}/tts` | 文本 → mp3（按 sha256 缓存） |
| GET/PUT | `/api/v1/projects/{id}/continuity` | 连续性账本 |
| POST | `/api/v1/projects/{id}/audit` | 返回 issues[] |
| GET | `/api/v1/projects/{id}/asset-plan` | 资产清单 |
| POST | `/api/v1/projects/{id}/manifest` | 回填并校验 |
| GET | `/api/v1/platforms` | 平台能力表 |
| GET | `/api/v1/jobs/{id}` | 任务状态 |

### 变更

| 接口 | 变更 | 兼容性 |
|---|---|---|
| `POST /storyboard/plan` | 增加 `aspect`、`target_duration`、`platform` | 新增可选字段，向后兼容 |
| `Shot` | 增加 `story_time`、`scene_id`、`status` 可选字段 | 旧数据可读 |
| `GET /projects/{id}/export/jianying` | 按 `aspect` 设置 `canvas_config` | 行为增强 |

---

## 12. 指标与埋点

### 北极星

> **每周「完成导出」的项目数**（mp4 或 manifest 交付）。
> 不是生成次数——我们不为生成付费，只为"决定的完成"计分。

### 指标表

| 维度 | 指标 | 现状 | v1.2 目标 | v1.4 目标 |
|---|---|---|---|---|
| 效率 | 梗概 → 首版 animatic（P50） | — | ≤3 分钟 | ≤2 分钟 |
| 效率 | 单镜重渲耗时（P95） | — | ≤5 秒 | ≤3 秒 |
| 质量 | 首版无 audit issue 比例 | — | — | ≥60% |
| 质量 | 需人工微调的镜头占比 | 未测 | ≤30% | ≤20% |
| 成本 | 单条 animatic 生图成本 | — | **0** | **0** |
| 成本 | 单项目 LLM token | 未测 | ≤40k | ≤30k |
| 稳定 | 生成接口成功率（不含上游 5xx） | 未测 | ≥98% | ≥99% |
| 采纳 | 7 日内二次使用率 | 未测 | ≥30% | ≥40% |

### 埋点

本地 `logs/events.jsonl`，一行一事件，无第三方 SDK：

```
{ts, user_id, event, props}
```

事件：`plan.start` / `plan.ok` / `plan.fail`、`expand.shot`、`refine.apply`、`timeline.derive`、`animatic.render.ok` / `animatic.render.fail`、`audit.issue`、`export.ok`、`tts.fallback`。

敏感字段（提示词全文、邮箱）不入埋点，只记长度与哈希。

---

## 13. 风险登记册

| 风险 | 概率 | 影响 | 触发信号 | 应对 |
|---|---|---|---|---|
| 模型生成的 DrawOp 不稳定 | 高 | 画面空白/错位 | 校验失败率 >15% | 白名单 + 模板回退 + 单镜重试；宁可"丑但对" |
| 浏览器录制兼容/性能 | 中 | 导出失败 | 导出失败率 >5% | 抓帧降级；UI 提示用 Chrome |
| TTS 外网不可用 | 中 | 无配音 | edge 接口 403/超时 | 三后端降级；静音也算成片 |
| 范围膨胀 | 高 | 延期 | 单版 Epic >3 | 闸门制；超范围一律进下一版 |
| 剪映格式漂移 | 高 | 导出不可用 | 真实导入失败 | 不再作为主交付；主推 manifest + srt + mp4 |
| 单人维护 + 无 CI | 高 | 静默回归 | 测试跑不过 | v1.1 建 CI；每版先补测试再写功能 |
| 春节产能下降 | 确定 | 顺延 1 周 | — | W11–W12 按 50% 计，已排进甘特 |
| 字体/引擎许可 | 低 | 商用受限 | — | 只用系统字体与自研 op；不引入 AGPL 引擎 |
| 中文手写字体体积 | 中 | 首屏变慢 | 字体包 >8MB | 系统字体优先；可选子集化字体按需加载 |

---

## 14. 决策记录（ADR）

**ADR-1：animatic 渲染放在前端。**
代价是依赖浏览器能力、移动端受限；收益是服务端零渲染成本（魔搭免费 CPU 可跑）、单镜重渲天然增量、不需要维护 Chromium 镜像。

**ADR-2：timeline 是派生数据，不替代 shots。**
shots 是用户编辑的唯一对象。timeline 可随时重算，因此可以放心改渲染逻辑而不担心丢数据。

**ADR-3：不引入向量数据库。**
≤24 镜的规模下，结构化账本 + 规则注入的召回率足够；引入 Chroma/Redis 会增加一个常驻服务、一套备份策略和一类故障。

**ADR-4：资产交接用文件协议，不做 API 直连。**
ReCut 不承接生成成本、不保管用户密钥；文件和 sha256 是最低耦合、可离线、可审计的交接方式。

**ADR-5：MCP 先于多人协作。**
单人团队的分发杠杆在"能被别的 Agent 调用"，不在"多人同时编辑"。协作放 v2.0 之后。

**ADR-6：不自研通用动画引擎。**
只实现 op 解释器（约 300 行 canvas 代码），不引入 Remotion/React，避免双栈与构建复杂度。

---

## 15. 附录

### 15.1 术语

| 术语 | 含义 |
|---|---|
| animatic / 开镜 | 用低成本动态预览验证分镜节奏的片子 |
| Timeline IR | 时间轴的中间表示，`renderAt(t)` 的输入 |
| DrawOp | 受控绘图指令（stroke/circle/arrow/text/highlight/wipe） |
| Continuity Ledger | 角色/场景/道具/时间线的结构化账本 |
| Asset Plan | ReCut 产出的资产清单（提示词 + 规格 + 状态） |
| Manifest | 用户回填的资产与片段映射，按 asset_id 解析 |
| 闸门 | 版本结束时的 Go/No-Go 判定 |

### 15.2 参考资料

- [whiteboard-teacher-video](https://github.com/liangdabiao/whiteboard-teacher-video)：确定性时间轴、代码逐笔绘制、音画对齐、质检闭环
- [penshot 0.4.8](https://pypi.org/project/penshot/)：声明式指令、资产交接、连续性守护、时长适配
- [知乎长文](https://zhuanlan.zhihu.com/p/2083941467861542148)：**未能获取（403）**，未纳入
- 项目内：[PRD v1.0](PRD.md)、[部署手册](DEPLOY-modelscope.md)、[环境变量](env-modelscope.md)

### 15.3 本计划未覆盖的问题

- 定价与商业化（免费额度、按项目计费、API 计费）
- 版权与合规（生成内容归属、字体/音色授权、平台条款）
- 团队协作与权限（v2.0 之后）
- 多语言（当前只优化中文）
- 移动端（animatic 在手机上的性能与交互）

---

## 16. 本周就能做的三件事

1. **定 v1.1 验收清单**，跑 10 个真实梗概，把失败原因归类（本次/上游/数据）。
2. **剪映验证一次**，不论成败都写下结论——这个悬了三周的"未验证"必须关掉。
3. **写 Timeline IR 的 TS 类型 + 一个 10 秒双镜 demo**，只验证一件事：`renderAt(t)` 在 canvas 上能不能做到确定性重放。这一步花一天，能提前两周发现渲染路径是否成立。
