# ReCut Agent 数据层演进计划（角色锚点 · 素材资产库 · 数据库）

> **TL;DR**：数据库早已存在（SQLite + WAL，8 张表），真正缺的是**人物图像资产层**与**锚点版本留痕**。
> 结论：不迁移数据库，先按 blob / asset / link 三层补资产模型，锚点升级为不可变快照。
> PostgreSQL 与向量库均不进本期，改为触发条件制。详见 §0 与 §6。

| 项 | 值 |
|---|---|
| 文档类型 | 技术方案规划（规划版，不含实现） |
| 版本 | v0.1 草案 |
| 日期 | 2026-11-27 |
| 作者 | 看山工作台 · PM Master 工作流 |
| 关联文档 | `docs/PRD.md` §6 数据模型、`docs/PRD-v2.0-iteration-plan.md` §10 / §14、`docs/DEPLOY-modelscope.md` §持久化 |
| 状态 | 待确认（含 6 项需拍板决策） |

> **本文不含代码、不含建表语句、不触碰任何现有文件。** 所有表结构以字段清单形式描述，供评审用。

---

## 0. 首屏结论（12 行内）

**一句话判断**：你的问题不是"该不该加数据库"——数据库早就有了（`backend/recut.db`，SQLite + WAL，8 张表）；真正的缺口是**人物素材资产层根本不存在**，以及**锚点无法回溯**。

三条依据：

1. 【事实】`characters` / `tags` / `character_tags` 三表已实现文字型锚点（`prompt_token` + `lock_level` + `anchor_enabled`），`anchor_kit.py` 已是唯一编译入口——**锚点的"文字侧"已经做完了**。
2. 【事实】`uploads` 表只有 `user_id / sha256 / mime / bytes / width / height`，**没有任何字段把一张图关联到某个角色**。所谓"人物素材资产库"目前只有标签，没有图像资产；`characters.consistency` 因此永远是空的。
3. 【事实】镜头引用素材的 `reference_image_id` 存在 `projects.storyboard` 的 JSON 里（`schemas.py:58`），数据库层面**无外键、无反查、无级联**；删一张图会在 JSON 里留下悬挂 id。

**决策建议**：不迁移数据库，**先补一层资产模型**。按 `blobs`（内容寻址）/ `assets`（业务语义）/ `links`（引用台账）三层拆开，角色锚点升级为不可变版本快照。PostgreSQL 和向量库都**不进本期**，改为触发条件制（见 §7）。

---

## 1. 现状盘点

### 1.1 已有的数据设施【事实】

| 项 | 现状 | 来源 |
|---|---|---|
| 引擎 | SQLite 单文件 + WAL，标准库 `sqlite3`，无 ORM | `backend/db.py` |
| 事务 | `connect()` / `transaction()`（`BEGIN IMMEDIATE` 写锁） | `backend/db.py` |
| 迁移 | `init_db()` 幂等建表 + `_migrate()` 手写前向补列 | `backend/db.py` |
| 时间口径 | naive UTC ISO 字符串，字符串序 = 时间序 | `backend/db.py` |
| 隔离 | 全部查询强制带 `user_id` | `backend/assets_repo.py` |
| 乐观锁 | `characters.version` / `projects.version` 递增 | `backend/assets_repo.py` |
| 二进制 | 文件按 sha256 命名落盘 `backend/uploads/`，鉴权读取，不开静态目录 | `backend/uploads.py` |
| 搬家通道 | `/api/v1/data/export` / `import`，**不含图片** | `backend/data_port.py` |

### 1.2 现有 8 张表

| 表 | 职责 | 与本方案的关系 |
|---|---|---|
| `users` | 账号 | 不动 |
| `sessions` / `login_attempts` | 会话与风控 | 不动 |
| `projects` | 项目 + `storyboard` JSON 大对象 | 引用关系需外提 |
| `characters` | 角色主体 + `prompt_anchor` 历史字段 | 需补版本快照 |
| `tags` | 标签 + `prompt_token` / `lock_level` / `anchor_enabled` | 保留，结构已够用 |
| `character_tags` | 角色 ↔ 标签 | 保留 |
| `uploads` | 参考首帧 | **升级为资产层，本方案主战场** |

