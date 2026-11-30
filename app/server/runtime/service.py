"""对话编排：预检索 → 模型自主调用工具 → 流式输出 → 引用解析 → 落库。

对外只有一个入口 ChatService.turn()，通过 emit(event, data) 把进度推给前端：
    status  {text}            进行中的动作（正在思考 / 正在检索：…）
    delta   {text}            回答增量
    reset   {}                上一轮内容只是过程说明，前端清掉重来
    meta    {status}          回答类型 answered / gap / boundary / offtopic / ungrounded
    sources {items}           引用列表
    done    {usage, rounds}
"""

from __future__ import annotations

import json
import logging
import re

from .. import config
from ..agents import Agent
from ..llm import LLM, LLMError
from .evidence import doc_evidence_map, extract_evidence
from .guard import STATUS_LABELS, classify, redact_contact
from .prompts import TOOLS, build_user_message, system_prompt

log = logging.getLogger("luwen.chat")

CITE_RE = re.compile(r"\[(\d{1,3})\]")
TAG_RE = re.compile(r"^\s*\[(answered|gap|boundary|offtopic)\]\s*\n?", re.I)


class TurnContext:
    """一轮对话里的编号表：[0] 是名片，[1..] 是资料片段；同一片段只占一个编号。"""

    def __init__(self, agent: Agent, doc_ev: dict[str, list[dict]] | None = None):
        self.items: dict[int, dict] = {}
        self.index: dict[str, int] = {}
        self.doc_ev = doc_ev or {}
        self.hide_contact = agent.boundaries["contact"] == "private"
        card = agent.card
        bits = [f"{card[k]}" for k in ("title", "location", "years") if card.get(k)]
        if card.get("summary"):
            bits.append(card["summary"])
        self.items[0] = {
            "n": 0, "title": "名片", "section": "", "doc": "",
            "excerpt": "，".join(bits), "evidence": [], "proof_level": "self",
        }

    def add(self, chunk) -> int:
        if chunk.id in self.index:
            return self.index[chunk.id]
        n = len(self.items)
        self.index[chunk.id] = n
        # 1. 优先取该片段自身包含的外部实证
        chunk_ev = extract_evidence(chunk.text, chunk.doc, chunk.title)
        is_resume_doc = "简历" in chunk.title or chunk.doc.startswith("01-")
        # 2. 若片段属于某项目文档，继承该文档下的佐证材料
        inherited_ev = [] if (chunk_ev or is_resume_doc) else (self.doc_ev.get(chunk.doc) or [])[:3]
        # 3. 若片段出自简历/问答但明确提及了有公开实证的项目文档，自动关联该项目的外部实证
        matched_ev = []
        if not chunk_ev and not inherited_ev:
            for doc_id, evs in self.doc_ev.items():
                if not evs or doc_id.startswith("01-") or "索引" in doc_id:
                    continue
                doc_title = (evs[0].get("doc_title") or "").replace("项目：", "").strip()
                if doc_title and len(doc_title) >= 3 and doc_title in chunk.text:
                    for e in evs[:2]:
                        if not any(x["url"] == e["url"] for x in matched_ev):
                            matched_ev.append(e)
        ev = chunk_ev or inherited_ev or matched_ev[:3]
        self.items[n] = {
            "n": n,
            "title": chunk.title,
            "section": chunk.section,
            "doc": chunk.doc,
            "excerpt": chunk.text,
            "evidence": [{"type": e["type"], "type_label": e["type_label"], "label": e["label"], "url": e["url"]} for e in ev[:4]],
            "proof_level": "verified" if ev else "self",
        }
        return n

    def render(self, nums: list[int]) -> str:
        out = []
        for n in nums:
            it = self.items[n]
            head = f"[{n}] {it['title']}" + (f" › {it['section']}" if it["section"] else "")
            text = it["excerpt"]
            if self.hide_contact:
                text = redact_contact(text)
            extra_links = ""
            if it.get("evidence") and not extract_evidence(text):
                links = "、".join(f"[{e['label']}]({e['url']})" for e in it["evidence"][:2])
                extra_links = f"\n（相关公开链接：{links}）"
            out.append(f"{head}\n{text}{extra_links}")
        return "\n\n".join(out)


