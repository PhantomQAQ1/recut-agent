# 分镜工作台 ↔ 关系画布 联动方案

> 参考产品：LibTV（无限画布 + 文本/图片/视频/音频/脚本节点，脚本节点勾选分镜后批量生成，结果作为节点落回画布）、Updream（剧本一键转分镜故事板 + 工作流复用）。
> 共同模式：**一个镜头 = 画布上一张卡片**，列表与画布双向定位，卡片携带缩略图与镜号。

## 一、目标

1. 分镜工作台的每个镜头，在画布中始终有且只有一张对应卡片（视觉对等，不只是文字标题）。
2. 两边的选中态、定位、删除、排序保持同步，刷新/切换项目后不丢。
3. 画布仍然可以放首帧/尾帧/关键帧/参考图/人物三视图等自由节点，不被分镜节点挤掉。

## 二、实现步骤

### P0 数据与投影（本次）
- 新增 `lib/canvasSync.ts`：
  - `shotNodeId(shotId)` → `shot-<id>`，作为唯一映射键。
  - `syncShotNodes(model, shots)`：剔除已删除镜头的节点；为缺少卡片的镜头补节点；清理悬空边。
  - `arrangeShotNodes(model, shots)`：按分镜顺序重排为 4 列网格，供「按分镜顺序重排」使用。
- `App.vue` 的 `canvasModel` 改为调用 `syncShotNodes`，位置仍持久化在 `canvasDoc`，重排不改变节点 id。

### P0 画布卡片内容对等
- `RelationCanvas` 新增可选 props：`shots`、`activeShotId`、`focus`。
- shot 节点渲染为富卡片：参考首帧缩略图（`/api/v1/uploads/{reference_image_id}`）或调色板占位 + 「待补首帧」；底部叠加 `SHOT 0N`、镜头标题、时长/景别/镜头；角标显示镜号。
- 非 shot 节点保持原有图片/空态渲染，完全兼容独立使用。

### P0 双向定位与选中同步
- 分镜卡片新增「在画布中定位」按钮：切到画布、居中该节点、短暂脉冲高亮。
- 画布点击 shot 节点 → 同步 `activeShotIndex`；双击节点 / 检查器「打开分镜」→ 回到工作台并滚动到该卡片。
- 画布工具条新增「回到分镜工作台」。
- 切换画布时若已有选中镜头，默认聚焦该镜头对应的卡片。

### P1 顺序与视图
- 按分镜顺序绘制虚线连接器（独立 `<svg class="sequence-edges">`，不污染 `.edges` 的连线计数与交互）。
- 工具条新增「只看分镜」开关，过滤掉非分镜节点。
- 工具条新增「按分镜顺序重排」，镜头卡片按当前脚本顺序落位。

### P2 后续可扩展（本次不做）
- 节点内直接生成/重生成首帧、版本分支。
- 分镜卡片按幕/场分组为画布分组节点。
- 画布内嵌分镜时间轴（播放预览）。

## 三、兼容与验证

- 保留 DOM 契约：shot 节点仍含「第 N 镜」文本；节点宽 200、高 150、端口 top 103px；端口 aria `「第 N 镜 输出端口」`；`.edges` 只放用户关系连线。
- 独立挂载（无 `shots` prop）时仍用 `node.image` 渲染，测试可继续拖拽。
- 验证：
  - `npx playwright test tests/relation-canvas.spec.ts tests/relation-app-integration.spec.ts --project=desktop-1440`
  - `npm run build`（vue-tsc 类型检查）

## 四、验收清单（已实现）

- [x] 新增/删除/重排镜头后，画布卡片数量与顺序一致（`syncShotNodes` + `arrangeShotNodes`，节点 id 固定为 `shot-<id>`）。
- [x] 分镜卡「在画布中定位」能切视图并居中高亮（带脉冲动画；重复定位通过 `focus.nonce` 触发）。
- [x] 画布点击 shot 卡片同步工作台选中；双击卡片或检查器「打开分镜」回到工作台并滚动到对应卡片。
- [x] 刷新后卡片位置、连线、视口保持；删除镜头时同步清理节点与悬空边，并校正共享选中索引。
- [x] 只看分镜 / 按顺序重排可用，且不影响首帧、参考图、人物三视图等自由节点。
- [x] 现有画布与集成测试全部通过：`relation-canvas.spec.ts` 5 项、`relation-app-integration.spec.ts` 1 项；`vue-tsc --noEmit` 通过；`vite build` 通过。

## 五、实现落点

- `frontend/src/lib/canvasSync.ts`：`shotNodeId` / `syncShotNodes` / `arrangeShotNodes` / `findShotNode`。
- `frontend/src/lib/relationCanvas.ts`：新增 `RelationFocusRequest { shotId, nonce }`。
- `frontend/src/App.vue`：`canvasModel` 走投影；新增 `canvasFocus`、`locateShotInCanvas`、`onCanvasActivate`、`backToBoard`；切到画布自动聚焦当前镜头；删除镜头校正 `activeShotIndex`。
- `frontend/src/components/RelationCanvas.vue`：`shots`/`activeShotId`/`focus` props；富分镜卡片（首帧缩略图或调色板占位、`SHOT 0N`、标题、时长/景别/镜头、「待补首帧」角标）；`sequence-edges` 顺序虚线；「只看分镜」「按分镜顺序重排」「回到分镜工作台」；`activate-shot`/`back-to-board` 事件。
- `frontend/src/components/ShotBoard.vue` / `ShotCard.vue`：`active` 高亮、`locate` 事件、「在画布中定位」按钮。
- `frontend/src/style.css`：`.shot-card.active` 与 `.shot-locate` 样式。

## 六、后续可扩展（未做）

- 节点内直接生成/重生成首帧、版本分支。
- 按幕/场分组的画布分组节点。
- 画布内嵌分镜时间轴（播放预览）。
- 镜头卡片拖拽排序直接回写工作台顺序（目前工作台排序仍是唯一来源）。