### 1.3 锚点编译链路【事实】

```
tags(prompt_token, lock_level) ──┐
                                 ├─► anchor_kit.compile() ─► {immutable, identity, mutable, sources}
characters.prompt_anchor ────────┘        （实时编译，不落盘）
                                              │
                        ┌─────────────────────┼──────────────────┐
                   正向生成/计划/展开/微调        反向视觉链路        前端展示
```

裁剪上限：`MAX_IMMUTABLE=8` / `MAX_IDENTITY=3` / `MAX_MUTABLE=4` / `MAX_CHARACTERS_PER_SHOT=4`。

---

## 2. 缺口清单（这才是要解决的问题）

| 编号 | 缺口 | 现象 | 严重度 |
|---|---|---|---|
| **G1** | 角色没有图像资产 | 「人物素材资产库」只有文字标签；上传的图只能绑镜头，不能绑角色 | P0 |
| **G2** | 锚点不可追溯 | `anchor_kit` 每次实时编译。改了标签后，已生成的镜头用的是哪一版锚点无从得知，一致性问题无法复盘 | P0 |
| **G3** | 引用藏在 JSON 里 | `reference_image_id` 在 `storyboard` JSON 中，无外键、无反查「这张图被哪些镜头用了」、无级联 | P1 |
| **G4** | 素材无生命周期 | `uploads` 无 `deleted_at`、无引用计数；sha256 文件可能被多行共享，删行不敢删文件，磁盘只增不减 | P1 |
| **G5** | 跨实例搬家丢图 | `data_port` 只导结构化数据，图片必须重传（已在注释中承认） | P1 |
| **G6** | 单实例天花板 | SQLite 写锁，`uvicorn --workers > 1` 不可用（PRD §8 已记录） | P2（触发制） |
| **G7** | 一致性评分无底座 | `characters.consistency` 字段空置，缺角色参考图就无法计算 | P2（依赖 G1） |
| **G8** | 迁移机制会腐化 | `_migrate()` 是一串手写 `if "x" not in columns`，已有 4 处，继续加会不可维护、不可回滚、不可审计 | P1 |

【判断】G1 + G2 是「人物角色锚点与素材资产库」这个命题的全部实质内容，G8 是继续加任何表的前置条件。先做 G8 → G1 → G2，其余按触发条件排。

---

## 3. 目标架构：存储三层分离

### 3.1 分层原则

| 层 | 承载 | 载体 | 可变性 |
|---|---|---|---|
| **内容层（blob）** | 字节本身，内容寻址 | 本地 CAS 目录 → 可切对象存储 | 不可变 |
| **资产层（asset）** | 业务语义：谁的、什么用途、授权状态 | 关系表 | 可变（软删） |
| **引用层（link）** | 谁在用、用在哪 | 关系表 | 可变 |
| **锚点层（anchor）** | 角色的提示词契约 | 关系表 + 不可变版本快照 | 主体可变 / 快照不可变 |

【判断】当前 `uploads` 一张表同时承担了 blob、asset、link 三重职责，这正是 G3/G4/G5 的共同根因。拆开后每一层的生命周期规则各自独立，删除、迁移、导出都变成局部问题。

### 3.2 实体关系

```mermaid
erDiagram
    users ||--o{ characters : owns
    users ||--o{ assets : owns
    blobs ||--o{ assets : "内容寻址"
    characters ||--o{ character_assets : has
    assets ||--o{ character_assets : used_by
    characters ||--o{ character_anchor_versions : snapshots
    characters ||--o{ character_tags : tagged
    tags ||--o{ character_tags : applied
    assets ||--o{ asset_links : referenced
    projects ||--o{ asset_links : references
    projects ||--o{ shot_anchor_bindings : records
    character_anchor_versions ||--o{ shot_anchor_bindings : pinned
```

**表格兜底（客户端不渲染 Mermaid 时看这张）**：

