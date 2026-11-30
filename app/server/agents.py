"""候选人 agent 的配置与注册表。

一位候选人 = data/agents/<id>/
    agent.yaml    名片、说话方式、回答边界、建议问题、分享设置
    sources/      知识库资料（Markdown）：简历、项目详情、问答补充……

改了 agent.yaml 或 sources/ 里的文件，下一次请求就会生效，不用重启。
"""

from __future__ import annotations

import secrets
import threading
from datetime import date
from pathlib import Path

import yaml

from .kb.store import AgentKB
from .runtime.guard import sanitize_card

DEFAULT_BOUNDARIES = {"salary": "deflect", "contact": "private", "availability": "answer"}
EMPTY_CARD = {
    "name": "", "title": "", "location": "", "years": "", "summary": "",
    "highlights": [], "facts": [], "skills": [], "greeting": "",
}


def _norm_card(card: dict | None) -> dict:
    c = {k: v for k, v in EMPTY_CARD.items()}
    for k, v in (card or {}).items():
        if k in c and v not in (None, ""):
            c[k] = v
    c["highlights"] = [str(x).strip() for x in (c["highlights"] or []) if str(x).strip()]
    c["skills"] = [str(x).strip() for x in (c["skills"] or []) if str(x).strip()]
    facts = []
    for f in c["facts"] or []:
        if isinstance(f, dict) and str(f.get("label", "")).strip():
            facts.append({"label": str(f["label"]).strip(), "value": str(f.get("value", "")).strip()})
        elif isinstance(f, (list, tuple)) and len(f) >= 2 and str(f[0]).strip():
            facts.append({"label": str(f[0]).strip(), "value": str(f[1]).strip()})
    c["facts"] = facts
    return c


class Agent:
    def __init__(self, agent_id: str, directory: Path, config: dict):
        self.id = agent_id
        self.dir = directory
        self.config = config or {}
        self._mtime = 0.0

    # ---------- 读 ----------
    @property
    def card(self) -> dict:
        return _norm_card(self.config.get("card"))

    @property
    def name(self) -> str:
        return self.card.get("name") or self.id

    @property
    def voice(self) -> str:
        return self.config.get("voice") if self.config.get("voice") in ("first_person", "assistant") else "first_person"

    @property
    def boundaries(self) -> dict:
        b = dict(DEFAULT_BOUNDARIES)
        for k, v in (self.config.get("boundaries") or {}).items():
            if k in b and v in ("answer", "deflect", "public", "private"):
                b[k] = v
        if b["contact"] not in ("public", "private"):
            b["contact"] = "private"
        return b

    @property
    def share(self) -> dict:
        return self.config.get("share") or {}

    @property
    def slug(self) -> str:
        return (self.share.get("slug") or self.id).strip()

    @property
    def status(self) -> str:
        return self.share.get("status") if self.share.get("status") in ("draft", "published", "paused") else "draft"

    @property
    def expired(self) -> bool:
        exp = str(self.share.get("expires_at") or "").strip()
        if not exp:
            return False
        try:
            return date.today() > date.fromisoformat(exp[:10])
        except ValueError:
            return False

    @property
    def suggested_questions(self) -> list[str]:
        qs = self.config.get("suggested_questions") or []
        return [q.strip() for q in qs if isinstance(q, str) and q.strip()][:8]

    @property
    def sources_dir(self) -> Path:
        return self.dir / "sources"

    def public(self, kb_stats: dict | None = None) -> dict:
        return {
            "slug": self.slug,
            "voice": self.voice,
            "card": sanitize_card(self.card, self.boundaries),
            "suggested_questions": self.suggested_questions,
            "kb": kb_stats or {},
        }

    # ---------- 写 ----------
    def update(self, patch: dict) -> None:
        for key in ("card", "voice", "boundaries", "suggested_questions", "share", "template", "theme"):
            if key in patch:
                self.config[key] = patch[key]
        self.config.setdefault("id", self.id)
        path = self.dir / "agent.yaml"
        path.write_text(
            yaml.safe_dump(self.config, allow_unicode=True, sort_keys=False, width=200),
            encoding="utf-8",
        )


class Registry:
    def __init__(self, root: Path):
        self.root = Path(root)
        self._lock = threading.RLock()
        self._agents: dict[str, Agent] = {}
        self._kbs: dict[str, AgentKB] = {}

    def ensure(self) -> None:
        found: dict[str, tuple[float, Path]] = {}
        if self.root.exists():
            for d in self.root.iterdir():
                f = d / "agent.yaml"
                if d.is_dir() and f.exists():
                    found[d.name] = (f.stat().st_mtime, d)
        with self._lock:
            for aid in list(self._agents):
                if aid not in found:
                    self._agents.pop(aid, None)
                    self._kbs.pop(aid, None)
            for aid, (mtime, d) in found.items():
                cur = self._agents.get(aid)
                if cur is None or cur._mtime != mtime:
                    try:
                        cfg = yaml.safe_load((d / "agent.yaml").read_text(encoding="utf-8")) or {}
                    except yaml.YAMLError:
                        cfg = cur.config if cur else {}
                    agent = Agent(aid, d, cfg)
                    agent._mtime = mtime
                    self._agents[aid] = agent

    def list(self) -> list[Agent]:
        self.ensure()
        return list(self._agents.values())

    def get(self, agent_id: str) -> Agent | None:
        self.ensure()
        return self._agents.get(agent_id)

    def by_slug(self, slug: str) -> Agent | None:
        self.ensure()
        for a in self._agents.values():
            if a.slug == slug:
                return a
        return self._agents.get(slug)

    def default(self) -> Agent | None:
        agents = self.list()
        if not agents:
            return None
        return next((a for a in agents if a.status == "published"), agents[0])

    def kb(self, agent_id: str) -> AgentKB:
        with self._lock:
            kb = self._kbs.get(agent_id)
            if kb is None:
                kb = AgentKB(self.root / agent_id / "sources")
                self._kbs[agent_id] = kb
            return kb

    def forget(self, agent_id: str) -> None:
        with self._lock:
            self._agents.pop(agent_id, None)
            self._kbs.pop(agent_id, None)

    def create(self, name: str) -> Agent:
        """新建一位候选人：生成目录、默认配置和一份空的简历文档。"""
        self.ensure()
        with self._lock:
            agent_id = f"cand-{secrets.token_hex(3)}"
            while agent_id in self._agents:
                agent_id = f"cand-{secrets.token_hex(3)}"
            d = self.root / agent_id
            (d / "sources").mkdir(parents=True, exist_ok=True)
            agent = Agent(agent_id, d, {
                "id": agent_id,
                "card": {**EMPTY_CARD, "name": name.strip()},
                "voice": "first_person",
                "suggested_questions": ["介绍一下你自己", "最有代表性的项目是哪个？", "为什么看新机会？"],
                "boundaries": dict(DEFAULT_BOUNDARIES),
                "share": {"slug": agent_id, "status": "draft", "expires_at": ""},
            })
            agent.update({})
            (d / "sources" / "01-简历.md").write_text("# 简历\n\n（把简历内容粘贴到这里，用 ## 标题分区）\n", encoding="utf-8")
            agent._mtime = (d / "agent.yaml").stat().st_mtime
            self._agents[agent_id] = agent
            return agent
