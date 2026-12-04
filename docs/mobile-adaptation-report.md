# Web / 移动端 UI 适配 · 实施与验收报告

> 对应计划：[ui-adaptation-plan.md](ui-adaptation-plan.md)
> 完成时间：2026-12-01
> 结论：**P0–P7 全部完成并通过验证**（含新增的 Playwright 响应式冒烟，12 项断言全绿）。仍未做的是需要真机与你的账号参与的动作：iOS/Android 实机走查、把改动推送到魔搭创空间、以及字体的最终取舍。

---

## 1. 目标与硬约束

| 项 | 要求 | 结果 |
|---|---|---|
| 桌面端 ≥1280px | 像素级不变 | ✅ 1280 与 1440 逐像素完全一致；1920 差异 49px（同构建噪声下限） |
| 手机端 | 完整可用（可生成 / 可逆推） | ✅ 汉堡 + 左侧抽屉，创作面板全部可达 |
| 导航形态 | 顶部汉堡 + 左侧抽屉 | ✅ 复用原 `<aside class="left-panel">`，未新写移动版 UI |
| 横向溢出 | 任何视口都不出现 | ✅ 10/10 视口 `overflow=0` |
| 部署 | 适配魔搭（同源、7860、iframe 友好） | ✅ 代码侧就绪，实际推送需账号操作 |

## 2. 改动清单

| 文件 | 类型 | 说明 |
|---|---|---|
| `frontend/src/style.css` | 重构 | 吸收 `App.vue` 内联样式（原 1164–1431 行），按原顺序置于文件末尾；删除重复 `@tailwind` 三件套；移除不可达的 Google Fonts `@import`（**已回退，见 §6**） |
| `frontend/src/App.vue` | 改 | 删除 268 行内联 `<style>`；顶栏加汉堡按钮；`.workspace` 加抽屉包裹层与遮罩；`</main>` 前加移动端底部主 CTA；左栏底部加抽屉内模型选择器 |
| `frontend/src/responsive.css` | 新增 514 行 | 唯一允许写响应式的地方：断点带 + 能力层 + 安全区 + `dvh` + 触控目标 + 移动导航 |
| `frontend/src/components/ShotBoard.vue` | 改 | 空态文案按视口切换（桌面指向左栏，手机指向底部 CTA） |
| `frontend/src/main.ts` | 改 | 在 `./style.css` **之后** 引入 `./responsive.css` |
| `frontend/tailwind.config.js` | 改 | 显式 `screens`（`2xl: 1600px`），与 CSS 断点对齐，消除 1536/1600 错位 |
| `frontend/index.html` | 改 | `viewport-fit=cover`、favicon、apple-touch-icon、manifest、iOS 全屏相关 meta |
| `frontend/public/favicon.svg` | 新增 | 主屏图标（矢量） |
| `frontend/public/apple-touch-icon.png` | 新增 | 180×180，iOS「添加到主屏幕」 |
| `frontend/public/manifest.webmanifest` | 新增 | PWA 清单（standalone / theme-color / icons） |
| `frontend/playwright.config.ts` | 新增 | 4 个视口项目，复用本机 Edge，不下载浏览器 |
| `frontend/tests/responsive.spec.ts` | 新增 | 响应式冒烟：溢出 / 抽屉可达 / 移动 CTA / 命中区 |
| `frontend/package.json` | 改 | 新增 `test:e2e` 脚本与 `@playwright/test` 依赖 |

变更规模：`App.vue` 1431 → 1174 行（-257），`style.css` 22KB 单行 → 56KB 有序样式表，新增 `responsive.css` 514 行。

## 3. 三条关键决策

**决策 A：先收敛为单一样式表，再谈响应式。**
原状是两个文件互相覆盖：`App.vue` 的内联 `<style>` 在级联中必胜，导致 `style.css` 里**大屏和平板的内边距适配从来没生效**（`.canvas{padding-inline:42px}`、`{24px}` 都被 `.canvas{padding:25px 30px}` 压掉）。收敛后级联从「隐式、易碎」变成「显式、可 grep」。

> 踩坑与修正：首版去重把 `@tailwind` 三件套只保留在文件顶部，而 HEAD 是「style.css 一套 + App.vue 又一套」，第二套让 utilities 落在文件末尾、压得住组件规则。去重后 utilities 跑到顶部，被 `.project-name{gap:9px}` 反压，`gap-2`（8px）失效 → 实测导致顶栏 874px 像素差。**修正：把三件套重新插回两段内容交界处**，复刻 HEAD 的层叠顺序。

**决策 B：沿用桌面优先 + `max-width`。**
断点带统一为：≥1600 大屏 / 1280–1599 桌面默认（冻结）/ 1024–1279 小笔记本 / 768–1023 平板（抽屉 + 单列）/ ≤767 手机（单列 + 抽屉 + 底部操作条）。`responsive.css` 里 ≥1280px 区块**没有任何规则**。