| 父 | 子 | 关系 | 说明 |
|---|---|---|---|
| `blobs` | `assets` | 1 : N | 同一字节内容可被不同用户登记为各自的资产 |
| `users` | `assets` | 1 : N | 资产归属，查询强制过滤 |
| `characters` | `character_assets` | 1 : N | 角色的参考图 / 三视图 / 服装 / 道具 |
| `assets` | `character_assets` | 1 : N | 一张图可同时是 A 的服装参考和场景参考 |
| `characters` | `character_anchor_versions` | 1 : N | 每次锚点变更产生一个不可变快照 |
| `character_anchor_versions` | `shot_anchor_bindings` | 1 : N | 镜头生成时钉住的锚点版本 |
| `assets` | `asset_links` | 1 : N | 引用台账，支撑反查与安全删除 |

---

## 4. 核心数据模型（字段清单，非建表语句）

### 4.1 `blobs` — 内容层

| 字段 | 类型 | 约束 / 说明 |
|---|---|---|
| `sha256` | TEXT | **主键**。内容寻址，天然全局去重 |
| `mime` | TEXT | 白名单内（图像 + 后续视频） |
| `bytes` | INTEGER | 字节数 |
| `width` / `height` | INTEGER | 可空（现有解析器只认 PNG/JPEG） |
| `storage` | TEXT | `local` / `oss` / `s3`，为 §6.P3 预留 |
| `storage_key` | TEXT | 本地即相对路径；对象存储即 object key |
| `refcount` | INTEGER | 被多少条 `assets` 引用，归零才允许物理删 |
| `created_at` | TEXT | — |

**关键取舍**：`blobs` **不带 `user_id`**。同一张图两个用户各传一次，只存一份字节、两条 `assets`。隔离在 `assets` 层做，不在 `blobs` 层做。

### 4.2 `assets` — 资产层

| 字段 | 类型 | 约束 / 说明 |
|---|---|---|
| `id` | INTEGER | 主键 |
| `user_id` | INTEGER | → `users.id`，级联删除，所有查询必带 |
| `sha256` | TEXT | → `blobs.sha256` |
| `kind` | TEXT | `character_ref` / `character_turnaround` / `costume` / `prop` / `scene_ref` / `shot_first_frame` / `style_ref` |
| `title` | TEXT | 人看的名字 |
| `source` | TEXT | `upload` / `generated` / `imported`（搬家导入） |
| `source_model` | TEXT | 生成来源模型标识，可空 |
| `source_prompt_sha` | TEXT | 生成用提示词的哈希（**不存全文**，与埋点口径一致） |
| `license_state` | TEXT | `unknown` / `self_owned` / `authorized` / `restricted`。默认 `unknown` |
| `notes` | TEXT | 授权来源备注，占位符示例：`<授权方>` |
| `deleted_at` | TEXT | 软删。软删后不进任何列表，但历史快照仍可解析 |
| `created_at` / `updated_at` | TEXT | — |

唯一约束：`(user_id, sha256, kind)` — 同一用户不会把同一张图以同一用途登记两次。

> ⚠️ `license_state` 与 `notes` **只是记录字段与流程钩子，不构成任何法律结论**。涉及真人肖像、他人 IP 的授权判定须由法务确认。

### 4.3 `character_assets` — 角色 ↔ 资产

| 字段 | 类型 | 说明 |
|---|---|---|
| `character_id` | INTEGER | → `characters.id`，级联 |
| `asset_id` | INTEGER | → `assets.id`，级联 |
| `role` | TEXT | `primary_face` / `turnaround_front` / `turnaround_side` / `turnaround_back` / `costume` / `prop` / `expression` |
| `sort_order` | INTEGER | 展示与「取第一张做参考」的顺序 |
| `is_canonical` | INTEGER | **同一 character 下 `is_canonical=1` 的行唯一**（部分唯一索引）。一致性评分和参考图下发都只认这一张 |
| `created_at` | TEXT | — |

主键 `(character_id, asset_id, role)`。

【判断】`is_canonical` 是 G7（一致性评分）的全部前置条件：评分需要一个确定的「标准像」，否则"跟哪张比"永远说不清。