class ChatService:
    def __init__(self, registry, db, llm: LLM):
        self.registry, self.db, self.llm = registry, db, llm

    async def turn(self, agent: Agent, session_id: str, question: str, emit) -> dict:
        self.llm.require()
        kb = self.registry.kb(agent.id)
        kb.ensure()
        ctx = TurnContext(agent, doc_evidence_map(kb))
        initial = [ctx.add(h.chunk) for h in kb.search(question, k=config.PRE_RETRIEVE_K)]

        messages: list[dict] = [{"role": "system", "content": system_prompt(agent, kb)}]
        for m in self.db.history(session_id, limit=config.HISTORY_TURNS * 2):
            content = CITE_RE.sub("", TAG_RE.sub("", m["content"])).strip()
            if content:
                messages.append({"role": m["role"], "content": content})
        messages.append(build_user_message(question, ctx, initial, ctx.hide_contact))

        state: dict = {"tag": None, "emitted": False}
        usage_total: dict = {}
        rounds = 0
        visible = ""

        async def run(tool_round: bool) -> str:
            nonlocal rounds
            rounds += 1
            result, text = await self._stream_round(messages, emit, state, TOOLS if tool_round else None)
            for k in ("prompt_tokens", "completion_tokens", "total_tokens"):
                v = (result.usage or {}).get(k) or 0
                usage_total[k] = usage_total.get(k, 0) + v
            if not tool_round or not result.tool_calls:
                return text
            if state["emitted"]:
                await emit("reset", {})
                state["emitted"] = False
            messages.append({
                "role": "assistant", "content": result.text or None,
                "tool_calls": [{"id": t["id"], "type": "function",
                                "function": {"name": t["name"], "arguments": _dumps(t["args"])}} for t in result.tool_calls],
            })
            for tc in result.tool_calls:
                note, output = self._run_tool(tc, kb, ctx)
                if note:
                    await emit("status", {"text": note})
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": output})
            return ""

        for _ in range(config.MAX_TOOL_ROUNDS):
            visible = await run(tool_round=True)
            if visible:
                break
        else:
            messages.append({"role": "user", "content": "请根据上面已经查到的资料直接回答，不要再调用工具。"})
            visible = await run(tool_round=False)

        answer = visible.strip()
        if ctx.hide_contact:
            answer = redact_contact(answer, "（不在页面公开）")
        valid = [int(n) for n in dict.fromkeys(CITE_RE.findall(answer)) if int(n) in ctx.items]
        # 给对方看的编号按出现顺序排成 1..k（模型那边的编号是不连续的检索序号）
        shown = {ctx_n: i + 1 for i, ctx_n in enumerate(valid)}
        answer = CITE_RE.sub(lambda m: f"[{shown[int(m.group(1))]}]" if int(m.group(1)) in shown else "", answer).strip()
        status = state["tag"] or classify(answer, bool(valid))
        # key 是模型正文里的检索序号，n 是给对方看的连续编号；前端收尾时按这个对应关系改正文角标
        sources = [{**ctx.items[n], "n": shown[n], "key": n, "excerpt": ctx.items[n]["excerpt"][:400]} for n in valid]

        self.db.add_message(session_id, agent.id, "user", question.strip())
        self.db.add_message(session_id, agent.id, "assistant", answer, status, sources)
        if status in ("gap", "ungrounded"):
            self.db.add_gap(agent.id, session_id, question, answer)
        return {"answer": answer, "status": status, "status_label": STATUS_LABELS.get(status, ""),
                "sources": sources, "usage": usage_total, "rounds": rounds}

    # ---------- 内部 ----------
    async def _stream_round(self, messages, emit, state, tools) -> tuple[object, str]:
        """推流一轮；返回 (模型原始结果, 实际推给前端的文本)。第一行的状态标记不会推出去。"""
        head, head_done, thinking = "", False, False
        visible: list[str] = []
        result = None
        async for kind, payload in self.llm.stream(messages, tools=tools):
            if kind == "done":
                result = payload
                continue
            if kind == "reasoning":
                if not thinking:
                    thinking = True
                    await emit("status", {"text": "正在思考"})
                continue
            if not head_done:
                head += payload
                m = TAG_RE.match(head)
                if m:
                    state["tag"] = m.group(1).lower()
                    head_done = True
                    payload = head[m.end():].lstrip("\n")
                elif "\n" in head or len(head) > 30:
                    head_done = True
                    payload = head.lstrip("\n")
                else:
                    continue
            if payload:
                visible.append(payload)
                state["emitted"] = True
                await emit("delta", {"text": payload})
        if result is None:
            raise LLMError("AI 服务没有返回内容，请再试一次。", "empty")
        return result, "".join(visible)

    def _run_tool(self, tc: dict, kb, ctx: TurnContext) -> tuple[str, str]:
        name, args = tc.get("name"), tc.get("args") or {}
        if name == "search_knowledge":
            q = str(args.get("query") or "").strip()[:120]
            if not q:
                return "", "查询关键词为空。"
            hits = kb.search(q, k=5)
            if not hits:
                return f"正在检索：{q}", "没有检索到相关片段。换关键词再试，或确认资料里是否真的没有。"
            return f"正在检索：{q}", ctx.render([ctx.add(h.chunk) for h in hits])
        if name == "read_document":
            title = str(args.get("title") or "").strip()[:120]
            chunks = kb.read_document(title)
            if not chunks:
                names = "、".join(d.title for d in kb.docs) or "（知识库为空）"
                return f"正在查阅：{title}", f"没有找到「{title}」这份资料。可用文档：{names}"
            return f"正在查阅：{chunks[0].title}", ctx.render([ctx.add(c) for c in chunks])
        return "", f"没有名为 {name} 的工具。"


def _dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)
