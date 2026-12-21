"""ReCut Agent API。

路由层只负责 HTTP 语义：参数校验、状态码映射、临时资源清理。
业务逻辑在 storyboard.py / vision.py，认证在 auth.py，持久化在 repositories.py。

启动顺序：lifespan 里先建表，再对外服务。
"""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

import assets
import character_references
import auth
import audit
import continuity
import data_port
import db
import deps
import exports
import negative_prompt
import overseas_export
import visual_semantic_check
import forward_adapter
import media
import anchor_kit
import prompt_builder
import prompt_lint
import projects
import repair
import repositories
import reverse_mcp
import security
import storyboard
import uploads
import vision
from config import settings
from deps import require_user
from errors import (
    AccountDisabled,
    AccountLocked,
    AppError,
    AuthenticationRequired,
    ConflictError,
    InvalidCredentials,
    MissingConfigError,
    UpstreamError,
    UploadRejected,
    ValidationRejected,
)
from schemas import (
    AuditIssueOut,
    AuditRequest,
    AuditResponse,
    CharacterRef,
    ContinuityRequest,
    ContinuityResponse,
    ExpandShotRequest,
    ExpandShotResponse,
    GenerateRequest,
    GenerateResponse,
    LintRequest,
    LintResponse,
    LintShotResult,
    LintSummary,
    PlanResponse,
    PlatformFillRequest,
    PlatformFillResponse,
    PlatformVariant,
    QualitySummary,
    RefineRequest,
    RefineResponse,
    RepairApplied,
    RepairRequest,
    RepairResponse,
)

logging.basicConfig(level=logging.INFO, format="%(levelname)s [%(name)s] %(message)s")
logger = logging.getLogger("recut")