### 4.4 `character_anchor_versions` — 锚点快照（G2 的答案）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | INTEGER | 主键 |
| `character_id` | INTEGER | → `characters.id` |
| `version` | INTEGER | 与 `characters.version` 同源递增 |
| `schema` | TEXT | 固定 `recut.character-anchor/1`（沿用 `anchor_kit.ANCHOR_SCHEMA`） |
| `payload` | TEXT | `anchor_kit.CharacterAnchor.public()` 的 JSON 全文：`immutable` / `identity` / `mutable` / `sources` |
| `payload_sha256` | TEXT | 内容哈希，**相同编译结果不产生新版本**（幂等，避免改个中文名就刷一版） |
| `canonical_asset_id` | INTEGER | 该版本对应的标准像，可空 |
| `created_at` | TEXT | — |

唯一约束：`(character_id, version)`；去重索引：`(character_id, payload_sha256)`。

**写入时机**：角色或其标签发生影响编译结果的改动时，由 `anchor_kit` 编译后比对 `payload_sha256`，不同则追加一版。**只追加，永不更新，永不删除。**

### 4.5 `shot_anchor_bindings` — 生成时钉住的锚点

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | INTEGER | 主键 |
| `project_id` | INTEGER | → `projects.id`，级联 |
| `shot_id` | INTEGER | `storyboard.shots[].id`（JSON 内的逻辑 id，非外键） |
| `anchor_version_id` | INTEGER | → `character_anchor_versions.id` |
| `injected_tokens` | TEXT | 裁剪**之后**真正进提示词的 token JSON（裁剪上限见 §1.3） |
| `created_at` | TEXT | — |

【判断】这张表把"第 5 镜的服装为什么和第 3 镜不一样"从玄学变成一次 join：对比两镜钉住的 `anchor_version_id` 与 `injected_tokens` 即可。它同时是 v1.3 Continuity Ledger 的事实底座——账本需要的"当时用了什么"，只能从这里来。

### 4.6 `asset_links` — 引用台账（G3 + G4 的答案）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | INTEGER | 主键 |
| `asset_id` | INTEGER | → `assets.id` |
| `scope` | TEXT | `project_shot` / `character` / `project_style` |
| `project_id` | INTEGER | 可空 |
| `shot_id` | INTEGER | 可空 |
| `character_id` | INTEGER | 可空 |
| `created_at` | TEXT | — |

唯一约束：`(asset_id, scope, project_id, shot_id, character_id)`。

**同步口径**：`storyboard` JSON 里的 `reference_image_id` 仍是**用户编辑的唯一事实来源**，`asset_links` 是**保存时重建的派生索引**（与 PRD v2.0 的 ADR-2「timeline 是派生数据」同一原则）。派生数据丢了可以重算，因此不需要双写事务强一致。

### 4.7 字段级安全与合规口径

- 任何表都不写入密钥、令牌、明文提示词全文；只存哈希与长度。
- 数据库路径、上传目录一律通过 `APP_DB_URL` / `UPLOAD_DIR` 配置注入，文档与代码注释中只用相对路径。
- 导出包不含 `password_hash`、不含会话、不含登录尝试记录（沿用 `data_port` 现有口径）。

---

## 5. 素材资产的物理存储策略

### 5.1 继续用内容寻址（CAS）

【事实】`uploads.py` 已经在做：文件按 sha256 命名落盘、同内容复用。这个设计是对的，**保留并强化**。

目录分片（避免单目录数万文件）：

```
uploads/
  ab/
    cd/
      abcdef0123...png
```

取 sha256 前 2 位 / 次 2 位作两级目录。

### 5.2 删除语义（三段式，不可跳步）

| 步骤 | 动作 | 可逆 |
|---|---|---|
| 1 | 用户删除 → `assets.deleted_at` 置值 | ✅ 可恢复 |
| 2 | `blobs.refcount` 减一 | ✅ |
| 3 | 离线清理任务：`refcount = 0` 且软删超 N 天 → 删物理文件 + 删 `blobs` 行 | ❌ 不可逆 |

