"""AI 链路自检：只用真实 API，不做任何桩。

检查项：连通性、function calling（非流式 + 流式）、JSON 模式、首行状态标记的服从度。

用法（凭据只进环境变量，不落盘）：
  set LLM_API_KEY=你的-key
  py -3.12 scripts/ai_smoke.py --check
"""

import argparse
import asyncio
import json
import os
import sys
import time


def make_client():
    from openai import AsyncOpenAI

    key = os.environ.get("LLM_API_KEY") or os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        print("✗ 没有设置 API key：先 set LLM_API_KEY=... 再运行")
        sys.exit(2)
    base = os.environ.get("LLM_BASE_URL", "https://api.deepseek.com")
    model = os.environ.get("LLM_MODEL", "deepseek-chat")
    return AsyncOpenAI(api_key=key, base_url=base), model


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "lookup_project",
            "description": "按项目名查询候选人的项目资料",
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string", "description": "项目名"}},
                "required": ["name"],
            },
        },
    }
]
PROJECTS = {"多模态检索服务": "2023 年从 0 搭建，日请求 800 万，召回率提升 18%。"}


async def run_agent(c, model, stream: bool, question: str) -> dict:
    """跑一轮带工具的对话，返回工具调用序列与最终答案。"""
    messages = [
        {"role": "system", "content": "你是候选人的简历助手。资料库里只有这些项目：多模态检索服务、推荐召回重构、LLM 推理网关。回答前必须用 lookup_project 按项目名查资料，并用 [1] 标出依据。"},
        {"role": "user", "content": question},
    ]
    calls, answer = [], ""
    for _ in range(4):
        if stream:
            text, tool_calls, usage = "", {}, None
            chunks = await c.chat.completions.create(
                model=model, messages=messages, tools=TOOLS, stream=True,
                stream_options={"include_usage": True},
            )
            async for ch in chunks:
                if ch.usage:
                    usage = ch.usage
                if not ch.choices:
                    continue
                d = ch.choices[0].delta
                if d is None:
                    continue
                if d.content:
                    text += d.content
                for tc in d.tool_calls or []:
                    slot = tool_calls.setdefault(tc.index, {"id": "", "name": "", "args": ""})
                    if tc.id:
                        slot["id"] = tc.id
                    if tc.function and tc.function.name:
                        slot["name"] += tc.function.name
                    if tc.function and tc.function.arguments:
                        slot["args"] += tc.function.arguments
            tcs = [tool_calls[i] for i in sorted(tool_calls)]
        else:
            r = await c.chat.completions.create(model=model, messages=messages, tools=TOOLS)
            text = r.choices[0].message.content or ""
            tcs = [
                {"id": t.id, "name": t.function.name, "args": t.function.arguments}
                for t in (r.choices[0].message.tool_calls or [])
            ]
            usage = r.usage
        if not tcs:
            answer = text
            break
        messages.append({"role": "assistant", "content": text or None, "tool_calls": [
            {"id": t["id"], "type": "function", "function": {"name": t["name"], "arguments": t["args"]}} for t in tcs
        ]})
        for t in tcs:
            args = json.loads(t["args"] or "{}")
            calls.append((t["name"], args))
            result = PROJECTS.get(args.get("name"), "没有这个项目的资料")
            messages.append({"role": "tool", "tool_call_id": t["id"], "content": result})
    return {"calls": calls, "answer": answer, "usage": usage.model_dump() if usage else None}


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="跑全部检查")
    ap.add_argument("--agent", default="这位候选人做过什么最有代表性的项目？")
    ap.add_argument("--list-models", action="store_true", help="列出端点可用的模型后退出")
    args = ap.parse_args()
    if not (args.check or args.list_models):
        ap.print_help()
        return

    c, model = make_client()
    if args.list_models:
        ids = sorted(m.id for m in (await c.models.list()).data)
        print("\n".join(ids))
        return
    ok = True

    t = time.time()
    r = await c.chat.completions.create(
        model=model, messages=[{"role": "user", "content": "只回复两个字：在线"}], max_tokens=600
    )
    print(f"[1] 连通性  model={r.model}  {time.time() - t:.1f}s  -> {r.choices[0].message.content!r}")

    t = time.time()
    out = await run_agent(c, model, stream=False, question=args.agent)
    hit = any(a.get("name") == "多模态检索服务" for _, a in out["calls"])
    print(f"[2] function calling（非流式）  {time.time() - t:.1f}s  工具调用={out['calls']}  命中={'✓' if hit else '✗'}")
    print(f"    回答：{out['answer'][:160]!r}")
    ok &= hit and "[1]" in out["answer"]

    t = time.time()
    out = await run_agent(c, model, stream=True, question=args.agent)
    hit = any(a.get("name") == "多模态检索服务" for _, a in out["calls"])
    print(f"[3] function calling（流式）    {time.time() - t:.1f}s  工具调用={out['calls']}  命中={'✓' if hit else '✗'}")
    print(f"    回答：{out['answer'][:160]!r}  usage={out['usage']}")
    ok &= hit and "[1]" in out["answer"]

    t = time.time()
    r = await c.chat.completions.create(
        model=model, response_format={"type": "json_object"},
        messages=[{"role": "user", "content": "把这句话整理成 JSON：{\"name\": 姓名, \"years\": 年限}。句子：林亦舟，五年后端经验。"}],
    )
    data = json.loads(r.choices[0].message.content)
    print(f"[4] JSON 模式  {time.time() - t:.1f}s  -> {data}")
    ok &= data.get("name") == "林亦舟"

    t = time.time()
    r = await c.chat.completions.create(
        model=model, max_tokens=600,
        messages=[
            {"role": "system", "content": "每条回复的第一行是状态标记，单独占一行，只能是 [answered]、[gap]、[boundary]、[offtopic] 之一。资料：候选人会 Go。资料里没写的要回答 [gap]。"},
            {"role": "user", "content": "他会 Rust 吗？"},
        ],
    )
    first = (r.choices[0].message.content or "").strip().splitlines()[0]
    print(f"[5] 首行状态标记  {time.time() - t:.1f}s  -> {first!r}  {'✓' if first == '[gap]' else '✗'}")
    ok &= first == "[gap]"

    print("\n结果：", "全部通过" if ok else "有失败项")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    asyncio.run(main())
