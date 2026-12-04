# Web 端 + 移动端 UI 适配实施计划

> 目标场景：部署到魔搭（ModelScope）创空间后，网页访问正常可用，同时手机访问也有良好的 UI 体验。
>
> 状态：**P0–P7 已全部执行完毕并通过验证**（含 Playwright 响应式冒烟 12/12）。
> 剩余为需要真机与账号参与的动作：实机走查、提交并推送到魔搭创空间、字体最终取舍。
> 执行结果、验收数据与待决事项见 [mobile-adaptation-report.md](mobile-adaptation-report.md)。

## 一、已确认的决策

| 决策项 | 结论 | 对计划的影响 |
|---|---|---|
| 手机端范围 | **完整可用**（可生成 / 可逆推） | P3 移动导航为**必做**；被隐藏的 `.left-panel` 必须重新可达；故事板底部加 sticky 主 CTA |
| 导航形态 | **顶部汉堡 + 左侧抽屉** | 复用现有 `<aside class="left-panel">` 标记，仅加包裹层 + `drawerOpen` 状态 + 遮罩；不新写移动版 UI |
| 桌面约束 | **≥1280px 像素级不变** | 所有改动关进 `max-width` 媒体查询；P1 收敛必须可证明等价；桌面端 7–11px 小字号**不修**；截图 diff 作为门禁 |
| 测试设施 | **允许新增 Playwright** | P0 抓 10 视口「改造前」基线快照；P7 加响应式冒烟（无横向溢出 + 触控目标 + 抽屉可达 + mock LLM 走通生成） |

## 二、现状勘查结论（含证据）

**技术栈**：Vue 3 + TS + Vite 6 + Tailwind 3.4 · 无 vue-router · 无状态库 · 无 UI 测试设施

| 事实 | 证据位置 |
|---|---|
| 单页无路由，`main.ts` 只挂载 `App.vue` | `frontend/src/main.ts:1-5` |
| `App.vue` 1431 行：脚本 1–1133 / 模板 1135–1162 / 内联 `<style>` 1164–1431 | `frontend/src/App.vue:1135-1162` |
| 存在两套互相覆盖的全局样式表：`style.css:4`（压缩成单行的 22KB）与 `App.vue:1167`（同样压缩成单行的巨型规则） | `frontend/src/style.css:4` · `frontend/src/App.vue:1167` |
| 两个文件都写了 `@tailwind` 三件套 | `frontend/src/style.css:1-3` · `frontend/src/App.vue:1166` |

### 发现 1：级联被「漂移的重复规则」吃掉，已有响应式部分失效

`App.vue` 的样式在级联中晚于 `style.css`，同权重下必胜。构建产物实测顺序：

```
@ 5967   .canvas{padding:25px 30px 16px;min-width:0}        ← style.css 基础
@21600   .canvas{padding-inline:42px}                       ← style.css @1600px（大屏）
@21781   .canvas{padding-inline:24px}                       ← style.css @1150px（平板）
@35484   .canvas{padding:25px 30px}                         ← App.vue 基础【胜出，干掉上面两条】
@41983   .canvas{padding:18px 12px}                         ← App.vue @720px（手机，胜出）
```

即**大屏和平板的内边距适配从来没生效过**。同类重复：`.shot-card{` 5 条、`.canvas-footer{` 5 条、`.topbar{` 4 条、`.export-btn{` 3 条。`style.css` 中相当一部分是死代码（`.right-panel` 在模板里**已不存在**，被 `AssetCenter` 弹窗取代）。

### 发现 2：手机上「无法创作」——功能性缺口

现有断点只有 3 个：`min-width:1600px`、`max-width:1150px`、`max-width:720px`（外加 2 处 Tailwind 类）。手机断点实际内容：

```css
@media(max-width:720px){ … .workspace{display:block}
  .left-panel,.right-panel{display:none}   /* ← 整个创作面板被隐藏 */
  .canvas{padding:18px 12px} … }
```

而 `.left-panel`（`frontend/src/App.vue:1142-1147`）是**唯一的创作入口**：剧情梗概输入、二创风格九宫格、正向/逆向切换、素材上传、`生成分镜脚本`、角色锚点卡。**没有任何抽屉 / 汉堡菜单 / 底部导航作为替代**。