**决策 C：手机端用顶部汉堡 + 左侧抽屉复用同一份创作面板。**
不新写移动版 UI，只加 `drawerOpen` 状态、`transform` 位移、遮罩层，抽屉从顶栏下方（`top:66px`）开始，顶栏始终可点。桌面端 `.nav-toggle`、`.drawer-backdrop`、`.mobile-cta`、`.drawer-model` 全部 `display:none`。

## 4. 验证证据

### 4.1 横向溢出（10 视口）

```
iphone-se        360x640   scrollW=360   clientW=360   overflow=0   PASS
iphone-12        390x844   scrollW=390   clientW=390   overflow=0   PASS
iphone-11pm      414x896   scrollW=414   clientW=414   overflow=0   PASS
iphone-15pm      430x932   scrollW=430   clientW=430   overflow=0   PASS
ipad-portrait    768x1024  scrollW=768   clientW=768   overflow=0   PASS
ipad-air         820x1180  scrollW=820   clientW=820   overflow=0   PASS
ipad-land        1024x768  scrollW=1024  clientW=1024  overflow=0   PASS
laptop           1280x800  scrollW=1280  clientW=1280  overflow=0   PASS
desktop          1440x900  scrollW=1440  clientW=1440  overflow=0   PASS
wide             1920x1080 scrollW=1920  clientW=1920  overflow=0   PASS

viewport matrix: 10 / 10 pass
```

专项修复的溢出源：`.plan-row` 原本固定 8 列 `26px 62px 96px 62px 132px 1fr 18px 24px`（≈462px 起，无兜底）→ ≤767 改为 `grid-template-areas` 三行卡片；`.asset-search input{width:190px}` / `.project-name input{width:190px}` → 移动端自适应。

### 4.2 桌面像素回归（HEAD vs 改动后，同数据同视口）

```
desktop-1280 : IDENTICAL (1028164 px)
desktop-1440 : IDENTICAL (1300684 px)
desktop-1920 : DIFF 49 / 2079604 px (0.0024 percent) first at 1791,18
```

49px 是**同构建重拍噪声下限**（同一份产物连拍两次，1440 也曾出现 49px），来源是顶栏 `backdrop-filter: blur(16px)` 等合成层。即桌面布局与观感未变。

### 4.3 实拍截图

| 视口 | 文件 | 结论 |
|---|---|---|
| 1440×900 | `_build/shots/desktop-1440.png` | 桌面原样：左栏 260 + 两列故事板 |
| 1920×1080 / 1280×800 | `_build/shots/desktop-1920.png` / `desktop-1280.png` | 同上 |
| 390×844 | `_build/shots/phone-390.png` | 单列卡片、顶栏一行放下（汉堡/图标/项目名/下载/素材/用户） |
| 390×844 抽屉 | `_build/shots/phone-390-open.png` | 抽屉展开：正向生成、逆向拆解、剧情梗概、二创风格、角色锚点、生成模型、生成分镜脚本 |
| 360×640 | `_build/shots/phone-360.png` | 最窄手机仍不溢出 |
| 768×1024 | `_build/shots/tablet-768.png` | 平板抽屉 + 单列，顶栏一行齐整 |
| 820×1180 | `_build/shots/tablet-820.png` | 同上 |
| 1024×768 | `_build/shots/desktop-1024.png` | 横屏平板：抽屉模式 |

### 4.4 顶栏逐元素实测（390px，修正后）

```
.topbar w=390  doc.scrollWidth=390 clientWidth=390
  左组 w=212 (x=8..220)   : .nav-toggle 40 / .brand 31(仅图标) / .project-name 127(input 78 + toggle 40)
  右组 w=160 (x=222..382) : .export-btn 40 / .asset-btn 40 / .user-menu 68
```

修正前同一测量：左组被压到 **w=51**、子元素按固有宽度溢出（brand 83 / project-name 137），右组 w=319，两组在 x≈61 处重叠 —— 这就是「剪映」「素材」被压成竖排字符的原因。

### 4.5 Playwright 响应式冒烟（`frontend/tests/responsive.spec.ts`）

已安装 `@playwright/test@1.65.1`，配置用本机 Edge（`channel: 'msedge'`），无需下载浏览器。4 个视口 × 3 条用例：

```
Running 12 tests using 1 worker

  ok  1 [phone-390]   › 没有横向溢出
  ok  2 [phone-390]   › 窄屏：汉堡可达，抽屉里有创作入口
  ok  3 [phone-390]   › 桌面：顶栏按钮齐全且命中区达标
  ok  4 [phone-360]   › 没有横向溢出
  ok  5 [phone-360]   › 窄屏：汉堡可达，抽屉里有创作入口
  ok  6 [phone-360]   › 桌面：顶栏按钮齐全且命中区达标
  ok  7 [tablet-768]  › 没有横向溢出
  ok  8 [tablet-768]  › 窄屏：汉堡可达，抽屉里有创作入口
  ok  9 [tablet-768]  › 桌面：顶栏按钮齐全且命中区达标
  ok 10 [desktop-1440] › 没有横向溢出
  ok 11 [desktop-1440] › 窄屏：汉堡可达，抽屉里有创作入口
  ok 12 [desktop-1440] › 桌面：顶栏按钮齐全且命中区达标

  12 passed (33.3s)
```