【判断】`refcount` 不做实时触发器，改为**保存时重算 + 定期对账**。SQLite 下触发器会让写路径复杂化，而这个计数即便短暂不准也只影响清理时机，不影响正确性。

### 5.3 对象存储的切换点

`blobs.storage` + `storage_key` 两个字段已经把抽象做好了。切 OSS/S3 时只需替换读写适配器，**不改任何表结构**。【判断】当前不切——单机单人、素材量小，引入对象存储只增加一套凭据和一类故障。触发条件见 §7。

---

## 6. 分阶段实施路线

> 与 `docs/PRD-v2.0-iteration-plan.md` 的版本节奏对齐：P0/P1 可并入 v1.1 收口，P2 并入 v1.3 资产交接，P3/P4 为触发制。

### P0 — 迁移机制固化（前置，必须先做）

**为什么排第一**：【判断】`_migrate()` 的手写补列已累积 4 处，再加 6 张表会直接不可维护、不可回滚、不可审计。不先修这个，后面每一步都在加技术债。

| 内容 | 说明 |
|---|---|
| 版本化迁移 | 建 `schema_migrations(version, name, applied_at, checksum)`；迁移脚本编号顺序执行，已执行的跳过 |
| 迁移脚本目录 | `backend/migrations/0001_xxx.sql` 形式，纯 SQL，可被人工 review |
| 不引入 Alembic | 【判断】无 ORM 的项目引入 Alembic 要先引入 SQLAlchemy，代价远大于收益；手写 runner 约 60 行 |
| 备份点 | 执行前自动拷贝 `recut.db` 到 `recut.db.bak-<时间戳>` |

**验收**：空库从 0 建到最新版成功；已有库（含你本地 `recut.db` 的真实数据）升级后所有现存测试通过；重复执行迁移无副作用。

### P1 — 人物素材资产库落地（G1 + G3 + G4）

| 内容 | 说明 |
|---|---|
| 新增 `blobs` / `assets` / `character_assets` / `asset_links` | 字段见 §4 |
| `uploads` 数据迁移 | 每行拆成 `blobs` 1 行 + `assets` 1 行（`kind='shot_first_frame'`，`source='upload'`）；`uploads` 保留为**只读兼容视图**，一个版本后再下线 |
| 角色详情页接入 | 角色可挂参考图 / 三视图 / 服装 / 道具，指定一张 `is_canonical` |
| 引用反查 | 「这张素材被哪些镜头用了」；删除前给出影响面提示 |
| `data_port` 扩展 | 导出包改为 zip：`data.json` + `blobs/<sha256>`；导入时按 sha256 去重 → 解决 G5 |

**验收**：
- 真实数据迁移后，原有镜头的参考首帧全部仍可正常显示（零丢图）。
- 角色挂 3 张图后，删除其中被镜头引用的那张会被拦截并提示具体镜头号。
- 导出 → 在另一个空实例导入 → 角色、标签、项目、**图片**全部还原。

### P2 — 锚点版本化与生成留痕（G2）

| 内容 | 说明 |
|---|---|
| 新增 `character_anchor_versions` / `shot_anchor_bindings` | 字段见 §4.4 / §4.5 |
| `anchor_kit` 增加「编译后快照」钩子 | 唯一入口已经存在，改动面小 |
| 生成四链路写绑定 | 生成 / 计划 / 展开 / 微调，各自记录钉住的版本与实际注入 token |
| 前端：锚点历史 | 角色页可看「锚点变更历史」；镜头卡片可看「本镜用的是第几版锚点」 |
| 漂移提示 | 角色锚点已更新但某些镜头仍钉在旧版 → 标黄 + 一键重注入 |

**验收**：
- 改一个标签的 `prompt_token` 后，旧镜头仍显示旧版锚点，新生成镜头用新版。
- 同一角色编译结果不变时重复保存，**不产生新版本行**（幂等校验）。
- 任取两镜可对比出锚点差异（这是 v1.3 audit 的输入）。

### P3 — 检索与一致性（触发制，默认不做）