结论：手机端能登录、切项目、看故事板、微调、导出，**但不能生成、不能逆推**。空态文案还在引导用户去点一个不存在的面板 —— `frontend/src/components/ShotBoard.vue:103`：`还没有镜头，先点左侧「生成分镜脚本」`。

### 发现 3：触屏上部分按钮「不可达」

纯 `:hover` 才显形的操作，在触摸设备上没有 hover 态：

- `.character-actions{opacity:0}` + `.character-card:hover` → 角色**编辑/删除**按钮
- `.scene-actions{opacity:0}` + `.shot-card:hover` → 首帧**上传/移除**
- `.chip-actions{display:none}` + `.tag-chip:hover` → 标签**编辑/删除**

### 发现 4：硬编码宽度会横向溢出

- `.plan-row` 固定 8 列 `26px 62px 96px 62px 132px 1fr 18px 24px` + `gap:6px`×7 ≈ **462px 起**，且**无任何媒体查询兜底**。手机可用宽约 351px → 溢出 ~111px。两阶段生成的「镜头计划」面板在手机上必崩。
- `.project-name input{width:190px}`、`.asset-search input{width:190px}`

### 发现 5：排版与触控规格不达移动端标准

- 字号普遍 **7–11px**（`.canvas-footer` 实际 9px、`.prompt-text` 9px，大量 `8px/9px`）→ 手机上不可读
- 触控目标 **22×22 / 24×24 / 30×30 / 34px 高** → 远低于 44×44 建议值
- 视口 meta 基本正确（`width=device-width, initial-scale=1.0`，`body{min-width:320px}`），但缺 `viewport-fit=cover`、无刘海安全区 `env(safe-area-inset-*)`、大量 `100vh`/`86vh`/`88vh`（`.workspace`、`.sheet-card`、`.asset-center`）→ 移动浏览器工具栏会裁切弹窗，应用 `dvh`

### 发现 6：平板带（768–1023px）是最差区间

`md:grid-cols-2`（`frontend/src/components/ShotBoard.vue:75`）在 ≥768px 生效，而此时 230px 侧栏仍占位 → 画布仅约 540px，**两张故事板卡片并排**。同时现有断点是 720px、Tailwind 断点是 768px，**两者错位**造成 721–767px 的夹缝行为。

### 发现 7：部署相关的移动端隐患

- `frontend/src/App.vue:1165` 用 `@import` 拉 **Google Fonts**（含 `Noto Sans SC` 全量中文）。魔搭创空间在国内，该域常不可达 → **首屏渲染阻塞 / FOIT**，手机弱网下尤其明显。
- 静态服务：`backend/main.py:473` `app.mount("/", StaticFiles(..., html=True))`，无路由故无需 SPA fallback；Docker 同源出页面与 `/api`，无 CORS/Cookie 跨站问题。
- `frontend/public/` 为空：无 favicon、无 apple-touch-icon、无 manifest。

### 验证设施现状

仅 `vue-tsc -b` + `vite build`，**无 Playwright / 无 e2e**。本机 Node v20.10.0 / npm 10.9.0；后端 `.venv` Python 3.12.8；`backend/tests/mock_llm.py` 存在可用于无 Key 联调。

## 三、目标与验收标准

**硬约束：桌面端（≥1280px）视觉与交互保持不变**，改动收敛在 `max-width` 媒体查询与能力查询内，用截图 diff 把关。

| 目标 | 验收口径 |
|---|---|
| 无横向滚动 | 每个视口下 `document.documentElement.scrollWidth ≤ clientWidth + 1` |
| 功能完整可达 | 手机端可完成：登录 → 输入创意 → 生成 → 确认计划 → 展开 → 微调 → 导出 |
| 可读 | 正文 ≥13px，辅助信息 ≥11px，无 <10px 文字 |
| 可点 | 所有可交互元素命中区 ≥44×44，间距 ≥8px |
| 安全区 | 刘海/圆角/手势条不遮挡 sticky 顶栏与底部操作条 |
| 弹窗可用 | 键盘弹起时不遮挡输入框；弹窗高度用 `dvh` 自适应 |

**验收视口矩阵**：360×640、390×844、414×896、430×932、768×1024、820×1180、1024×768（横屏）、1280×800、1440×900、1920×1080。

## 四、总体策略

