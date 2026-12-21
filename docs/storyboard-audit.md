# 分镜体检：规则审计、负向提示词与连续性账本

生成分镜只是前半程，真正费时间的是**验收**：哪一镜缺人设锚点、哪一镜运镜没写进提示词、相邻两镜景别重复、换个场景却没交代转场……这些都能用确定性规则在毫秒内查出来，不必再花一次模型调用。

本模块参考了开源项目 [neopen/story-shot-agent（PenShot）](https://github.com/neopen/story-shot-agent/tree/main) 的思路，只取它"**把分镜当成受约束的工程产物**"这一层，不引入它的目录结构与 agent 框架。

## 一、从 PenShot 借鉴了什么

| PenShot 的做法 | 本项目的落地 | 为什么这样改 |
|---|---|---|
| `shot_spec`：镜号、时长、景别、运镜、音效的结构化清单 | 复用已有 `Shot` 字段，只新增 `negativePrompt` | 现有字段基本够用，缺的只有"不要出现什么" |
| 分镜产出附带可校验的规格 | `backend/audit.py`：17 条规则 + 0–100 分 | 规则要能定位到"哪一镜、哪个字段"，而不是只给一句评语 |
| 负向约束 | `backend/negative_prompt.py`：确定性拼装中英负向词 | 不让模型自由发挥，否则每镜负向词互不一致 |
| Character Bible：角色外观书 | 复用现有角色锚点体系，新增"缺锚点"规则 | 已有角色资产库比再建一套更容易维持一致 |
| 跨镜一致性 | `backend/continuity.py`：派生账本 + 冲突检测 + Markdown 表 | 账本从故事板派生、不落库，所以不需要迁移，也不会失效 |
| 三幕结构 / 节拍点 | 不引入 | 短视频的反转节拍由创作者控制，硬编码会误报 |

设计上刻意**不学**的一点：PenShot 把"生成"和"校验"放在同一个 agent 循环里。本项目把校验做成独立的纯函数接口，所以即便模型不可用，体检、账本、规则修复也都能跑。

## 二、新增数据字段

`Shot`（`backend/schemas.py`）只新增一个可选字段，旧数据无需迁移：

```jsonc
{
  "negativePrompt": "改变人物固定外观，画面畸变……"
}
```

- 不填也能用：生成、单镜展开、自动修复时由后端按镜头条件补齐。
- 单字段存一种语言：中文平台存中文，英文平台存英文，避免把中文负向词贴进 Runway 的框里。

## 三、四个接口

| 方法 | 路径 | 作用 |
|---|---|---|
| `GET` | `/api/v1/storyboard/rules` | 列出全部规则（代码、标题、严重度标签、可修复方式、一句话说明），供前端渲染图例 |
| `POST` | `/api/v1/storyboard/audit` | 体检：分数、错误/警告/建议条数、逐条问题（含镜号与字段） |
| `POST` | `/api/v1/storyboard/continuity` | 连续性账本：逐镜条目、场景/调色/角色轨、冲突列表、Markdown 导出 |
| `POST` | `/api/v1/storyboard/repair` | 一键修复：确定性修复 + 可选模型定向修复，返回 `before/after` 两份体检结果 |

请求体统一是 `shots + anchors + character_anchors`（`audit` 另带 `platform`，`repair` 另带 `model`、`strategy`、`rounds`），复用现有鉴权与 `MAX_SHOTS` 上限，不新增存储。

## 四、规则（17 条）与评分

严重度：

- `error`：镜头基本报废（空提示词、越界时长、缺人设锚点、超平台字数）
- `warning`：明显影响观感（景别/运镜连续重复、提示词重复、正文太薄、全片时长跑偏……）
- `info`：建议项（缺画质词、缺负向词、缺首帧参考）

修复方式：`auto`（确定性可修）、`llm`（需要模型改写）、`none`（需人工判断，例如"镜头太少"）。

分数 = `100 − 15×error − 5×warning − 1×info`，封底 0。错误扣分远重于建议项是有意的：缺锚点会让角色前后换脸，比少一个画质词严重得多。

| 代码 | 严重度 | 修复 |
|---|---|---|
| `SHOT_COUNT_LOW` | warning | none |
| `DURATION_RANGE` | error | auto |
| `TOTAL_DURATION` | warning | none |
| `ESTABLISHING_MISSING` | warning | llm |
| `SCALE_MONOTONY` | warning | llm |
| `MOVE_MONOTONY` | warning | llm |
| `DUPLICATE_PROMPT` | warning | llm |
| `PROMPT_EMPTY` | error | llm |
| `SEGMENT_SHOT` | warning | auto |
| `SEGMENT_ANCHORS` | error | auto |
| `SEGMENT_CONTENT` | warning | llm |
| `SEGMENT_MOVE` | warning | auto |
| `SEGMENT_GRADE` | info | auto |
| `SEGMENT_LENGTH` | error | auto |
| `CHARACTER_OVERLOAD` | warning | none |
| `NEGATIVE_MISSING` | info | auto |
| `REFERENCE_MISSING` | info | none |

规则清单同时通过 `/rules` 暴露给前端，避免"后端加规则、前端文案忘了改"。

## 五、负向提示词怎么拼

`backend/negative_prompt.py` 是中英两套固定词块，按优先级拼接，超长从尾部裁掉：

1. **人设稳定**（有角色锚点才加）：别改固定外观、别在镜与镜之间重设角色
2. **参考一致**（有首帧参考才加）：别偏离首帧构图与服装
3. **解剖**（所有镜头）：多余手指、断肢、畸形脸
4. **杂物**（所有镜头）：字幕、水印、logo、边框、拼贴分屏
5. **构图**（有运镜才加）：主体不清、轴线跳跃
6. **同框**（≥2 个角色才加）：站位重叠、互相穿模
7. **画风底线**（所有镜头）：卡通、插画、3D 渲染、塑料感皮肤

几条刻意的约束：

- **不复述正向词**。负向词只写"要避免的失败模式"，重复正向词是最常见的负向词错误——它把该保留的东西也一起压掉了。
- **有依据才加**。没有人设锚点就不写"保持人设"，没有首帧就不写"不改构图"。
- **长度上限远小于正向词**（中文 170 / 英文 240 字符）。负向段越长越容易误伤，所以宁可少写几条，也不堆词。
- 平台不支持独立负向段时，`append_to` 会把它接成"不要出现：……"的兜底形态。

## 六、连续性账本

账本是**派生**的，不进数据库，所以不需要迁移，也不会和故事板正文脱节。字段：

- `entries`：逐镜事实快照（镜号、场景、景别、运镜、时长、剪辑说明、是否绑首帧、出场角色）
- `tracks`：按维度归并的出场轨（场景段、调色段、角色出场镜号），前端可据此画时间线
- `conflicts`：规则查出的冲突，`severity` 与 audit 共用同一套词汇
- `markdown`：可直接贴进 Notion / 飞书的镜头表（附冲突清单）

冲突检测覆盖五类，都是"人一眼能确认"的低风险规则：

| 代码 | 严重度 | 含义 |
|---|---|---|
| `SCENE_SWITCH_WITHOUT_TRANSITION` | warning | 相邻两镜换了场景，但前一镜没写转场（最多报 4 条，避免长片刷屏） |
| `SCENE_THRASH` | warning | A→B→A 来回横跳，且中间那镜没有交代（只报第一处） |
| `PALETTE_FLAT` | warning | 4 镜以上全片同一套调色，段落变化读不出来 |
| `CAST_HANDOFF` | info | 相邻两镜没有任何共同角色，镜头之间没有交接点（只报第一处） |
| `CHARACTER_ONE_OFF` | info | 4 镜以上的片子里，某个角色只出现一镜 |

## 七、一键修复

`POST /api/v1/storyboard/repair`，`strategy` 三档：

- `auto`：只做确定性修复（夹紧时长、补人设锚点、把运镜写进提示词、补画质词、补负向词、裁超长提示词）。**不调模型**，秒回，可离线。
- `llm`：跳过规则，直接让模型按体检结论定向重写问题镜。
- `both`：先跑规则，再把"规则修不了"的问题按镜号分组交给模型；模型不可用或返回不合格时**保留规则结果**，不会把片子改坏。

返回值：`shots`（修好的镜头）、`before` / `after`（两份体检结果）、`mode`（`auto_only` / `llm` / `mixed`）、`applied`（每镜改了哪些动作）、`rounds`、`llm_calls`、`note`。

三条硬约束，避免修复循环变成吞钱黑洞：

- 修复只动提示词、负向词、时长，**不增删镜头、不改镜号**——重排是创作者的决定；
- 每轮最多让模型重写 4 镜，且每镜每轮最多改一次；
- 每轮结束重新体检，问题数没下降就立刻停，不做无意义重试。

## 八、前端入口

- 分镜工作台有镜头时，故事板顶部常驻 `AuditPanel`：左侧是分数环与"自动修复 / 模型修复"两个按钮，下面分"体检"和"连续性"两个标签页。
- 体检页把问题按镜号分组，点一条就能跳到对应镜头；每条都带规则说明，不需要回文档查。
- 连续性页显示场景/调色段与角色出场轨，冲突单独列出，底部可一键复制 Markdown 表。
- `ShotCard` 在提示词下方显示 `NEGATIVE · 负向提示词` 区块（可一键复制）；没有负向词时不占位。

## 九、测试与本地运行

```powershell
python -m pytest backend/tests -q --no-header
```

> 后端代码用了 `str | None` 这类注解，Python 3.10+ 直接可跑；本机用的是 Python 3.9，需要 `eval_type_backport`，或临时指一个注入 shim 的 `PYTHONPATH`（本地临时方案，未入库）。

新增测试：`backend/tests/test_audit.py`、`test_continuity.py`、`test_repair.py`、`test_negative_prompt.py`，覆盖空分镜、越界时长、缺锚点、景别/运镜重复、负向词按条件出现与截断、账本冲突检出、自动修复后分数提升，以及"修复不改变镜数与镜号"。

## 十、边界

- 体检是**规则**，不判断"这个镜头好不好看"，只保证格式与一致性底线。
- `llm` / `both` 依赖已配置的模型；没有 key 时会退回确定性结果并在 `note` 里说明，不报错。
- 前端改动需要在**本机执行 `npm run build`** 才会更新 `frontend/dist`；沙箱里 esbuild 无法拉起子进程，所以本环境只做了类型检查与 SFC 编译校验。