| 内容 | 触发条件 |
|---|---|
| 一致性评分（SFace ONNX，比对首帧与 `is_canonical` 参考图） | P1 完成且用户确实在上传角色参考图（≥ 50% 角色有标准像） |
| 素材语义检索（向量） | 单用户资产 > 2000 条，且出现"找不到之前那张图"的真实反馈 |

【判断】PRD v2.0 的 **ADR-3 明确拒绝向量数据库**，本方案沿用。若将来真要上，优先 `sqlite-vec` 扩展（同进程、同文件、同备份），**不引入 Chroma/Redis 这类常驻服务**——那会同时增加一个部署单元、一套备份策略和一类故障。

### P4 — PostgreSQL 迁移（触发制，默认不做）

**触发条件（满足任一即启动评估，而不是按时间表推进）**：

| 信号 | 阈值 |
|---|---|
| 并发写冲突 | `database is locked` 在日志中周均 > 5 次 |
| 多实例需求 | 确定要跑 `--workers > 1` 或多副本 |
| 单库体积 | `recut.db` > 2 GB |
| 多租户/协作 | PRD 中"不做多人协作"的边界被正式推翻 |

【判断】当前四条都不成立（单机、单人、≤24 镜）。**提前迁移 Postgres 是拿确定的运维成本换不确定的收益。**

迁移成本预估【假设，需实测校准】：
- `db.py` 连接层改造 + 所有 `?` 占位符改 `%s`：约 1 人日
- 迁移脚本方言差异（`AUTOINCREMENT` → `SERIAL`、`PRAGMA` 剔除）：约 0.5 人日
- 数据搬迁与双跑验证：约 1 人日

**降低迁移成本的现在就能做的事**：新迁移脚本只用两种方言的公共子集；不用 SQLite 专有语法写业务逻辑；时间继续统一存 UTC ISO 字符串。

### 阶段汇总

| 阶段 | 主题 | 解决缺口 | 建议时机 | 是否默认执行 |
|---|---|---|---|---|
| P0 | 迁移机制 | G8 | v1.1 | ✅ |
| P1 | 素材资产库 | G1 G3 G4 G5 | v1.1–v1.2 | ✅ |
| P2 | 锚点版本化 | G2 G7 前置 | v1.3 前 | ✅ |
| P3 | 检索与评分 | G7 | 触发制 | ❌ |
| P4 | PostgreSQL | G6 | 触发制 | ❌ |

---

## 7. 技术选型判断（省得反复纠结）

| 问题 | 结论 | 理由 |
|---|---|---|
| 要不要上 ORM？ | **不要** | `db.py` 的注释已给出理由（读模式简单、少一个升级负担），且 P4 若迁 Postgres，手写 SQL 的方言差异比 ORM 的行为差异更可控 |
| 要不要 Alembic？ | **不要** | 依赖 SQLAlchemy；自写 60 行 runner + 纯 SQL 脚本更透明 |
| 图片存 DB 还是文件？ | **文件 + CAS** | 已是现状且正确；BLOB 入库会让备份、WAL、迁移全部变重 |
| 要不要对象存储？ | **暂不**，但预留 `storage` / `storage_key` | 触发条件：部署到多实例，或 `/mnt/workspace` 持久卷被证明不可靠（`DEPLOY-modelscope.md` 已记录该风险） |
| 要不要向量库？ | **不要**（沿用 ADR-3） | 若必须，用 `sqlite-vec` 同进程扩展 |
| 要不要 Redis / 队列？ | **不要** | v1.4 的 `jobs` 表在 SQLite 里做轮询队列足够；单机并发 3 |
| 锚点存 JSON 还是拆表？ | **快照存 JSON，主体拆表** | 主体要查询/筛选（拆表），快照只需整体读回（JSON 更省心且天然不可变） |
| 删除用硬删还是软删？ | **资产软删 + 离线物理清理** | 硬删会让历史快照里的 `canonical_asset_id` 变悬挂引用 |

---

## 8. 风险登记