断言覆盖：横向溢出；≤1023px 汉堡可见且命中区 ≥36px；点击后 `.left-panel` 带上 `open` 类；抽屉 y 坐标 ≥ 顶栏底边（顶栏不被遮）；抽屉内含「生成分镜脚本」「正向生成」；≤767px 底部 CTA 可见、>767px 隐藏；≥1280px 汉堡隐藏、左栏常显。

运行方式（先确保后端在 8000 端口）：

```powershell
cd E:\hks-AIGC-video\frontend
npm run test:e2e
```

## 5. 移动导航行为

- **≤1023px**：`.nav-toggle` 显示；`.left-panel` 变 `position:fixed; top:66px; left:0; bottom:0; width:min(86vw,330px)`，默认 `translateX(-102%)`，`.open` 时 `transform:none`。
- **遮罩**：`.drawer-backdrop` 从顶栏下方铺满（`top:66px`），`z-index:70`，层级低于抽屉（80），点击关闭。
- **≥1024px**：抽屉、遮罩、汉堡全部隐藏，左栏回到 grid 静态布局，顶栏模型选择器回归原位。
- **≤767px**：顶栏右侧的模型选择器移入抽屉（`.drawer-select`），项目名收窄到 78px，导出/素材按钮变图标按钮，用户名隐藏；底部出现 `position:fixed` 主 CTA「打开创作面板」，画布底部留 84px 避免遮挡。

## 6. 已知缺口与待决事项

1. **字体（需要你拍板）**：`style.css` 里原有 `@import` Google Fonts（DM Sans / DM Mono / Noto Sans SC）。实测**浏览器仍能加载**该字体（PowerShell 直连失败会误导判断）；一旦移除，桌面端像素差达 **11–16%**。因此本次已**回退**该移除，保持与 HEAD 一致。
   - 现状风险：魔搭在国内访问 fonts.googleapis.com 常不可达 → 首屏会等待字体请求直到超时。
   - 三个选项：① 保持现状（零风险，但有首屏等待）；② 自托管 DM Sans / DM Mono（拉丁字体，体积小；中文仍走系统字体）；③ 换成国内镜像（如 `fonts.loli.net`）。**②最推荐**，但需你确认可接受「中文改用系统字体」。
2. **触控设备规则无法无头验证**：无头 Edge 报告 `hover:none=false`、`pointer:coarse=false`，因此 `.character-actions` / `.scene-actions` / `.chip-actions` 常显规则只能靠真机确认。
3. **真机未测**：iOS Safari / Android Chrome 打开魔搭 HTTPS 地址（含横屏、键盘弹起、创空间内嵌）。Playwright 已用 `hasTouch` 模拟触摸视口，但**不能替代真机的 `pointer:coarse` / `hover:none` 判定**。
4. **抽屉可访问性**：尚未给抽屉加焦点陷阱与 `Esc` 关闭（移动端影响小，桌面端不涉及）。
5. **推送与部署**：代码改动尚未提交，也尚未推送到魔搭创空间（需要你的账号与分支操作，见 `DEPLOY-modelscope.md` §2）。

## 7. 如何复跑验证

所有脚本在 `docs/_build/`，均为纯 ASCII（PowerShell 5.1 读取中文注释会解析失败）。

| 脚本 | 作用 |
|---|---|
| `shoot.ps1` | 按视口矩阵出图到 `shots/` |
| `overflow-check.ps1` | 10 视口横向溢出验收 |
| `regress.ps1` | HEAD vs 改动后的桌面像素回归（自动备份/还原） |
| `diffbox.ps1` / `diffmap.ps1` | 差异包围盒与热力图 |
| `styleprobe.ps1` | 导出计算样式与元素矩形（定位像素差用） |
| `measure.ps1` | 顶栏逐元素宽度测量 |
| `mint_session.py` | 造预览会话（cookie + sha256 token） |

前置：后端需在 `127.0.0.1:8000` 运行（同时托管 `frontend/dist` 与 `/api`）：

```powershell
cd E:\hks-AIGC-video\backend
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

## 8. 环境备注（沙箱权限）

`frontend` 与 `backend` 目录缺少 DSH 沙箱写入授权项（`S-1-4-*`），因此本仓库内所有写文件/构建/起服务都需要以「完全权限」执行；`docs`、仓库根、`backend/recut.db` 所在层不受影响。这是这台机器的权限配置问题，与代码无关。
