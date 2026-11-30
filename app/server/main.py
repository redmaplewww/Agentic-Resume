"""履问 · Agentic Resume 服务端。

访客（HR）：GET /api/agents/{slug}、POST /api/agents/{slug}/chat（SSE）、POST /api/agents/{slug}/leads
主人（求职者）：/api/studio/...，默认只允许本机访问；配置了 PUBLIC_BASE_URL 后必须带 X-Studio-Token。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import threading
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from . import config, resume, resume_coach, resume_extract
from .agents import Agent, Registry
from .db import Database
from .extract import extract_resume
from .files import extract_text
from .kb.store import SUPPORTED
from .kb.tokenizer import ensure_ready
from .llm import LLM, LLMError
from .pdf import PDFError, render_pdf
from .runtime.evidence import kb_evidence_list
from .runtime.guard import RateLimiter, sanitize_document
from .runtime.service import ChatService

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("luwen")

config.DATA_DIR.mkdir(parents=True, exist_ok=True)
config.AGENTS_DIR.mkdir(parents=True, exist_ok=True)

registry = Registry(config.AGENTS_DIR)
db = Database(config.DB_PATH)
llm = LLM(config.LLM_API_KEY, config.LLM_BASE_URL, config.LLM_MODEL)
chat = ChatService(registry, db, llm)
limiter = RateLimiter()

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")


@asynccontextmanager
async def lifespan(_: FastAPI):
    await asyncio.to_thread(ensure_ready)
    agents = registry.list()
    log.info("启动：%d 位候选人，模型 %s，AI %s", len(agents), llm.model or "-", "已配置" if llm.available else "未配置")
    yield


app = FastAPI(title="履问 · Agentic Resume", lifespan=lifespan, docs_url="/api/docs")


@app.middleware("http")
async def _no_stale_static(request: Request, call_next):
    resp = await call_next(request)
    if request.url.path.startswith("/static/"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


def require_owner(request: Request) -> None:
    """本机直接访问可以进；一旦配置了对外地址（说明已部署到公网），必须带口令。"""
    host = request.client.host if request.client else ""
    loopback = host in ("127.0.0.1", "::1", "localhost")
    if loopback and not config.PUBLIC_BASE_URL:
        return
    token = request.headers.get("x-studio-token") or request.query_params.get("token") or ""
    if config.STUDIO_TOKEN and token == config.STUDIO_TOKEN:
        return
    raise HTTPException(403, "主人模式只允许在本机打开，或带上正确的访问口令")


# ============================================================ 访客
class ChatIn(BaseModel):
    session_id: str | None = None
    message: str = Field(min_length=1, max_length=config.QUESTION_MAX_CHARS)


class LeadIn(BaseModel):
    session_id: str | None = None
    name: str = ""
    contact: str = Field(min_length=2, max_length=120)
    note: str = Field(default="", max_length=500)


def _visitor_agent(slug: str) -> Agent:
    agent = registry.by_slug(slug)
    if agent is None:
        raise HTTPException(404, "没有找到这位候选人的分享页")
    return agent


@app.get("/api/health")
def health():
    return {"ok": True, "agents": len(registry.list()), "llm": llm.available, "model": llm.model}


@app.get("/api/templates")
def get_templates():
    """列出已注册的后端简历模板，供前端模板切换器扩展使用。"""
    return {"default": resume.DEFAULT_PDF_TEMPLATE, "templates": resume.list_pdf_templates()}


_pdf_cache: dict[tuple[str, str], bytes] = {}
_pdf_lock = threading.Lock()


def _agent_resume_info(agent: Agent, redact: bool = True) -> tuple:
    kb = registry.kb(agent.id)
    kb.ensure()
    resume_doc = next(
        (d for d in kb.docs if "简历" in d.title or "resume" in d.filename.lower() or d.filename.startswith("01-")),
        kb.docs[0] if kb.docs else None,
    )
    boundaries = agent.boundaries if redact else None
    raw_text = resume_doc.text if resume_doc else ""
    structured = resume.parse_markdown(raw_text, agent.card, boundaries)
    redacted = bool(redact and (agent.boundaries.get("contact") == "private" or agent.boundaries.get("salary") == "deflect"))
    return resume_doc, raw_text, structured, redacted, kb


PAGE_THEMES = [
    {"id": "transcript", "name": "访谈笔录 · 纸墨直角（默认）"},
    {"id": "paper", "name": "纸墨松影 · 暖宣松绿"},
    {"id": "tech", "name": "精密科技 · 深曜石工程橙"},
    {"id": "lumen", "name": "夜航 · 深蓝青绿"},
]
VALID_THEMES = {t["id"] for t in PAGE_THEMES}


@app.get("/api/agents/{slug}")
def public_profile(slug: str):
    agent = _visitor_agent(slug)
    if agent.status != "published" or agent.expired:
        reason = "expired" if agent.expired else agent.status
        return JSONResponse(status_code=410, content={"code": "unavailable", "reason": reason, "name": agent.name})
    _, _, structured, _, kb = _agent_resume_info(agent, redact=True)
    payload = agent.public(kb.stats())
    payload["resume"] = structured
    payload["evidence"] = kb_evidence_list(kb)
    payload["theme"] = str(agent.config.get("theme") or "transcript")
    payload["pdf_url"] = f"/api/agents/{agent.slug}/resume.pdf"
    return payload


def _public_resume_payload(agent: Agent, pdf_url: str) -> dict:
    resume_doc, raw_text, structured, redacted, kb = _agent_resume_info(agent, redact=True)
    content = sanitize_document(raw_text, agent.boundaries) if resume_doc else ""
    docs = [
        {"title": d.title, "is_resume": resume_doc is not None and d.id == resume_doc.id}
        for d in kb.docs
    ]
    return {
        "name": agent.name,
        "title": resume_doc.title if resume_doc else f"{agent.name} · 简历",
        "content": content,
        "resume": structured,
        "pdf_url": pdf_url,
        "docs": docs,
        "redacted": redacted,
    }


async def _agent_pdf_response(
    agent: Agent, redact: bool = True, download: bool = False, template: str | None = None
) -> Response:
    _, _, structured, redacted, _ = _agent_resume_info(agent, redact=redact)
    tpl_id = (template or "").strip() or str(agent.config.get("template") or resume.DEFAULT_PDF_TEMPLATE)
    html = resume.render_pdf_html(structured, redacted=redacted, template=tpl_id)
    digest = hashlib.sha256(html.encode("utf-8")).hexdigest()[:16]
    cache_key = (agent.id, digest)
    with _pdf_lock:
        pdf_bytes = _pdf_cache.get(cache_key)
    if pdf_bytes is None:
        try:
            pdf_bytes = await asyncio.to_thread(render_pdf, html)
        except PDFError as exc:
            raise HTTPException(503, str(exc))
        with _pdf_lock:
            if len(_pdf_cache) > 32:
                _pdf_cache.clear()
            _pdf_cache[cache_key] = pdf_bytes
    filename = f"{agent.name}-简历.pdf"
    disp = "attachment" if download else "inline"
    headers = {
        "Content-Disposition": f"{disp}; filename*=UTF-8''{quote(filename)}",
        "Cache-Control": "no-cache",
    }
    return Response(content=pdf_bytes, media_type="application/pdf", headers=headers)


@app.get("/api/agents/{slug}/resume")
def public_resume(slug: str):
    agent = _visitor_agent(slug)
    if agent.status != "published" or agent.expired:
        reason = "expired" if agent.expired else agent.status
        return JSONResponse(status_code=410, content={"code": "unavailable", "reason": reason, "name": agent.name})
    return _public_resume_payload(agent, f"/api/agents/{agent.slug}/resume.pdf")


@app.get("/api/agents/{slug}/resume.pdf")
async def public_resume_pdf(slug: str, download: int = 0, template: str | None = None):
    agent = _visitor_agent(slug)
    if agent.status != "published" or agent.expired:
        reason = "expired" if agent.expired else agent.status
        return JSONResponse(status_code=410, content={"code": "unavailable", "reason": reason, "name": agent.name})
    return await _agent_pdf_response(agent, redact=True, download=bool(download), template=template)


@app.get("/api/studio/agents/{agent_id}/resume")
def studio_resume(agent_id: str, _: None = Depends(require_owner)):
    agent = _studio_agent(agent_id)
    return _public_resume_payload(agent, f"/api/studio/agents/{agent.id}/resume.pdf")


@app.get("/api/studio/agents/{agent_id}/resume.pdf")
async def studio_resume_pdf(
    agent_id: str, redacted: int = 1, download: int = 0, template: str | None = None, _: None = Depends(require_owner)
):
    agent = _studio_agent(agent_id)
    return await _agent_pdf_response(agent, redact=bool(redacted), download=bool(download), template=template)


@app.post("/api/agents/{slug}/chat")
async def visitor_chat(slug: str, body: ChatIn, request: Request):
    agent = _visitor_agent(slug)
    if agent.status != "published" or agent.expired:
        raise HTTPException(410, "这条链接已失效")
    ip = request.client.host if request.client else "?"
    if not limiter.allow(f"ip:{ip}", config.IP_HOURLY_LIMIT, 3600):
        raise HTTPException(429, "提问太频繁了，休息一下再试")
    return await _sse(agent, body, "visitor")


@app.post("/api/agents/{slug}/leads")
def visitor_lead(slug: str, body: LeadIn, request: Request):
    agent = _visitor_agent(slug)
    ip = request.client.host if request.client else "?"
    if not limiter.allow(f"lead:{ip}", 20, 3600):
        raise HTTPException(429, "提交太频繁了")
    session = db.get_or_create_session(body.session_id, agent.id, "visitor")
    lead_id = db.add_lead(agent.id, session["id"], body.name, body.contact, body.note)
    return {"ok": True, "id": lead_id}


async def _sse(agent: Agent, body: ChatIn, channel: str) -> EventSourceResponse:
    queue: asyncio.Queue = asyncio.Queue()

    async def emit(event: str, data: dict) -> None:
        await queue.put((event, data))

    async def run() -> None:
        try:
            session = await asyncio.to_thread(db.get_or_create_session, body.session_id, agent.id, channel)
            sid = session["id"]
            if db.count_messages(sid, "user") >= config.SESSION_MAX_MESSAGES:
                raise LLMError("这次对话的提问次数已经用完了，可以留下联系方式继续聊。", "limit")
            await emit("meta", {"session_id": sid})
            result = await chat.turn(agent, sid, body.message, emit)
            await emit("meta", {"status": result["status"], "status_label": result["status_label"]})
            await emit("sources", {"items": result["sources"]})
            await emit("done", {"usage": result["usage"], "rounds": result["rounds"]})
        except LLMError as exc:
            await queue.put(("error", {"message": exc.message, "code": exc.code}))
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("对话处理失败")
            await queue.put(("error", {"message": "服务器处理这次提问时出了错，请再试一次。", "code": "server_error"}))
        finally:
            await queue.put(None)

    task = asyncio.create_task(run())

    async def gen():
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield {"event": item[0], "data": json.dumps(item[1], ensure_ascii=False)}
        finally:
            task.cancel()

    return EventSourceResponse(gen(), headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ============================================================ 主人模式
def _studio_agent(agent_id: str) -> Agent:
    agent = registry.get(agent_id)
    if agent is None:
        raise HTTPException(404, "没有找到这位候选人")
    return agent


def _base_url(request: Request) -> str:
    return config.PUBLIC_BASE_URL or str(request.base_url).rstrip("/")


def _share_url(request: Request, agent: Agent) -> str:
    return f"{_base_url(request)}/a/{agent.slug}"


def studio_payload(agent: Agent, request: Request) -> dict:
    _, _, structured, _, kb = _agent_resume_info(agent, redact=False)
    sources = []
    if agent.sources_dir.exists():
        for p in sorted(agent.sources_dir.iterdir()):
            if p.is_file() and p.suffix.lower() in SUPPORTED:
                sources.append({"filename": p.name, "content": p.read_text(encoding="utf-8", errors="replace")})
    return {
        "id": agent.id,
        "card": agent.card,
        "resume": structured,
        "evidence": kb_evidence_list(kb),
        "template": str(agent.config.get("template") or resume.DEFAULT_PDF_TEMPLATE),
        "templates": resume.list_pdf_templates(),
        "theme": str(agent.config.get("theme") or "transcript"),
        "themes": PAGE_THEMES,
        "pdf_url": f"/api/studio/agents/{agent.id}/resume.pdf",
        "voice": agent.voice,
        "boundaries": agent.boundaries,
        "suggested_questions": agent.suggested_questions,
        "share": {**agent.share, "slug": agent.slug, "status": agent.status, "expired": agent.expired},
        "share_url": _share_url(request, agent),
        "sources": sources,
        "outline": kb.outline(),
        "stats": kb.stats(),
    }


def _agent_summary(agent: Agent) -> dict:
    return {"id": agent.id, "name": agent.name, "title": agent.card.get("title", ""), "slug": agent.slug,
            "status": agent.status, "expired": agent.expired}


@app.get("/api/studio/agents")
def studio_list(request: Request, _: None = Depends(require_owner)):
    agents = registry.list()
    default = next((a.id for a in agents if a.status == "published"), agents[0].id if agents else None)
    return {
        "agents": [_agent_summary(a) for a in agents],
        "default": default,
        "llm": {"configured": llm.available, "model": llm.model, "base_url": config.LLM_BASE_URL},
        "public_base_url": config.PUBLIC_BASE_URL,
    }


class CreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=30)


@app.post("/api/studio/agents/create")
def studio_create_agent(body: CreateIn, request: Request, _: None = Depends(require_owner)):
    agent = registry.create(body.name)
    return studio_payload(agent, request)


@app.get("/api/studio/agents/{agent_id}")
def studio_get(agent_id: str, request: Request, _: None = Depends(require_owner)):
    return studio_payload(_studio_agent(agent_id), request)


class ConfigIn(BaseModel):
    card: dict | None = None
    voice: str | None = None
    boundaries: dict | None = None
    suggested_questions: list[str] | None = None
    share: dict | None = None
    template: str | None = None
    theme: str | None = None


@app.put("/api/studio/agents/{agent_id}")
def studio_save_config(agent_id: str, body: ConfigIn, request: Request, _: None = Depends(require_owner)):
    agent = _studio_agent(agent_id)
    patch = {k: v for k, v in body.model_dump(exclude_none=True).items()}
    if "voice" in patch and patch["voice"] not in ("first_person", "assistant"):
        raise HTTPException(400, "说话方式只能是第一人称或第三人称")
    share = patch.get("share")
    if share is not None:
        share = dict(share)
        slug = str(share.get("slug") or agent.slug).strip().lower()
        if not SLUG_RE.match(slug):
            raise HTTPException(400, "链接名只能用小写字母、数字和连字符，2–40 个字符")
        if any(a.slug == slug and a.id != agent.id for a in registry.list()):
            raise HTTPException(400, "这个链接名已被占用")
        status = share.get("status")
        if status not in ("draft", "published", "paused"):
            raise HTTPException(400, "分享状态不合法")
        expires = str(share.get("expires_at") or "").strip()
        if expires:
            try:
                date.fromisoformat(expires[:10])
            except ValueError:
                raise HTTPException(400, "有效期格式应为 YYYY-MM-DD")
        patch["share"] = {"slug": slug, "status": status, "expires_at": expires}
    if "suggested_questions" in patch:
        patch["suggested_questions"] = [q.strip() for q in patch["suggested_questions"] if isinstance(q, str) and q.strip()][:8]
    agent.update(patch)
    registry.ensure()
    return studio_payload(_studio_agent(agent_id), request)


class SourcesIn(BaseModel):
    sources: list[dict]


@app.put("/api/studio/agents/{agent_id}/sources")
def studio_save_sources(agent_id: str, body: SourcesIn, request: Request, _: None = Depends(require_owner)):
    agent = _studio_agent(agent_id)
    target = agent.sources_dir
    target.mkdir(parents=True, exist_ok=True)
    keep, names = [], set()
    for i, s in enumerate(body.sources):
        content = str(s.get("content") or "").strip()
        if not content:
            continue
        stem = Path(str(s.get("filename") or f"{i + 1:02d}-资料.md")).stem
        stem = re.sub(r"[\\/:*?\"<>|]+", "-", stem).strip() or f"{i + 1:02d}-资料"
        name = f"{stem}.md"
        if name in names:
            name = f"{stem}-{i + 1}.md"
        names.add(name)
        (target / name).write_text(content + "\n", encoding="utf-8")
        keep.append(name)
    for p in target.iterdir():
        if p.is_file() and p.suffix.lower() in SUPPORTED and p.name not in names:
            p.unlink()
    registry.kb(agent_id).reload()
    return studio_payload(_studio_agent(agent_id), request)


class ExtractIn(BaseModel):
    filename: str | None = None
    text: str | None = None


@app.post("/api/studio/agents/{agent_id}/extract")
async def studio_extract(agent_id: str, body: ExtractIn, _: None = Depends(require_owner)):
    agent = _studio_agent(agent_id)
    text = (body.text or "").strip()
    if not text:
        p = agent.sources_dir / body.filename if body.filename else None
        if p is None or not p.exists():
            files = sorted(agent.sources_dir.glob("*.md")) if agent.sources_dir.exists() else []
            p = files[0] if files else None
        if p is None:
            raise HTTPException(400, "还没有简历内容，先粘贴或上传简历")
        text = p.read_text(encoding="utf-8").strip()
    try:
        return await extract_resume(llm, text, agent.boundaries, fallback_name=agent.name)
    except LLMError as exc:
        raise HTTPException(503, exc.message)


@app.post("/api/studio/agents/{agent_id}/upload")
async def studio_upload(agent_id: str, file: UploadFile = File(...), _: None = Depends(require_owner)):
    _studio_agent(agent_id)
    data = await file.read()
    try:
        text = extract_text(file.filename or "", data)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"filename": Path(file.filename or "简历.md").stem + ".md", "text": text}


@app.post("/api/studio/agents/{agent_id}/chat")
async def studio_chat(agent_id: str, body: ChatIn, _: None = Depends(require_owner)):
    agent = _studio_agent(agent_id)
    return await _sse(agent, body, "studio")


@app.get("/api/studio/agents/{agent_id}/activity")
def studio_activity(agent_id: str, _: None = Depends(require_owner)):
    _studio_agent(agent_id)
    return db.activity(agent_id)


@app.delete("/api/studio/agents/{agent_id}")
def studio_delete(agent_id: str, _: None = Depends(require_owner)):
    """删除一位候选人：资料目录、索引和对话记录一起清掉，不可恢复。"""
    agent = _studio_agent(agent_id)
    import shutil

    shutil.rmtree(agent.dir, ignore_errors=True)
    registry.forget(agent_id)
    db.purge_agent(agent_id)
    return {"ok": True}


class GapIn(BaseModel):
    status: str


@app.post("/api/studio/agents/{agent_id}/gaps/{gap_id}")
def studio_gap_status(agent_id: str, gap_id: int, body: GapIn, _: None = Depends(require_owner)):
    _studio_agent(agent_id)
    if body.status not in ("open", "resolved", "ignored"):
        raise HTTPException(400, "状态不合法")
    db.set_gap_status(gap_id, body.status)
    return {"ok": True}


# ============================================================ 简历工坊
BUILD_DRAFT = config.DATA_DIR / "build-draft.json"
_build_lock = threading.Lock()


def _write_atomic(path: Path, text: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


class BuildDraftIn(BaseModel):
    draft: dict


@app.get("/api/build/draft")
def build_get_draft(_: None = Depends(require_owner)):
    if not BUILD_DRAFT.exists():
        return {"draft": resume.empty(), "saved_at": ""}
    try:
        raw = json.loads(BUILD_DRAFT.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"draft": resume.empty(), "saved_at": ""}
    return {"draft": resume.normalize(raw.get("draft") or {}), "saved_at": str(raw.get("saved_at") or "")}


@app.put("/api/build/draft")
def build_save_draft(body: BuildDraftIn, _: None = Depends(require_owner)):
    data = resume.normalize(body.draft)
    saved_at = datetime.now().isoformat(timespec="seconds")
    with _build_lock:
        _write_atomic(BUILD_DRAFT, json.dumps({"draft": data, "saved_at": saved_at}, ensure_ascii=False, indent=1))
    return {"ok": True, "saved_at": saved_at}


@app.post("/api/build/upload")
async def build_upload(file: UploadFile = File(...), _: None = Depends(require_owner)):
    data = await file.read()
    try:
        text = extract_text(file.filename or "", data)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"name": Path(file.filename or "材料").stem[:80], "text": text, "chars": len(text)}


class BuildExtractIn(BaseModel):
    materials: list[dict] = []
    section: str = "all"


@app.post("/api/build/extract")
async def build_extract(body: BuildExtractIn, _: None = Depends(require_owner)):
    section = body.section if body.section in resume_extract.SECTIONS else "all"
    texts = [(str(m.get("name") or "材料")[:80], str(m.get("text") or "")) for m in body.materials[:12]]
    try:
        data = await resume_extract.extract(llm, texts, section)
    except LLMError as exc:
        raise HTTPException(503, exc.message)
    return {"resume": data, "section": section}


class BuildCoachIn(BaseModel):
    draft: dict
    mode: str = "new"  # "old"（旧简历逐段诊断）| "new"（新简历填写中主动辅导）
    section: str = "all"  # "basic" | "work" | "projects" | "skills" | "all"
    quick: bool = False  # True 仅走零延迟规则诊断，False 调用 AI + resume-optimizer Skill


@app.post("/api/build/coach")
async def build_coach(body: BuildCoachIn, _: None = Depends(require_owner)):
    mode = "old" if body.mode == "old" else "new"
    section = body.section if body.section in ("basic", "work", "projects", "skills", "all") else "all"
    if body.quick:
        items = resume_coach.quick_lint(body.draft, section if mode == "new" else "all")
        return {"mode": mode, "section": section, "used_ai": False, "items": items, "note": "实时规则诊断：只提建议，不代写正文。"}
    return await resume_coach.ai_coach(llm, body.draft, mode=mode, section=section)


class BuildPdfIn(BaseModel):
    html: str


@app.post("/api/build/pdf")
async def build_pdf(body: BuildPdfIn, _: None = Depends(require_owner)):
    try:
        pdf_bytes = await asyncio.to_thread(render_pdf, body.html)
    except PDFError as exc:
        raise HTTPException(503, str(exc))
    return Response(content=pdf_bytes, media_type="application/pdf", headers={"Cache-Control": "no-store"})


class BuildPublishIn(BaseModel):
    draft: dict
    agent_id: str | None = None


@app.post("/api/build/publish")
def build_publish(body: BuildPublishIn, request: Request, _: None = Depends(require_owner)):
    try:
        agent = resume.publish(registry, body.draft, body.agent_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {
        "ok": True,
        "agent_id": agent.id,
        "name": agent.name,
        "slug": agent.slug,
        "status": agent.status,
        "studio_url": f"/studio/{agent.id}",
        "share_url": _share_url(request, agent),
    }


# ============================================================ 页面与静态资源
INDEX = config.WEB_DIR / "index.html"
NO_CACHE = {"Cache-Control": "no-cache"}


@app.get("/", include_in_schema=False)
def index_root():
    """根路径：有已发布候选人时跳到对话页；空库或尚无候选人时自动引导进入 /studio 简历工作台。"""
    agent = registry.default()
    if agent is None or agent.status != "published":
        return RedirectResponse("/studio", status_code=302)
    return RedirectResponse(f"/a/{agent.slug}", status_code=302)


@app.get("/a/{slug}", include_in_schema=False)
def index_share(slug: str):
    return FileResponse(INDEX, headers=NO_CACHE)


@app.get("/studio/{agent_id}", include_in_schema=False)
def index_studio(agent_id: str):
    return FileResponse(INDEX, headers=NO_CACHE)


@app.get("/studio", include_in_schema=False)
def index_studio_root():
    return FileResponse(INDEX, headers=NO_CACHE)


@app.get("/build", include_in_schema=False)
def index_build():
    """简历工坊已并入主人端：/studio 是简历工作台，/studio/<id> 是对话页。"""
    return RedirectResponse("/studio", status_code=302)


if config.WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(config.WEB_DIR)), name="static")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("server.main:app", host=config.HOST, port=config.PORT, reload=False)