# 这些前缀必须先鉴权再读请求体：否则匿名请求也能把 50MB 素材传完才被拒绝。
PROTECTED_PREFIXES = (
    "/api/v1/storyboard",
    "/api/v1/projects",
    "/api/v1/characters",
    "/api/v1/tags",
    "/api/v1/uploads",
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init_db()
    character_references.init_db()
    logger.info("数据库就绪：%s", db.database_path())
    _bootstrap_admin()
    logger.info(
        "ReCut Agent API 启动 | LLM: %s (%s) | Vision: %s (%s)",
        "已配置" if settings.llm_ready else "未配置",
        settings.llm_model,
        "已配置" if settings.vision_ready else "未配置",
        settings.vision_model,
    )
    if not settings.llm_ready:
        logger.warning(
            "未检测到 LLM_API_KEY：正向生成会退化为固定演示数据，逆向解析返回 503"
        )
    yield


def _bootstrap_admin() -> None:
    """部署环境没有终端，用环境变量创建第一个管理员。

    只在库里**一个用户都没有**时生效，且账号密码必须由部署者显式提供，
    所以不会在本地误建账号。密码比较敏感，登录后应立刻在界面里改掉。
    """
    email = (os.getenv("AUTH_BOOTSTRAP_EMAIL") or "").strip()
    password = (os.getenv("AUTH_BOOTSTRAP_PASSWORD") or "").strip()
    already_has_users = bool(repositories.list_users())

    if not email or not password:
        if not already_has_users:
            # 这条最容易踩：没配变量 → 库里没有任何账号 → 登录永远报"邮箱或密码不正确"
            logger.warning(
                "库里还没有任何账号，且未设置 AUTH_BOOTSTRAP_EMAIL / AUTH_BOOTSTRAP_PASSWORD："
                "当前没有任何账号可以登录"
            )
        return
    if already_has_users:
        return

    problem = security.password_problem(password)
    if problem:
        logger.error(
            "AUTH_BOOTSTRAP_PASSWORD 不合规，已跳过初始管理员创建（%s）；"
            "当前没有任何账号可以登录，请修正后重启",
            problem,
        )
        return

    try:
        repositories.create_initial_or_registered_user(
            email=email,
            password_hash=security.hash_password(password),
            display_name=(os.getenv("AUTH_BOOTSTRAP_NAME") or "管理员").strip(),
            setup=True,
        )
    except ConflictError:
        # Another worker or /setup initialized the database first.
        logger.info("系统已由其他请求或进程初始化")
        return
    logger.info("已创建初始管理员 %s，请登录后立即修改密码", email)


app = FastAPI(
    title="ReCut Agent API",
    description="AIGC video storyboard and prompt workspace API",
    version="0.3.0",
    lifespan=lifespan,
)


@app.middleware("http")
async def auth_gate(request: Request, call_next):
    """在解析请求体之前拦掉未登录请求。

    FastAPI 会先读 body 再解依赖，所以上传接口靠依赖做鉴权会让匿名用户
    把整个文件传完才收到 401。这里提前挡一道，依赖层的校验仍然保留。
    """
    if request.method != "OPTIONS" and request.url.path.startswith(PROTECTED_PREFIXES):
        user = await run_in_threadpool(deps.current_user, request)
        if user is None:
            return JSONResponse(status_code=401, content={"detail": "请先登录"})
    return await call_next(request)


# CORS 最后添加 → 位于中间件栈最外层，401 响应也会带上跨域头。
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.allowed_origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(projects.router)
app.include_router(assets.router)
app.include_router(character_references.router)
app.include_router(uploads.router)
app.include_router(exports.router)
app.include_router(overseas_export.router)
app.include_router(visual_semantic_check.router)
app.include_router(data_port.router)


def _http_error(exc: AppError) -> HTTPException:
    """把业务异常映射成明确的状态码，前端据此给出可读提示。"""
    if isinstance(exc, (AuthenticationRequired, InvalidCredentials)):
        status = 401
    elif isinstance(exc, AccountLocked):
        status = 423
    elif isinstance(exc, AccountDisabled):
        status = 403
    elif isinstance(exc, ConflictError):
        status = 409
    elif isinstance(exc, (UploadRejected, ValidationRejected)):
        status = 422
    elif isinstance(exc, MissingConfigError):
        status = 503
    elif isinstance(exc, UpstreamError):
        status = 502
    else:
        status = 500
    return HTTPException(status_code=status, detail=str(exc))


@app.exception_handler(AppError)
async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    """依赖里抛出的异常（如 require_user）也要走同一套映射。

    带结构化信息的错误（标签被引用、版本冲突）会额外合并 payload，
    前端据此弹出"被谁引用"或"已被其他窗口修改"。
    """
    error = _http_error(exc)
    content: dict[str, object] = {"detail": error.detail}
    extra = exc.payload()
    if extra:
        content.update(extra)
    return JSONResponse(status_code=error.status_code, content=content)


@app.get("/api/health")
async def health() -> dict[str, object]:
    return {
        "status": "ok",
        "service": "recut-agent",
        "llm": "configured" if settings.llm_ready else "missing-key",
        "vision": "configured" if settings.vision_ready else "missing-key",
        "auth": "cookie-session",
    }


@app.get("/api/bootstrap", include_in_schema=False)
async def bootstrap_status() -> dict[str, object]:
    """部署自检：库里有没有账号、数据落在哪个路径。

    只暴露数量、路径和布尔值，不含任何凭据。
    persistent 表示路径位于 ModelScope 持久卷目录；其他平台需按其卷路径配置。
    """
    users = repositories.list_users()
    db_path = str(Path(db.database_path()).resolve())
    upload_dir = str(Path(settings.upload_dir).resolve())
    persistent_root = Path("/mnt/workspace").resolve()

    def is_under_persistent_root(value: str) -> bool:
        try:
            Path(value).relative_to(persistent_root)
            return True
        except ValueError:
            return False

    persistent = is_under_persistent_root(db_path) and is_under_persistent_root(upload_dir)
    return {
        "users": len(users),
        "bootstrap_configured": bool(
            (os.getenv("AUTH_BOOTSTRAP_EMAIL") or "").strip()
            and (os.getenv("AUTH_BOOTSTRAP_PASSWORD") or "").strip()
        ),
        "db_path": db_path,
        "upload_dir": upload_dir,
        "persistent": persistent,
        "hint": (
            "持久化已生效：数据在 /mnt/workspace 下，重启不丢"
            if persistent
            else "持久化未生效：db_path/upload_dir 不在 /mnt/workspace，重启会清空数据"
        ),
    }


@app.post("/api/v1/storyboard/generate", response_model=GenerateResponse)
async def generate_storyboard(
    request: GenerateRequest, user=Depends(require_user)
) -> GenerateResponse:
    """创意 → 分镜脚本。"""
    try:
        plan, demo = await forward_adapter.agent_plan(request)
        shots = [
            negative_prompt.attach(item.agent_shot)
            for item in plan.shots
            if item.agent_shot is not None
        ]
    except AppError as exc:
        logger.warning("生成分镜失败（user=%s）：%s", user.id, exc)
        raise _http_error(exc) from exc
    logger.info("生成分镜成功：user=%s, %d 个镜头", user.id, len(shots))
    return GenerateResponse(shots=shots, source="demo" if demo else "llm", warning="演示数据：固定示例，未调用模型" if demo else None)


@app.post("/api/v1/storyboard/reverse", response_model=GenerateResponse)
async def reverse_storyboard(
    file: UploadFile = File(..., description="视频或图片素材"),
    model: Literal["即梦 Jimeng", "可灵 Kling", "Runway Gen-3"] = Form("即梦 Jimeng"),
    anchors: str = Form("", description="逗号分隔的角色一致性锚点"),
    user=Depends(require_user),
) -> GenerateResponse:
    """视频 / 图片 → 分镜脚本（关键帧理解 + 视听语言反推）。

    `REVERSE_ENGINE=mcp` 时优先走 reverse-storyboard-mcp：本地先按硬切分镜，
    再逐镜做证据式视觉分析；否则沿用原有的单次多帧分析。
    """
    anchor_list = [item.strip() for item in anchors.replace("，", ",").split(",") if item.strip()]
    saved: media.SavedUpload | None = None
    engine = "builtin"
    try:
        saved = await media.save_upload(file)
        if saved.is_video and reverse_mcp.enabled():
            available, missing = reverse_mcp.availability()
            if available:
                engine = "mcp"
            else:
                logger.warning("逆向 Agent 不可用（缺少 %s），回退到内置解析", "、".join(missing))
        if engine == "mcp":
            shots = await reverse_mcp.analyze_video(saved.path, anchors=anchor_list)
        else:
            duration = media.probe_duration(media.ffmpeg_exe(), saved.path) if saved.is_video else None
            frames = media.extract_keyframes(saved)
            context = media.describe_frames(len(frames), duration)
            shots = await vision.analyze_frames(frames, anchor_list, model, context=context)
    except AppError as exc:
        logger.warning("解析素材失败（user=%s）：%s", user.id, exc)
        raise _http_error(exc) from exc
    finally:
        if saved is not None:
            saved.cleanup()
    logger.info("解析素材成功：user=%s, %d 个镜头, engine=%s", user.id, len(shots), engine)
    return GenerateResponse(shots=shots)


def _audit_payload(data: dict) -> AuditResponse:
    """把 audit.AuditReport.to_dict() 的结果转成响应模型。"""

    return AuditResponse(
        score=int(data.get("score", 100)),
        blocked=bool(data.get("blocked", False)),
        errors=int(data.get("errors", 0)),
        warnings=int(data.get("warnings", 0)),
        infos=int(data.get("infos", 0)),
        issues=[AuditIssueOut(**item) for item in data.get("issues", [])],
        severity_labels=audit.SEVERITY_LABELS,
        fix_labels=audit.FIX_LABELS,
    )


def _quality_summary(report: audit.AuditReport) -> QualitySummary:
    payload = _audit_payload(report.to_dict())
    return QualitySummary(
        score=payload.score,
        blocked=payload.blocked,
        errors=payload.errors,
        warnings=payload.warnings,
        infos=payload.infos,
        issues=payload.issues,
    )


@app.post("/api/v1/storyboard/plan", response_model=PlanResponse)
async def plan_storyboard(
    request: GenerateRequest, user=Depends(require_user)
) -> PlanResponse:
    """B4 阶段一：只生成镜头计划（不含提示词）。"""
    try:
        plan, _ = await forward_adapter.agent_plan(request)
    except AppError as exc:
        logger.warning("生成镜头计划失败（user=%s）：%s", user.id, exc)
        raise _http_error(exc) from exc
    quality = audit.audit_plan(plan, platform=request.model)
    logger.info(
        "镜头计划成功：user=%s, %d 镜 / %ds，体检 %d 分（%d error）",
        user.id,
        len(plan.shots),
        plan.total_seconds,
        quality.score,
        quality.count("error"),
    )
    return PlanResponse(plan=plan, quality=_quality_summary(quality))


@app.post("/api/v1/storyboard/shot", response_model=ExpandShotResponse)
async def expand_storyboard_shot(
    payload: ExpandShotRequest, user=Depends(require_user)
) -> ExpandShotResponse:
    """B4 阶段二：把计划中的某一镜展开成完整分镜（前端并发调用）。

    原始计划快照一致时复用卡片；修改过或缺少快照时重新展开，
    不将可能冲突的旧提示词拼进新文案。
    """
    try:
        selected = next((item for item in payload.plan.shots if item.index == payload.index), None)
        if selected is None:
            raise ValidationRejected(f"镜头计划中不存在第 {payload.index} 镜")
        anchors = anchor_kit.anchor_tokens(
            anchor_kit.resolve(
                payload.character_anchors, payload.anchors, payload.character_ids
            )
        )
        original = selected.agent_shot
        fields = ("duration", "scale", "lens", "move", "purpose")
        if original and selected.original_plan:
            changed = any(getattr(selected, field) != getattr(selected.original_plan, field) for field in fields)
        elif original:
            # 老卡片没有 purpose 快照，不能从 description 推断是否编辑过。
            changed = True
        else:
            changed = True
        if original and not changed:
            shot = prompt_builder.apply(original.model_copy(update={"id": selected.index}),
                                        anchors=anchors, style=payload.style, platform=payload.model)
        else:
            if original and not settings.llm_ready:
                raise ValidationRejected("计划已修改或旧计划缺少原始快照，请配置模型后重新展开；原卡片仍保存在计划中。")
            shot = await storyboard.expand_shot(payload)
            shot = shot.model_copy(update={"id": selected.index, "duration": selected.duration,
                                           "scale": selected.scale, "lens": selected.lens,
                                           "move": selected.move, "platform_prompts": {}, "platform_source": ""})
            shot = prompt_builder.apply(shot, anchors=anchors, style=payload.style, platform=payload.model)
        # 负向词由后端按这一镜的事实拼，模型与前端都不参与，避免跨镜漂移。
        shot = negative_prompt.attach(
            shot,
            has_characters=bool(shot.character_ids or payload.character_ids),
        )
    except AppError as exc:
        logger.warning("展开第 %s 镜失败（user=%s）：%s", payload.index, user.id, exc)
        raise _http_error(exc) from exc
    return ExpandShotResponse(shot=shot)


@app.post("/api/v1/storyboard/platforms", response_model=PlatformFillResponse)
async def fill_platform_prompts(
    payload: PlatformFillRequest, user=Depends(require_user)
) -> PlatformFillResponse:
    """G2：后台把当前平台以外的平台版补齐（前端异步调用，失败不阻断）。

    输入是已经拼好的标准提示词，不是原始卡片——前端手里只有成品文案。
    每家平台的输出都会再补一遍固定外观锚点并按该平台上限裁剪。
    """
    from forward_agent.agent import SUPPORTED_PLATFORMS

    wanted = [item for item in payload.platforms if item in SUPPORTED_PLATFORMS]
    if not wanted:
        return PlatformFillResponse(warning="没有需要补的平台")
    if not settings.llm_ready:
        return PlatformFillResponse(warning="未配置模型，平台版未生成")

    items = [
        {
            "index": index,
            "duration": int(shot.duration[:2] or 4),
            "shot_size": shot.scale,
            "camera_move": shot.move,
            "subject": shot.title,
            "action": shot.description,
            "prompt": shot.prompt,
        }
        for index, shot in enumerate(payload.shots, start=1)
    ]

    try:
        result = await forward_adapter.build_agent().adapt_platforms(items, wanted)
    except Exception as exc:  # 后台补失败只记日志，绝不影响主流程
        logger.warning("平台版补齐失败（user=%s）：%s", user.id, exc)
        return PlatformFillResponse(warning=f"平台版生成失败：{exc}")

    variants: list[PlatformVariant] = []
    for index, shot in enumerate(payload.shots, start=1):
        raw = result.get(index) or {}
        if not raw:
            continue
        tokens = anchor_kit.anchor_tokens(
            anchor_kit.resolve(
                payload.character_anchors, payload.anchors, shot.character_ids
            )
        )
        finished = {
            key: prompt_builder.finish_variant(
                text, anchors=tokens, platform=key
            )
            for key, text in raw.items()
        }
        finished = {key: text for key, text in finished.items() if text}
        if finished:
            variants.append(
                PlatformVariant(
                    shot_id=shot.id,
                    platform_prompts=finished,
                    source=shot.prompt,
                )
            )

    logger.info(
        "平台版补齐完成：user=%s, %d 镜, 平台=%s", user.id, len(variants), wanted
    )
    return PlatformFillResponse(variants=variants)


@app.post("/api/v1/storyboard/lint", response_model=LintResponse)
async def lint_storyboard(
    payload: LintRequest, user=Depends(require_user)
) -> LintResponse:
    """G3：结构体检——告诉前端每张卡缺哪一段。

    纯规则计算，不调用模型，所以前端可以在每次保存后顺手跑一次。
    """
    results = []
    for shot in payload.shots:
        tokens = anchor_kit.anchor_tokens(
            anchor_kit.resolve(
                payload.character_anchors, payload.anchors, shot.character_ids
            )
        )
        results.append(prompt_lint.lint_shot(shot, anchors=tokens, platform=payload.platform))

    return LintResponse(
        shots=[LintShotResult(**item) for item in results],
        summary=LintSummary(**prompt_lint.summarize(results)),
        labels=prompt_lint.SEGMENT_LABELS,
    )


@app.post("/api/v1/storyboard/refine", response_model=RefineResponse)
async def refine_storyboard_shot(
    payload: RefineRequest, user=Depends(require_user)
) -> RefineResponse:
    """B1：按指令改写单镜，返回候选（不落库，由前端确认后写回）。"""
    try:
        shot = await storyboard.refine_shot(payload)
    except AppError as exc:
        logger.warning("镜头微调失败（user=%s）：%s", user.id, exc)
        raise _http_error(exc) from exc
    return RefineResponse(shot=shot)


# --------------------------------------------------------------------------- #
# H1–H4：体检 / 规则表 / 连续性账本 / 自动修复
# --------------------------------------------------------------------------- #


@app.post("/api/v1/storyboard/audit", response_model=AuditResponse)
async def audit_storyboard(payload: AuditRequest, user=Depends(require_user)) -> AuditResponse:
    """H2：整片体检。纯规则，不调模型，前端可以随每次保存跑一次。

    与 /lint 的分工：/lint 回答「这张卡缺哪一段」，/audit 回答「这条片子会崩在哪」。
    两者共用 prompt_lint，所以段名和标签不会打架。
    """

    def anchors_for(shot) -> list[str]:
        return anchor_kit.anchor_tokens(
            anchor_kit.resolve(payload.character_anchors, payload.anchors, shot.character_ids)
        )

    report = audit.audit_shots(payload.shots, anchors_for=anchors_for, platform=payload.platform)
    logger.info(
        "分镜体检：user=%s, %d 镜, %d 分, %d error",
        user.id,
        len(payload.shots),
        report.score,
        report.count("error"),
    )
    return _audit_payload(report.to_dict())


@app.get("/api/v1/storyboard/rules")
def storyboard_rules(user=Depends(require_user)) -> dict:
    """H3：规则清单。前端用它渲染「这条为什么算问题」的说明，避免两端各写一份文案。"""

    return {
        "status": "ok",
        "rules": audit.rule_index(),
        "severity_labels": audit.SEVERITY_LABELS,
        "fix_labels": audit.FIX_LABELS,
    }


@app.post("/api/v1/storyboard/continuity", response_model=ContinuityResponse)
async def continuity_storyboard(
    payload: ContinuityRequest, user=Depends(require_user)
) -> ContinuityResponse:
    """H4：跨镜连续性账本。由当前故事板派生，不落库（跟着 storyboard JSON 一起存）。"""

    characters = {item.id: item.name for item in payload.characters if item.name.strip()}
    ledger = continuity.build(payload.shots, characters=characters)
    return ContinuityResponse(
        schema_version=continuity.LEDGER_SCHEMA,
        ledger=ledger,
        markdown=continuity.markdown(ledger),
    )


@app.post("/api/v1/storyboard/repair", response_model=RepairResponse)
async def repair_storyboard(payload: RepairRequest, user=Depends(require_user)) -> RepairResponse:
    """H1：一键修复。先确定性补齐，再把补不动的交给定向重写。"""

    try:
        outcome = await repair.repair(payload)
    except AppError as exc:
        logger.warning("分镜修复失败（user=%s）：%s", user.id, exc)
        raise _http_error(exc) from exc

    logger.info(
        "分镜修复完成：user=%s, %d 镜, mode=%s, llm=%d, %d→%d 分",
        user.id,
        len(outcome.shots),
        outcome.mode,
        outcome.llm_calls,
        outcome.before.get("score"),
        outcome.after.get("score"),
    )
    return RepairResponse(
        shots=outcome.shots,
        before=_audit_payload(outcome.before),
        after=_audit_payload(outcome.after),
        rounds=outcome.rounds,
        llm_calls=outcome.llm_calls,
        mode=outcome.mode,
        applied=[RepairApplied(**item) for item in outcome.applied],
        note=outcome.note,
    )


# --------------------------------------------------------------------------- #
# 生产环境：同一个容器同时提供前端静态文件
# --------------------------------------------------------------------------- #
# 必须挂载在根路径，前端才能和 /api 同源——登录 cookie 才不需要跨站配置。
# 放在所有路由之后注册，Starlette 按注册顺序匹配，不会遮蔽 /api 接口。
# 本地开发时 frontend/dist 通常不存在（或已过期），此段自动跳过，开发流程不变。
_FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"

if (_FRONTEND_DIST / "index.html").is_file():
    app.mount("/", StaticFiles(directory=str(_FRONTEND_DIST), html=True), name="frontend")
    logger.info("已挂载前端静态目录：%s", _FRONTEND_DIST)
else:
    logger.warning("未找到 frontend/dist：根路径不提供页面，只提供 /api")

    @app.get("/", include_in_schema=False)
    def _root_without_frontend() -> dict[str, str]:
        """没有前端产物时给一句人话，而不是让访问者看到一个裸的 404。"""
        return {
            "service": "recut-agent",
            "detail": "前端产物未找到（frontend/dist/index.html），当前仅提供 API",
            "health": "/api/health",
        }