**决策 A：先收敛为「单一全局样式表」，再谈响应式。**
第一步不做设计改造，只做等价搬移：把 `frontend/src/App.vue:1164-1431` 的内联 `<style>` **按原顺序原样**并入 `frontend/src/style.css`，删掉重复的 `@tailwind` 三件套。产出必须**像素级等价**。之后级联顺序从「隐式、易碎」变成「显式、可 grep、可预测」。

> 备选（不采纳）：把组件样式拆进各自 SFC 的 `<style scoped>`。收益更干净，但要动 20 个文件、重置全部级联，桌面回归风险过高。

**决策 B：沿用「桌面优先 + max-width」写法，不改成移动优先。** 现有 CSS 全是 `max-width`，改移动优先等于重写。

| 区间 | 命名 | 布局要点 |
|---|---|---|
| ≥1600px | 大屏 | 保持现状（侧栏 280） |
| 1280–1599px | 桌面默认 | **冻结，不改** |
| 1024–1279px | 小笔记本 | 侧栏 260→220 |
| 768–1023px | 平板 | 侧栏收起为抽屉；卡片**强制 1 列**（修发现 6） |
| ≤767px | 手机 | 单列 + 抽屉 + 底部操作条 |

外加能力查询：`@media (hover:none)`（修发现 3）、`@media (pointer:coarse)`、`@media (prefers-reduced-motion)`。

**决策 C：手机端以「顶栏汉堡 → 左侧抽屉」触达被隐藏的创作面板。** 复用同一份 `<aside class="left-panel">` 标记，加 `transform` + 遮罩 + `drawerOpen` 状态；桌面零影响。配套：故事板底部加 sticky 主 CTA，并把空态文案改为按视口区分。

## 五、工作分解

**P0 · 基线固化（零风险）**
1. `npm run build` + `vue-tsc --noEmit` 记录基线
2. Playwright 截图矩阵抓 10 个视口「改造前」快照
3. 记录桌面 1440×900 / 1920×1080 基准图

**P1 · 样式表收敛（等价搬移）**
4. `frontend/src/App.vue:1164-1431` 内联样式按原顺序并入 `frontend/src/style.css`；删重复 `@tailwind`
5. 删除死代码 `.right-panel` 及其在 3 个媒体查询中的引用
6. 合并 `.prompt-tabs` / `.prompt-tab` / `.prompt-stale` 重复定义
7. **门禁**：截图 diff ≈ 0，否则回退

**P2 · 断点与能力层**
8. `frontend/tailwind.config.js`：`screens` 显式对齐（`'2xl':1600`）
9. `frontend/src/style.css` 建立断点区块骨架（按区间注释分节）
10. 新增 `@media (hover:none)` 层：`.character-actions` / `.scene-actions` / `.chip-actions` 常显
11. 安全区：顶栏与底部操作条加 `env(safe-area-inset-*)`
12. 全量 `vh → dvh` 替换，保留 `vh` 兜底

**P3 · 移动导航（功能性解锁）**
13. `frontend/src/App.vue:1138` 顶栏：窄屏加汉堡按钮；`导出剪映草稿`/`资产与灵感` 收进溢出菜单；项目名输入改为可截断展示
14. `frontend/src/App.vue:1141-1147`：`.workspace` 包一层抽屉容器 + 遮罩；`left-panel` 由 `display:none` 改为可滑出
15. 故事板底部 sticky 主 CTA 条（移动专属）
16. `frontend/src/components/ShotBoard.vue:103` 空态文案按视口区分

**P4 · 逐组件响应式重排**
17. `frontend/src/components/PlanPanel.vue`：`.plan-row` 在 ≤767px 由 8 列固定网格改为竖排卡片，桌面保持 8 列
18. `frontend/src/components/AssetCenter.vue`：≤767px 全屏化（`width:100vw; height:100dvh; border-radius:0`），搜索框自适应
19. 对话框（`LoginDialog` / `CharacterEditor` / `RefineDialog` / `ExportDialog` / `CharacterPicker`）：`.sheet-card` 手机端改底部弹层，`max-height` 用 `dvh`，输入框聚焦时自动滚动可见
20. `frontend/src/components/ShotCard.vue`：列表模式缩略图列 120→90 确认生效；卡片单列铺满；操作区触控放大
21. `frontend/src/components/StoryboardStrip.vue`：保持横向滚动，缩略项提升到 44px 命中区
22. `frontend/src/components/UserMenu.vue` / `TagPanel.vue` / `CharacterCard.vue`：触控目标与常显操作