| 风险 | 概率 | 影响 | 前置信号 | 缓解 |
|---|---|---|---|---|
| `uploads` → `assets` 迁移丢图 | 中 | 高（用户数据不可逆） | 迁移脚本在测试库上行数不匹配 | 迁移前自动备份 `.db` + 不删 `uploads` 表（保留一个版本）+ 迁移后行数与 sha256 集合双向校验 |
| 锚点快照膨胀 | 中 | 中（库变大） | 单角色版本数 > 200 | `payload_sha256` 幂等去重；超阈值保留最近 50 版 + 被引用版本（被 `shot_anchor_bindings` 引用的永不清理） |
| `asset_links` 与 JSON 不同步 | 高 | 低（派生数据） | 反查结果与卡片显示不一致 | 定位为派生索引，保存时整体重建；提供一次性重算入口 |
| 范围膨胀到「素材市场」 | 中 | 高（偏离定位） | 出现"要不要支持分享素材"的讨论 | PRD v2.0 §9 已明确「不做素材市场」，本方案不提供跨用户资产可见性 |
| 肖像/版权合规 | 中 | 高 | 用户上传真人照片 | `license_state` 只做记录与提示，**不做判定**；真人素材的合规结论须法务确认，本方案不替代 |
| 为未来需求过度设计 | 中 | 中 | 本文档的 P3/P4 被提前启动 | 已写成触发条件制，无信号不启动 |

---

## 9. 待确认决策清单（需要你拍板）

| 编号 | 决策项 | 选项 | 我的建议 |
|---|---|---|---|
| **D1**【待确认】 | 「人物素材资产库」的实际形态 | (a) 角色参考图库，服务一致性 (b) 通用素材管理器，含场景/道具/BGM (c) 生成结果的回收站 | **(a)**，与产品定位「生成之前的决定」一致；(b) 会滑向素材市场 |
| **D2**【待确认】 | 是否接受「先加表、暂不迁 Postgres」 | 接受 / 要求一步到位迁 Postgres | **接受**。四条触发条件当前均不成立 |
| **D3** | `uploads` 表的下线节奏 | (a) P1 即改写全部调用方 (b) 保留一版做兼容，下版下线 | **(b)**，降低一次性回归风险 |
| **D4** | 素材是否允许跨项目复用 | 允许（资产属用户） / 隔离（资产属项目） | **允许**。角色本来就是跨项目资产，素材若隔离会逼用户重传 |
| **D5** | 锚点快照保留策略 | 全量永久 / 最近 N 版 + 被引用版本 | **后者**，N 暂定 50 |
| **D6**【待确认】 | 这一轮投入预算 | 只做 P0 / P0+P1 / P0+P1+P2 | **P0+P1**。P2 等 P1 跑出真实数据后再启动，避免对未验证的用法做版本化 |

---

## 10. 本期明确不做

| 不做的事 | 理由 |
|---|---|
| PostgreSQL 迁移 | 触发条件未成立（§6.P4） |
| 向量数据库 / 语义检索 | 沿用 ADR-3 |
| 对象存储接入 | 已留抽象字段，无需提前接 |
| 引入 ORM / Alembic | 增加依赖与心智负担 |
| 跨用户素材共享 | 越过「不做素材市场」边界 |
| 一致性评分算法实现 | 依赖 P1 产出的标准像，且需真实数据验证可行性 |
| 多人协作与资产权限模型 | PRD v1.0 / v2.0 均已排除 |

---

## 11. 下一步

1. 先答 §9 的 **D1 / D2 / D6** 三项——它们决定后面还要不要细化。
2. 确认后我可以继续产出（仍不写实现代码）：
   - P0 + P1 的逐条迁移脚本清单与执行顺序
   - 受影响的 API 契约变更表（`uploads` / `assets` / `characters` 三组端点）
   - 数据迁移的回归测试用例清单
3. 确认 D6 后再进入编码阶段。

> 【待确认】本文档基于代码库静态阅读得出，未运行服务、未查询你本地 `recut.db` 的真实数据量。素材条数、角色数、库体积这些会影响 P3/P4 触发判断的数字，需要你补充或允许实测。
