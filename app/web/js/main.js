// 入口：/a/<链接名> 是 HR 的对话页；/studio 是简历工作台（主人端首页）；
// /studio/<id> 是主人模式下的对话页，两个视图右上角可以互切。
import { ChatApp } from "./chat.js";
import { Studio } from "./studio.js";
import { bootBuild } from "./build.js";
import { api } from "./api.js";
import { h, icon } from "./dom.js";

const root = document.getElementById("app");
const path = location.pathname.replace(/\/+$/, "") || "/";
const studioMatch = path.match(/^\/studio(?:\/([^/]+))?$/);
const shareMatch = path.match(/^\/a\/([^/]+)$/);
const buildMatch = path === "/build";

function notice(title, text) {
  root.append(h("div", { class: "notice" }, h("h1", null, title), h("p", null, text)));
}

if (buildMatch || path === "/studio") {
  bootBuild(root);
} else if (studioMatch) bootStudio(studioMatch[1]);
else if (shareMatch) bootVisitor(shareMatch[1]);
else notice("链接不对", "HR 页面是 /a/链接名；主人端是 /studio（简历工作台）和 /studio/候选人ID（对话页）。");

async function bootVisitor(slug) {
  let profile;
  try {
    profile = await api.get(`/api/agents/${encodeURIComponent(slug)}`);
  } catch (err) {
    if (err.status === 410) {
      const reason = err.data.reason;
      const title = reason === "paused" ? "这条链接已暂停" : reason === "expired" ? "这条链接已过期" : "这条链接还不能打开";
      return notice(title, `${err.data.name}的简历暂时不能在这里查看，请通过原来的渠道联系对方获取新链接。`);
    }
    if (err.status === 404) return notice("没有找到这份简历", "链接可能写错了，或者已经被撤回。");
    return notice("页面没有加载出来", err.message);
  }
  const app = new ChatApp(root, {
    profile,
    mode: "visitor",
    chatUrl: `/api/agents/${encodeURIComponent(slug)}/chat`,
    leadUrl: `/api/agents/${encodeURIComponent(slug)}/leads`,
    resumeUrl: `/api/agents/${encodeURIComponent(slug)}/resume`,
    pdfUrl: profile.pdf_url || `/api/agents/${encodeURIComponent(slug)}/resume.pdf`,
    storeKey: `luwen:thread:${slug}:visitor`,
  });
  app.mount();
}

async function bootStudio(id) {
  let list;
  try {
    list = await api.get("/api/studio/agents");
  } catch (err) {
    return notice("主人模式打不开", err.message);
  }
  if (!list.agents.length) return notice("还没有候选人", "在 data/agents/ 下新建一位候选人，或重启服务后使用示例数据。");
  const agentId = id && list.agents.some((a) => a.id === id) ? id : list.default;
  let data;
  try {
    data = await api.get(`/api/studio/agents/${agentId}`);
  } catch (err) {
    return notice("资料没有加载出来", err.message);
  }
  const profileOf = (d) => ({
    slug: d.share.slug,
    voice: d.voice,
    card: d.card,
    resume: d.resume,
    evidence: d.evidence || [],
    theme: d.theme || "transcript",
    pdf_url: d.pdf_url,
    suggested_questions: d.suggested_questions,
    kb: d.stats,
  });
  let studio = null;
  const app = new ChatApp(root, {
    profile: profileOf(data),
    mode: "studio",
    chatUrl: `/api/studio/agents/${agentId}/chat`,
    resumeUrl: `/api/studio/agents/${agentId}/resume`,
    pdfUrl: data.pdf_url || `/api/studio/agents/${agentId}/resume.pdf`,
    storeKey: `luwen:thread:${agentId}:studio`,
    onOpenStudio: () => studio?.toggle(),
    onOpenResume: () => { location.href = "/studio"; },
  });
  app.mount();
  if (!list.llm.configured) {
    app.threadInner.prepend(h("div", { class: "owner-note", style: { background: "var(--warn-tint)", color: "var(--warn)" } },
      icon("sparkles", 15), "AI 服务还没有配置凭据：对话和「AI 整理」不可用，资料编辑不受影响。设置 LLM_API_KEY 后重启即可。"));
  }
  studio = new Studio({
    agentId,
    agents: list.agents,
    llm: list.llm,
    data,
    onSaved: (d) => app.setProfile(profileOf(d)),
  });
  studio.mount();
  if (new URLSearchParams(location.search).get("tab") === "share") {
    studio.open();
    studio.switchTab("share");
  }
}