**P5 · 排版与触控规格（仅 ≤1279px）**
23. 建立移动端字号下限（正文 ≥13px、辅助 ≥11px），在 ≤767px 层统一抬起
24. 触控目标统一 ≥44×44，检查相邻间距

**P6 · 部署性能与元信息**
25. 字体自托管（或系统字体栈 + 本地中文回退），**移除** `frontend/src/App.vue:1165` 的 Google Fonts `@import`
26. `frontend/index.html:5`：加 `viewport-fit=cover`；补 favicon / apple-touch-icon / manifest（可选 PWA）
27. 更新 `docs/DEPLOY-modelscope.md` 与 `README.md` 的移动端说明

**P7 · 验证与收口**
28. 新增 `@playwright/test`：响应式冒烟 —— 登录 → 开抽屉 → 输入 → 用 `backend/tests/mock_llm.py` 生成 → 断言无横向溢出、触控目标达标、抽屉可达
29. 真机验证：iOS Safari + Android Chrome 打开魔搭部署的 HTTPS 地址；含创空间内嵌 iframe 视图、横屏、键盘弹起
30. 桌面回归：1440×900 / 1920×1080 截图 diff 门禁
31. 同步 PRD 与 README

## 六、风险与对策

| 风险 | 对策 |
|---|---|
| 级联脆弱，新规则被静默覆盖 | P1 先收敛为单一样式表并截图验证等价 |
| 桌面回归 | 桌面规则冻结；改动全部关进 `max-width`；截图 diff 门禁 |
| `dvh` 在旧 Android WebView 不支持 | 先写 `vh` 再写 `dvh`，天然降级 |
| 抽屉改造触碰大模板（App.vue 单行超长行） | 仅增包裹层与状态，不重排既有标记 |
| 国内网络拉 Google Fonts 阻塞首屏 | P6 自托管，属部署必改项 |
| 无既有 e2e 设施 | Playwright 仅跑响应式冒烟，不追求全量用例 |

## 七、执行顺序与门禁

```
P0 基线固化 ──► P1 样式表收敛 ──[门禁:截图 diff≈0]──► P2 断点与能力层
                                                          │
                              ┌───────────────────────────┘
                              ▼
                        P3 移动导航（功能解锁）──► P4 逐组件重排 ──► P5 排版/触控规格(≤1279px)
                              │
                              ▼
                        P6 字体自托管 + 视口/图标元信息 ──► P7 Playwright 冒烟 + 真机 + 桌面回归
```

两条守住「桌面像素级不变」的承诺：
- P1 只做**等价搬移**，不做任何设计改动；截图 diff 不为 0 立即回退。
- P2 之后新增的每一条规则都必须写在 `@media` 内，桌面（≥1280px）区块冻结。

## 八、环境阻塞记录

**2026-12-01**：`P0` 执行时 `npm run build` 报
`error TS5033: Could not write file 'E:/hks-AIGC-video/frontend/node_modules/.tmp/tsconfig.app.tsbuildinfo': EPERM: operation not permitted`。

排查结论：不是 TypeScript 问题，而是 Windows 文件权限问题。
- `E:\hks-AIGC-video\frontend` 的当前所有者是本机另一个账号（`...-1006`），当前登录账号 `phantomcat\cxy`（`...-1001`）在该目录权限列表中**没有任何条目**，既无「修改」也无「更改权限」。
- 对比可写目录 `docs`：它带有 DSH 沙箱写入授权项 `S-1-4-973452190-187523016:(W,D,DC)`，`frontend` 完全缺失该项 —— 所以受限模式下 `frontend` 整棵子树（含 `src`）不可写，而仓库根与 `docs` 可写。
- 已运行技能脚本 `diagnose-windows-sandbox-acl` 尝试自动修复，结果 `VERDICT=PRECONDITION` → `REPAIR_REFUSED`：缺少「更改权限」权利，无法自行授权。**未做任何改动**（`FIXED=0 GRANTED=0 REFUSED=1 RESTORED=0`，无需回滚）。
- 报告：`E:\hks-AIGC-video\_dsh_acl_recovery\acl-report-6a84bf2adb2f45acba98fb40c7ee744d.jsonl`
- 阻塞影响：P1–P7 全部需要写 `frontend/` 源码，当前受限模式无法继续。
