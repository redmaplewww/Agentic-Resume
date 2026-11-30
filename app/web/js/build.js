// 履问 · 简历工作台（主人端首页 /studio）
// 一步一步把材料变成 A4 简历，再生成对话页（/studio/<id>）。
// 右侧始终是模板：还没填内容时显示示例，填写后实时替换成用户自己的简历。

import { api } from "./api.js";
import { h, clear, icon, toast } from "./dom.js";
import { renderResumeHTML, getTemplate, listTemplates, DEFAULT_TEMPLATE_ID } from "./template.js?v=2";

const CHAPTERS = [
  { id: "basic", short: "基本", label: "基本信息", hint: "姓名、岗位、联系方式" },
  { id: "work", short: "经历", label: "工作经历", hint: "倒序，动词开头，带数字" },
  { id: "projects", short: "项目", label: "项目经历", hint: "背景、方案、结果" },
  { id: "skills", short: "技能", label: "技能与教育", hint: "分类列技能，学校专业" },
  { id: "review", short: "交付", label: "校对发布", hint: "完整度、导出、生成对话页" },
];
const CHAPTER_KEY = "luwen:build:chapter";
const A4_HEIGHT = 1123;
const A4_WIDTH = 794;

// 还没有填任何内容时，右侧展示这份示例，让用户第一眼看到模板长什么样
const SAMPLE_RESUME = {
  basic: { name: "陈晓", title: "高级产品经理", city: "上海", years: "5 年", phone: "138 0000 0000", email: "chenxiao@example.com", links: "chenxiao.pm" },
  objective: { roles: "高级产品经理 / AI 产品", city: "上海", availability: "一个月内", salary: "" },
  summary: "5 年 B 端产品经验，做过客服 SaaS 与知识库。主导智能客服工作台从 0 到 1，服务 300 家企业，客服人均处理效率提升 35%；擅长把模糊需求拆成可上线的版本。",
  experiences: [
    { period: "2022.04 - 至今", company: "澄明科技", role: "高级产品经理 · 客服产品线", bullets: [
      "主导智能客服工作台从 0 到 1，服务 300 家企业，客服人均处理效率提升 35%。",
      "把工单、会话、知识库三条数据链路统一，客户上线周期从 3 周缩短到 5 天。",
      "推动 AI 摘要与自动分类上线，人工转接率下降 18%。",
    ] },
    { period: "2019.07 - 2022.03", company: "云间网络", role: "产品经理 · 企业服务", bullets: [
      "负责知识库产品的需求与迭代，月活从 1.2 万增长到 4.5 万。",
      "设计多租户权限方案，支撑 2000+ 企业客户。",
    ] },
  ],
  projects: [
    { name: "智能客服工作台", period: "2023.02 - 2024.10", role: "产品负责人", bullets: [
      "背景：客服在 4 个系统间切换，平均响应 6 分钟。",
      "方案：统一工作台 + AI 辅助回复 + 知识库联动。",
      "结果：平均响应降到 2.3 分钟，试点客户续约率提升 12%。",
    ] },
  ],
  skills: [
    { label: "产品能力", value: "B 端产品、需求分析、数据指标、版本规划" },
    { label: "工具", value: "Figma、SQL、Axure、Mixpanel" },
    { label: "协作", value: "跨团队项目管理、客户访谈" },
  ],
  education: [{ period: "2015.09 - 2019.06", school: "华东师范大学", major: "信息管理与信息系统", degree: "本科", bullets: [] }],
  extras: ["PMP 认证", "英语 CET-6，可英文需求评审"],
};

function emptyDraft() {
  return {
    basic: { name: "", title: "", city: "", years: "", phone: "", email: "", links: "" },
    objective: { roles: "", city: "", availability: "", salary: "" },
    summary: "",
    experiences: [],
    projects: [],
    skills: [],
    education: [],
    extras: [],
    suggested_questions: [],
    materials: [],
  };
}

const lines = (v) => String(v || "").split(/\r?\n/).map((x) => x.trim()).filter(Boolean);

function hasContent(d) {
  return Boolean(
    d.basic.name.trim() || d.summary.trim() || d.objective.roles.trim() ||
    d.experiences.length || d.projects.length || d.skills.some((s) => s.value.trim()) ||
    d.education.length || d.extras.length
  );
}

function hasMaterial(d) {
  return d.materials.some((m) => (m.text || "").trim().length >= 30);
}

function completeness(d) {
  const expBullets = d.experiences.flatMap((e) => e.bullets);
  const digit = expBullets.some((b) => /\d/.test(b)) || d.projects.flatMap((p) => p.bullets).some((b) => /\d/.test(b));
  const skillCount = d.skills.filter((s) => s.value.trim()).length;
  return [
    { id: "basic", label: "基本信息", ok: Boolean(d.basic.name.trim() && (d.basic.phone.trim() || d.basic.email.trim())), hint: !d.basic.name.trim() ? "还缺姓名" : "补电话或邮箱" },
    { id: "objective", label: "求职意向", ok: Boolean(d.objective.roles.trim()), hint: "写清目标岗位" },
    { id: "summary", label: "个人总结", ok: d.summary.trim().length >= 20, hint: "3–4 句话说清方向" },
    { id: "experiences", label: "工作经历", ok: d.experiences.length > 0 && expBullets.length >= 2 && digit, hint: "至少 2 条带数字的要点" },
    { id: "projects", label: "项目经历", ok: d.projects.length > 0 && d.projects.some((p) => p.bullets.length), hint: "至少 1 个项目" },
    { id: "skills", label: "专业技能", ok: skillCount >= 3, hint: "按类别列 3 项以上" },
    { id: "education", label: "教育背景", ok: d.education.some((e) => e.school.trim() || e.major.trim()), hint: "学校、专业、学历" },
  ];
}

const CHECK_CHAPTER = { basic: 1, objective: 1, summary: 1, experiences: 2, projects: 3, skills: 4, education: 4 };

function normalizeIncoming(src) {
  const d = emptyDraft();
  const s = src || {};
  d.basic = { ...d.basic, ...(s.basic || {}) };
  d.objective = { ...d.objective, ...(s.objective || {}) };
  d.summary = s.summary || "";
  d.experiences = (s.experiences || []).map((e) => ({ period: e.period || "", company: e.company || "", role: e.role || "", bullets: [...(e.bullets || [])] }));
  d.projects = (s.projects || []).map((p) => ({ name: p.name || "", period: p.period || "", role: p.role || "", bullets: [...(p.bullets || [])] }));
  d.skills = (s.skills || []).map((x) => ({ label: x.label || "", value: x.value || "" }));
  d.education = (s.education || []).map((e) => ({ period: e.period || "", school: e.school || "", major: e.major || "", degree: e.degree || "", bullets: [...(e.bullets || [])] }));
  d.extras = [...(s.extras || [])];
  d.suggested_questions = [...(s.suggested_questions || [])];
  return d;
}

function fmtClock(iso) {
  if (!iso) return "";
  const m = String(iso).match(/T(\d{2}:\d{2})/);
  return m ? m[1] : "";
}

const safeName = (s) => String(s || "简历").replace(/[\\/:*?"<>|]+/g, "-").slice(0, 40);
const sameEntry = (a, b, keys) => keys.every((k) => (a[k] || "").trim() === (b[k] || "").trim()) && keys.some((k) => (a[k] || "").trim());

export async function bootBuild(root) {
  document.title = "简历工作台 · 履问";
  let saved;
  try {
    saved = await api.get("/api/build/draft");
  } catch (err) {
    root.append(h("div", { class: "notice" },
      h("h1", null, "简历工作台打不开"),
      h("p", null, err.message + "。这个页面只在主人模式下可用，请从本机打开。")));
    return;
  }
  const builder = new Builder(root, saved.draft || emptyDraft(), saved.saved_at || "");
  await builder.mount();
}

class Builder {
  constructor(root, draft, savedAt) {
    this.root = root;
    this.draft = draft;
    this.savedAt = savedAt;
    this.chapter = 0;
    this.agents = [];
    this.llm = { configured: true };
    this.uploading = 0;
    this.importOpen = draft.materials.length > 0;
    this.pending = {};
    this.pendingName = {};
    this.openImport = {};
    this.importError = null;
    this.busy = null;
    this.busyTimer = null;
    this.published = null;
    this.scale = 1;
    this.cssText = "";
    this.saving = false;
    this.queued = false;
    this.templateId = draft.template || DEFAULT_TEMPLATE_ID;
    this.coachState = { loading: false, mode: "new", section: "basic", usedAi: false, items: [], note: "" };
    this.coachTimer = null;
    this.coachEl = null;
  }

  async mount() {
    clear(this.root);
    this.root.append(this.shell());
    await this.loadAgents();
    this.renderPreview();
    const savedChapter = Number(localStorage.getItem(CHAPTER_KEY) || 0);
    const start = hasContent(this.draft) ? Math.min(Math.max(savedChapter || 1, 1), 5) : 0;
    this.go(start, { remember: false });
    window.addEventListener("resize", () => this.fit());
  }

  async loadAgents() {
    try {
      const r = await api.get("/api/studio/agents");
      this.agents = r.agents || [];
      this.llm = r.llm || { configured: true };
    } catch {
      this.agents = [];
    }
  }

  // ------------------------------------------------------------ 外壳
  shell() {
    this.saveLabel = h("span", { class: "bw-saved" }, this.savedAt ? `已保存 ${fmtClock(this.savedAt)}` : "自动保存");
    this.rail = h("div", { class: "bw-rail", hidden: true });
    this.panel = h("div", { class: "bw-panel" });
    this.zoomLabel = h("span", { class: "bw-zoom" }, "—");
    this.samplePill = h("span", { class: "bw-sample-pill" }, "模板示例");
    this.sheet = h("div", { class: "bw-sheet" });
    this.scaler = h("div", { class: "bw-scaler" }, this.sheet);
    this.previewBody = h("div", { class: "bw-preview-body" }, this.scaler);
    this.overflowEl = h("p", { class: "bw-overflow", hidden: true });

    return h("div", { class: "build" },
      h("header", { class: "build-top" },
        h("div", { class: "bw-brand" },
          h("a", { class: "bw-mark", href: "/studio", title: "简历工作台", "aria-label": "简历工作台" }, "履"),
          h("div", null, h("h1", null, "简历工作台"), h("p", null, "一步一步做成一份能投的简历"))),
        h("div", { class: "bw-modes", role: "tablist", "aria-label": "主人端视图" },
          h("span", { class: "bw-mode is-active", role: "tab", "aria-selected": "true" }, "简历工作台"),
          h("a", {
            class: "bw-mode", role: "tab", href: "#", title: "打开对话页与配置后台",
            onclick: (e) => { e.preventDefault(); this.openChat(); },
          }, "对话页 · 配置后台")),
        h("div", { class: "bw-actions" },
          this.saveLabel,
          h("button", { class: "btn btn-ghost bw-print-top", title: "打印", onclick: () => this.print() }, icon("printer", 16), h("span", { class: "bw-long" }, "打印")),
          h("button", { class: "btn btn-ghost", onclick: (e) => this.downloadPdf(e.currentTarget) }, icon("download", 16), h("span", { class: "bw-long" }, "导出 "), "PDF"),
          h("button", { class: "btn btn-primary", onclick: () => this.go(5) }, icon("arrow", 16), h("span", { class: "bw-long" }, "完成与"), "发布"))),
      h("main", { class: "build-main" },
        h("section", { class: "bw-side", "aria-label": "编辑区" }, this.rail, this.panel),
        h("section", { class: "bw-preview", "aria-label": "简历预览" },
          h("div", { class: "bw-preview-bar" },
            h("div", { class: "bw-preview-tags" },
              (() => {
                const tpls = listTemplates();
                const cur = getTemplate(this.templateId);
                return h("label", { class: "bw-template", title: "简历模板（支持前后端按 ID 扩展替换）" },
                  icon("file", 15),
                  h("span", null, "模板"),
                  h("select", {
                    class: "field",
                    style: { width: "auto", padding: "3px 8px", fontSize: "12px", minHeight: "28px" },
                    "aria-label": "选择简历模板",
                    onchange: (e) => {
                      this.templateId = e.target.value;
                      this.draft.template = this.templateId;
                      this.touch();
                    },
                  }, tpls.map((t) => h("option", { value: t.id, selected: t.id === cur.id }, `${t.name} (${t.id})`))));
              })(),
              this.samplePill),
            this.zoomLabel),
          this.previewBody,
          this.overflowEl,
          h("div", { class: "bw-note" },
            h("strong", null, "模板与扩展接口　"),
            "当前使用单栏经典 ATS 模板（Jake's Resume + Harvard 指南）。上方模板下拉框已接通前后端可替换接口（前端 template.js 的 registerTemplate / 后端 resume.py 的 register_pdf_template），后续注册新模板会自动出现在列表中，切换后实时预览、导出 PDF 与发布页 PDF 同步生效。"))));
  }

  go(chapter, { remember = true } = {}) {
    this.chapter = Math.max(0, Math.min(5, chapter));
    if (remember) localStorage.setItem(CHAPTER_KEY, String(this.chapter));
    this.renderSide();
  }

  renderSide({ keepScroll = false } = {}) {
    const y = this.panel.scrollTop;
    this.checksEl = null;
    this.coachEl = null;
    this.rail.hidden = this.chapter === 0;
    if (this.chapter > 0) this.renderRail();
    clear(this.panel);
    const node = this.chapter === 0 ? this.welcome() : this[`chapter_${CHAPTERS[this.chapter - 1].id}`]();
    this.panel.append(node);
    if (this.chapter > 0) {
      this.coachEl = h("section", { class: "bw-coach", "aria-label": "简历优化教练" });
      node.append(this.coachEl);
      this.renderCoach();
      this.coachSoon(200);
    }
    this.panel.scrollTop = keepScroll ? y : 0;
  }

  currentCoachSection() {
    const id = CHAPTERS[this.chapter - 1]?.id || "all";
    return id === "review" ? "all" : id;
  }

  coachSoon(delay = 650) {
    clearTimeout(this.coachTimer);
    if (this.chapter === 0 || !hasContent(this.draft)) return;
    this.coachTimer = setTimeout(() => this.runCoach({ mode: this.chapter === 5 ? "old" : "new", quick: true }), delay);
  }

  async runCoach({ mode = "new", quick = false } = {}) {
    if (!this.coachEl) return;
    const section = mode === "old" ? "all" : this.currentCoachSection();
    if (!hasContent(this.draft)) {
      this.coachState = { loading: false, mode, section, usedAi: false, items: [], note: "先填写或导入一点内容，教练会自动给出优化建议。" };
      this.renderCoach();
      return;
    }
    if (!quick) {
      this.coachState = { ...this.coachState, loading: true, mode, section };
      this.renderCoach();
    }
    try {
      const r = await api.post("/api/build/coach", { draft: this.draft, mode, section, quick });
      this.coachState = {
        loading: false,
        mode: r.mode || mode,
        section: r.section || section,
        usedAi: Boolean(r.used_ai),
        items: r.items || [],
        note: r.note || "",
      };
    } catch (err) {
      if (!quick) toast(err.message || "诊断失败");
      this.coachState = { ...this.coachState, loading: false };
    }
    this.renderCoach();
  }

  renderCoach() {
    if (!this.coachEl) return;
    const st = this.coachState;
    const isReview = this.chapter === 5;
    const secToCh = { basic: 1, work: 2, projects: 3, skills: 4 };
    const priLabel = { high: "高优先", medium: "建议改", low: "可打磨" };
    clear(this.coachEl);
    this.coachEl.append(
      h("div", { class: "bw-coach-head" },
        h("div", null,
          h("strong", null, "简历优化教练"),
          h("span", { class: "bw-coach-sub" }, "resume-optimizer Skill · 只提诊断、追问与修改方向，不代写正文")),
        h("div", { class: "bw-coach-btns" },
          !isReview
            ? h("button", {
                class: "btn btn-ghost btn-sm", type: "button", disabled: st.loading,
                onclick: () => this.runCoach({ mode: "new", quick: false }),
              }, st.loading && st.mode === "new" ? icon("loader", 14, "spin") : icon("sparkles", 14), "深度诊断本段")
            : null,
          h("button", {
            class: isReview ? "btn btn-primary btn-sm" : "btn btn-ghost btn-sm",
            type: "button", disabled: st.loading,
            onclick: () => this.runCoach({ mode: "old", quick: false }),
          }, st.loading && st.mode === "old" ? icon("loader", 14, "spin") : icon("file", 14), "旧简历逐段诊断"))),
      st.loading
        ? h("p", { class: "bw-coach-empty" }, "正在按 10+1 维度逐段审查（只提建议，不代写）…")
        : st.items.length
          ? h("div", { class: "bw-coach-list" }, st.items.map((it) =>
              h("article", { class: `bw-coach-item is-${it.priority || "medium"}` },
                h("div", { class: "bw-coach-meta" },
                  h("span", { class: `bw-coach-pri is-${it.priority || "medium"}` }, priLabel[it.priority] || "建议改"),
                  h("span", { class: "bw-coach-kind" }, it.kind || "建议"),
                  h("strong", { class: "bw-coach-target" }, it.target || ""),
                  st.mode === "old" && secToCh[it.section] && secToCh[it.section] !== this.chapter
                    ? h("button", { class: "bw-coach-jump", type: "button", onclick: () => this.go(secToCh[it.section]) }, "去修改 →")
                    : null),
                h("p", { class: "bw-coach-line" }, h("b", null, "诊断："), it.issue),
                it.question ? h("p", { class: "bw-coach-line" }, h("b", null, "追问："), it.question) : null,
                h("p", { class: "bw-coach-line bw-coach-dir" }, h("b", null, "方向："), it.suggestion))))
          : h("p", { class: "bw-coach-empty" }, hasContent(this.draft)
              ? "当前章节未发现明显规则问题；可点右上角「深度诊断」做更细的工程深度与可信度审查。"
              : "开始填写后，这里会实时给出优化方向（不代写正文）。"),
      st.note ? h("p", { class: "bw-coach-note" }, st.note) : null,
    );
  }

  renderRail() {
    const active = this.chapter - 1;
    clear(this.rail);
    this.rail.append(
      h("div", { class: "bw-rail-head" },
        h("span", null, `第 ${this.chapter} / 5 步`),
        h("strong", null, CHAPTERS[active].label),
        this.peek("看版面")),
      h("ol", { class: "bw-rail-list" }, CHAPTERS.map((c, i) => {
        const n = i + 1;
        return h("li", {
          class: n === this.chapter ? "is-active" : n < this.chapter ? "is-done" : "",
          role: "button", tabindex: 0,
          onclick: () => this.go(n),
          onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); this.go(n); } },
        },
          h("span", { class: "n" }, n < this.chapter ? icon("check", 11) : String(n)),
          h("span", { class: "t" }, c.short));
      })),
      h("div", { class: "bw-bar", "aria-hidden": "true" }, h("i", { style: { width: `${(this.chapter / 5) * 100}%` } })));
  }

  openChat() {
    if (this.published?.agent_id) {
      location.href = `/studio/${this.published.agent_id}`;
      return;
    }
    const agent = this.agents.find((a) => a.status === "published") || this.agents[0];
    if (!agent) return toast("还没有对话页：先完成简历，点右上角「发布」");
    location.href = `/studio/${agent.id}`;
  }

  // ------------------------------------------------------------ 欢迎页
  welcome() {
    return h("div", { class: "bw-step bw-welcome" },
      h("p", { class: "bw-kicker" }, "简历工作台 · 一步一步来"),
      h("h2", { class: "bw-h2" }, "先看看这份简历模板"),
      h("p", { class: "bw-lead" }, "右边是最终会导出的 A4 单页，现在填的是示例内容。你可以把旧简历交给它一次填好，也可以从名字开始，一段一段填。"),
      h("div", { class: "bw-choice" },
        this.choiceCard("upload", "上传旧简历，逐段诊断优化", "PDF / DOCX / MD / TXT；识别后由优化教练逐段提建议（不代写）", true),
        this.choiceCard("edit", "从头填写，实时辅导", "按 5 步填写，每一步底部实时给出优化建议（不代写）", false)),
      this.importOpen ? this.importPanel() : null,
      h("details", { class: "bw-why" },
        h("summary", null, "为什么用这个模板？"),
        h("p", null, "单栏、时间倒序、动词开头、成果量化、一页纸；不放照片、图标、技能进度条和表格。这套结构对招聘系统（ATS）最友好，HR 扫一眼也能找到重点。")),
      h("p", { class: "bw-hint bw-welcome-foot" }, "填好后可以下载 PDF，也可以切到右上角「对话页」，让 HR 直接向你提问。"),
      h("div", { class: "bw-row", style: { marginTop: "10px" } }, this.peek("看模板")));
  }

  peek(label) {
    return h("button", {
      class: "bw-peek btn btn-ghost btn-sm",
      onclick: () => this.previewBody.scrollIntoView({ behavior: "smooth", block: "start" }),
    }, label, icon("chevron", 13));
  }

  choiceCard(kind, title, desc, primary) {
    return h("button", {
      class: "bw-choice-card" + (primary ? " is-primary" : ""),
      onclick: () => {
        if (kind === "upload") {
          this.importOpen = true;
          this.renderSide();
          requestAnimationFrame(() => this.panel.querySelector(".bw-import")?.scrollIntoView({ behavior: "smooth", block: "start" }));
        } else {
          this.go(1);
        }
      },
    },
      h("span", { class: "bw-choice-ico" }, icon(kind === "upload" ? "upload" : "edit", 20)),
      h("span", { class: "bw-choice-body" }, h("strong", null, title), h("span", null, desc)));
  }

  importPanel() {
    if (this.busy?.section === "all") return this.busyBox("正在读材料、整理成简历", "只做整理，不编造。通常需要 10–30 秒。");
    const mats = this.draft.materials;
    const ready = hasMaterial(this.draft);
    return h("div", { class: "bw-import" },
      h("div", { class: "bw-import-head" },
        h("strong", null, "把旧简历或项目材料放进来"),
        h("button", { class: "btn btn-quiet btn-sm", onclick: () => { this.importOpen = false; this.renderSide(); } }, "收起")),
      this.dropZone(),
      mats.length ? h("div", { class: "bw-mats" }, mats.map((m, i) => this.matRow(m, i))) : null,
      this.pasteBox("加进材料"),
      this.importError?.section === "all" ? h("div", { class: "bw-error", role: "alert" }, this.importError.message) : null,
      !this.llm.configured ? h("div", { class: "bw-error", style: { background: "var(--warn-tint)", color: "var(--warn)" } }, "AI 服务还没有配置凭据，识别暂不可用；也可以直接从头填写。") : null,
      h("div", { class: "bw-foot" },
        h("button", { class: "btn btn-primary", disabled: !ready || this.uploading > 0 || !this.llm.configured, onclick: () => this.runExtract("all") }, icon("sparkles", 16), "开始识别"),
        h("span", { class: "bw-hint" }, ready ? `已就绪：${mats.length} 份材料` : "先上传或粘贴一份简历")));
  }

  busyBox(title, hint) {
    this.elapsedEl = h("p", { class: "bw-elapsed" }, "已用时 0 秒");
    return h("div", { class: "bw-busy" },
      h("div", { class: "bw-orbit", "aria-hidden": "true" }, icon("sparkles", 22)),
      h("strong", null, title),
      h("p", { class: "bw-hint" }, hint),
      this.elapsedEl);
  }

  dropZone() {
    const input = h("input", {
      type: "file", multiple: true, hidden: true, accept: ".pdf,.docx,.md,.markdown,.txt",
      onchange: (e) => { const files = [...e.target.files]; e.target.value = ""; this.addFiles(files); },
    });
    const zone = h("div", {
      class: "bw-drop" + (this.uploading ? " is-busy" : ""), role: "button", tabindex: 0,
      onclick: () => input.click(),
      onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } },
      ondragover: (e) => { e.preventDefault(); zone.classList.add("is-over"); },
      ondragleave: () => zone.classList.remove("is-over"),
      ondrop: (e) => { e.preventDefault(); zone.classList.remove("is-over"); this.addFiles([...e.dataTransfer.files]); },
    }, input,
      icon(this.uploading ? "loader" : "upload", 22, this.uploading ? "spin" : null),
      h("strong", null, this.uploading ? "正在读取…" : "拖入文件，或点击选择"),
      h("span", null, "PDF / DOCX / TXT / Markdown · 单份 ≤ 20MB"));
    return zone;
  }

  matRow(m, i) {
    return h("div", { class: "bw-mat" },
      icon("file", 16),
      h("div", { class: "bw-mat-main" },
        h("span", { class: "bw-mat-name" }, m.name),
        h("span", { class: "bw-mat-meta" }, `${m.chars || (m.text || "").length} 字`)),
      h("button", { class: "bw-icon bw-danger", title: "移除", onclick: () => { this.draft.materials.splice(i, 1); this.renderSide({ keepScroll: true }); this.touch(); } }, icon("trash", 15)));
  }

  pasteBox(buttonLabel) {
    let ta;
    return h("details", { class: "bw-paste" },
      h("summary", null, "也可以直接粘贴文字"),
      h("div", { class: "bw-paste-body" },
        ta = h("textarea", { class: "field", rows: 5, placeholder: "把简历、项目总结或述职材料粘贴到这里…" }),
        h("button", {
          class: "btn btn-ghost btn-sm",
          onclick: () => {
            const text = ta.value.trim();
            if (text.length < 10) return toast("再多写一点");
            const n = this.draft.materials.filter((m) => m.name.startsWith("粘贴")).length + 1;
            this.draft.materials.push({ name: `粘贴的文字 ${n}`, text, chars: text.length });
            ta.value = "";
            this.renderSide({ keepScroll: true });
            this.touch();
          },
        }, icon("plus", 15), buttonLabel)));
  }

  async addFiles(files) {
    if (!files.length) return;
    const room = 12 - this.draft.materials.length;
    if (room <= 0) return toast("最多 12 份材料，先移除一些");
    this.importError = null;
    this.uploading++;
    this.renderSide({ keepScroll: true });
    try {
      for (const f of files.slice(0, room)) {
        const fd = new FormData();
        fd.append("file", f);
        try {
          const r = await api.upload("/api/build/upload", fd);
          this.draft.materials.push({ name: r.name, text: r.text, chars: r.chars });
          this.touch();
        } catch (err) {
          this.importError = { section: "all", message: `${f.name}：${err.message}` };
        }
      }
    } finally {
      this.uploading--;
      this.renderSide({ keepScroll: true });
    }
  }

  // ------------------------------------------------------------ 逐段材料
  importMini(section, prompt) {
    if (this.busy?.section === section) return h("div", { class: "bw-import-mini is-busy" }, this.busyBox("正在整理这一段", "只补充本段，不会动其他内容。"));
    const text = this.pending[section] || "";
    const open = Boolean(this.openImport[section]);
    const file = h("input", {
      type: "file", hidden: true, accept: ".pdf,.docx,.md,.markdown,.txt",
      onchange: async (e) => {
        const f = e.target.files?.[0];
        e.target.value = "";
        if (!f) return;
        const fd = new FormData();
        fd.append("file", f);
        try {
          const r = await api.upload("/api/build/upload", fd);
          this.pending[section] = r.text;
          this.pendingName[section] = `${r.name} · ${r.chars} 字`;
          this.openImport[section] = true;
          this.renderSide({ keepScroll: true });
          toast("已读取文件，点「识别这一段」");
        } catch (err) {
          toast(err.message);
        }
      },
    });
    return h("details", {
      class: "bw-import-mini", open,
      ontoggle: (e) => { this.openImport[section] = e.target.open; },
    },
      h("summary", null, icon("sparkles", 15), prompt),
      h("div", { class: "bw-import-body" },
        h("textarea", {
          class: "field", rows: 4, value: text, placeholder: "把这一段的材料粘进来…",
          oninput: (e) => { this.pending[section] = e.target.value; },
        }),
        file,
        h("div", { class: "bw-row" },
          h("button", { class: "btn btn-ghost btn-sm", onclick: () => file.click() }, icon("upload", 15), "上传文件"),
          h("button", { class: "btn btn-primary btn-sm", onclick: () => this.runExtract(section) }, icon("sparkles", 15), "识别这一段")),
        this.pendingName[section] ? h("p", { class: "bw-hint" }, `已读取：${this.pendingName[section]}`) : null,
        this.importError?.section === section ? h("div", { class: "bw-error", role: "alert" }, this.importError.message) : null,
        h("p", { class: "bw-hint" }, "只补充本段，不会改动其他内容。")));
  }

  async runExtract(section) {
    if (this.busy) return;
    let materials;
    if (section === "all") {
      materials = this.draft.materials.filter((m) => (m.text || "").trim().length >= 30).map((m) => ({ name: m.name, text: m.text }));
      if (!materials.length) return toast("先上传或粘贴一份简历");
      if (hasContent(this.draft) && !window.confirm("识别会用材料里的内容覆盖当前简历（材料会保留），继续？")) return;
    } else {
      const text = (this.pending[section] || "").trim();
      if (text.length < 30) return toast("把这一段材料粘进来，再多写一点");
      materials = [{ name: this.pendingName[section] || "粘贴的材料", text }];
    }
    this.importError = null;
    this.busy = { section };
    this.renderSide({ keepScroll: true });
    const started = Date.now();
    this.busyTimer = setInterval(() => {
      if (this.elapsedEl) this.elapsedEl.textContent = `已用时 ${Math.round((Date.now() - started) / 1000)} 秒`;
    }, 1000);
    let data = null;
    let error = "";
    try {
      const r = await api.post("/api/build/extract", { section, materials });
      data = r.resume;
    } catch (err) {
      error = err.message;
    }
    clearInterval(this.busyTimer);
    this.busy = null;
    this.elapsedEl = null;
    if (error) {
      this.importError = { section, message: error };
      this.renderSide({ keepScroll: true });
      return;
    }
    if (section === "all") {
      const mats = this.draft.materials;
      this.draft = { ...normalizeIncoming(data), materials: mats };
      this.touch();
      this.go(1);
      toast("已按材料填好，逐段检查");
      return;
    }
    this.mergeSection(data, section);
    this.pending[section] = "";
    this.pendingName[section] = "";
    this.openImport[section] = false;
    this.touch();
    this.renderSide({ keepScroll: true });
    toast("这一段已整理好");
  }

  mergeSection(data, section) {
    const d = this.draft;
    const inc = normalizeIncoming(data);
    if (section === "basic") {
      for (const k of Object.keys(d.basic)) if (!d.basic[k].trim() && inc.basic[k]) d.basic[k] = inc.basic[k];
      for (const k of Object.keys(d.objective)) if (!d.objective[k].trim() && inc.objective[k]) d.objective[k] = inc.objective[k];
      if (!d.summary.trim() && inc.summary) d.summary = inc.summary;
      return;
    }
    if (section === "work") {
      for (const e of inc.experiences) if (!d.experiences.some((x) => sameEntry(x, e, ["period", "company"]))) d.experiences.push(e);
      return;
    }
    if (section === "projects") {
      for (const p of inc.projects) if (!d.projects.some((x) => sameEntry(x, p, ["name", "period"]))) d.projects.push(p);
      return;
    }
    for (const s of inc.skills) {
      const hit = d.skills.find((x) => x.label.trim() && x.label.trim() === s.label.trim());
      if (hit) {
        if (s.value && !hit.value.includes(s.value)) hit.value = [hit.value, s.value].filter(Boolean).join("、");
      } else {
        d.skills.push(s);
      }
    }
    for (const e of inc.education) if (!d.education.some((x) => sameEntry(x, e, ["period", "school"]))) d.education.push(e);
    for (const x of inc.extras) if (!d.extras.includes(x)) d.extras.push(x);
  }

  // ------------------------------------------------------------ 第 1 步：基本信息
  chapter_basic() {
    const b = this.draft.basic;
    const o = this.draft.objective;
    const f = (label, obj, key, opts) => this.field(label, obj[key], (v) => { obj[key] = v; this.touch(); }, { ...opts, key });
    return h("div", { class: "bw-step" },
      h("p", { class: "bw-kicker" }, "第 1 步 · 基本信息"),
      h("h2", { class: "bw-h2" }, "先告诉我你是谁，想投什么岗位"),
      h("p", { class: "bw-lead" }, "这几项决定简历最上面那一块。电话和邮箱至少留一个，不确定的可以先空着。"),
      h("div", { class: "bw-group" },
        h("h3", { class: "bw-group-title" }, "基本信息"),
        h("div", { class: "bw-grid" },
          f("姓名", b, "name", { placeholder: "林亦舟" }),
          f("当前职位", b, "title", { placeholder: "高级后端工程师" }),
          f("城市", b, "city", { placeholder: "上海" }),
          f("经验", b, "years", { placeholder: "5 年" }),
          f("电话", b, "phone", { placeholder: "138 0000 0000", type: "tel" }),
          f("邮箱", b, "email", { placeholder: "you@example.com", type: "email" }),
          f("链接", b, "links", { wide: true, placeholder: "github.com/… / 作品集" }))),
      h("div", { class: "bw-group" },
        h("h3", { class: "bw-group-title" }, "求职意向"),
        h("div", { class: "bw-grid" },
          f("目标岗位", o, "roles", { wide: true, placeholder: "高级后端工程师 / AI 应用基础设施" }),
          f("期望城市", o, "city", { placeholder: "上海" }),
          f("到岗时间", o, "availability", { placeholder: "4 周内" }),
          f("期望薪资（可留空）", o, "salary", { wide: true, placeholder: "55–65 万" }))),
      h("div", { class: "bw-group" },
        h("h3", { class: "bw-group-title" }, "个人总结"),
        this.area(null, this.draft.summary, (v) => { this.draft.summary = v; this.touch(); },
          { rows: 4, placeholder: "3–4 句话：几年经验、做过什么方向、最拿得出手的成果、正在找什么机会" }),
        h("p", { class: "bw-hint" }, "不会写也没关系，可以先把材料和经历填完，最后回来补。")),
      this.importMini("basic", "有旧简历或自我介绍？让 AI 只整理这一段"),
      h("div", { class: "bw-foot" },
        h("button", { class: "btn btn-ghost", onclick: () => this.go(0) }, "回到开始"),
        h("button", { class: "btn btn-primary", onclick: () => this.go(2) }, "下一步：工作经历", icon("arrow", 15))));
  }

  // ------------------------------------------------------------ 第 2 步：工作经历
  chapter_work() {
    const list = this.draft.experiences;
    return h("div", { class: "bw-step" },
      h("p", { class: "bw-kicker" }, "第 2 步 · 工作经历"),
      h("h2", { class: "bw-h2" }, "你做过哪些工作？"),
      h("p", { class: "bw-lead" }, "按时间倒序，最近的在最上面。每条要点尽量带数字——规模、幅度、耗时都行。"),
      list.length
        ? h("div", { class: "bw-entries" }, list.map((e, i) => this.expEntry(e, i)),
          h("button", { class: "btn btn-ghost btn-sm bw-add", onclick: () => this.addEntry("experiences") }, icon("plus", 15), "添加一段经历"))
        : h("div", { class: "bw-empty" },
          h("p", null, "还没有工作经历"),
          h("button", { class: "btn btn-primary", onclick: () => this.addEntry("experiences") }, icon("plus", 15), "添加第一段经历"),
          h("p", { class: "bw-hint" }, "应届生或暂无经历，可以直接跳过，重点写项目。")),
      this.importMini("work", "有现成的工作材料？让 AI 只整理这一段"),
      h("div", { class: "bw-foot" },
        h("button", { class: "btn btn-ghost", onclick: () => this.go(1) }, "上一步"),
        list.length ? null : h("button", { class: "btn btn-quiet", onclick: () => this.go(3) }, "没有工作经历，跳过"),
        h("button", { class: "btn btn-primary", onclick: () => this.go(3) }, "下一步：项目经历", icon("arrow", 15))));
  }

  expEntry(e, i) {
    return h("div", { class: "bw-entry" },
      h("div", { class: "bw-entry-head" }, h("span", { class: "bw-entry-no" }, `经历 ${i + 1}`), this.entryTools("experiences", i)),
      h("div", { class: "bw-grid" },
        this.field("起止时间", e.period, (v) => { e.period = v; this.touch(); }, { placeholder: "2024.06 – 至今" }),
        this.field("公司", e.company, (v) => { e.company = v; this.touch(); }, { placeholder: "云枢科技" }),
        this.field("岗位 · 部门", e.role, (v) => { e.role = v; this.touch(); }, { wide: true, placeholder: "高级后端工程师 · 检索平台组" })),
      this.area("要点（一行一条）", e.bullets.join("\n"), (v) => { e.bullets = lines(v); this.touch(); },
        { rows: Math.min(7, Math.max(3, e.bullets.length + 1)), placeholder: "主导多模态检索服务从 0 到 1，服务 6 条业务线，日请求 800 万\n把订单导出耗时从 40 分钟降到 3 分钟" }));
  }

  // ------------------------------------------------------------ 第 3 步：项目经历
  chapter_projects() {
    const list = this.draft.projects;
    return h("div", { class: "bw-step" },
      h("p", { class: "bw-kicker" }, "第 3 步 · 项目经历"),
      h("h2", { class: "bw-h2" }, "挑一个最能代表你的项目"),
      h("p", { class: "bw-lead" }, "写清背景、你做了什么、结果怎么样。结果最好有数字，HR 会顺着这条线追问。"),
      list.length
        ? h("div", { class: "bw-entries" }, list.map((p, i) => this.projEntry(p, i)),
          h("button", { class: "btn btn-ghost btn-sm bw-add", onclick: () => this.addEntry("projects") }, icon("plus", 15), "添加一个项目"))
        : h("div", { class: "bw-empty" },
          h("p", null, "还没有项目经历"),
          h("button", { class: "btn btn-primary", onclick: () => this.addEntry("projects") }, icon("plus", 15), "添加第一个项目"),
          h("p", { class: "bw-hint" }, "实在没有也可以跳过，先完成基本信息和经历。")),
      this.importMini("projects", "有项目文档或复盘？让 AI 只整理这一段"),
      h("div", { class: "bw-foot" },
        h("button", { class: "btn btn-ghost", onclick: () => this.go(2) }, "上一步"),
        list.length ? null : h("button", { class: "btn btn-quiet", onclick: () => this.go(4) }, "没有项目，跳过"),
        h("button", { class: "btn btn-primary", onclick: () => this.go(4) }, "下一步：技能与教育", icon("arrow", 15))));
  }

  projEntry(p, i) {
    return h("div", { class: "bw-entry" },
      h("div", { class: "bw-entry-head" }, h("span", { class: "bw-entry-no" }, `项目 ${i + 1}`), this.entryTools("projects", i)),
      h("div", { class: "bw-grid" },
        this.field("项目名", p.name, (v) => { p.name = v; this.touch(); }, { placeholder: "多模态检索服务" }),
        this.field("起止时间", p.period, (v) => { p.period = v; this.touch(); }, { placeholder: "2024.09 – 2025.06" }),
        this.field("我的角色", p.role, (v) => { p.role = v; this.touch(); }, { wide: true, placeholder: "技术负责人" })),
      this.area("要点（一行一条）", p.bullets.join("\n"), (v) => { p.bullets = lines(v); this.touch(); },
        { rows: Math.min(7, Math.max(3, p.bullets.length + 1)), placeholder: "背景：6 条业务线各自维护图片搜索，重复建设严重\n方案：统一的文本 + 图片向量检索服务\n结果：替代 4 套旧服务，召回率提升 18%，成本下降 40%" }));
  }

  // ------------------------------------------------------------ 第 4 步：技能与教育
  chapter_skills() {
    const skills = this.draft.skills;
    const edus = this.draft.education;
    return h("div", { class: "bw-step" },
      h("p", { class: "bw-kicker" }, "第 4 步 · 技能与教育"),
      h("h2", { class: "bw-h2" }, "最后补上技能和学校"),
      h("p", { class: "bw-lead" }, "技能按类别写，不写熟练度百分比；教育背景按时间倒序。"),
      h("div", { class: "bw-group" },
        h("h3", { class: "bw-group-title" }, "专业技能"),
        skills.length
          ? h("div", { class: "bw-skills" }, skills.map((s, i) => h("div", { class: "bw-skill" },
            this.field(null, s.label, (v) => { s.label = v; this.touch(); }, { placeholder: "编程语言" }),
            this.field(null, s.value, (v) => { s.value = v; this.touch(); }, { placeholder: "Go（主力）、Python、PostgreSQL" }),
            h("button", { class: "bw-icon bw-danger", title: "删除", onclick: () => { this.draft.skills.splice(i, 1); this.renderSide({ keepScroll: true }); this.touch(); } }, icon("trash", 15)))))
          : h("p", { class: "bw-hint" }, "还没有技能，点下面添加一类。"),
        h("button", { class: "btn btn-ghost btn-sm bw-add", onclick: () => { this.draft.skills.push({ label: "", value: "" }); this.renderSide({ keepScroll: true }); } }, icon("plus", 15), "添加一类技能")),
      h("div", { class: "bw-group" },
        h("h3", { class: "bw-group-title" }, "教育背景"),
        edus.map((e, i) => h("div", { class: "bw-entry" },
          h("div", { class: "bw-entry-head" }, h("span", { class: "bw-entry-no" }, `教育 ${i + 1}`), this.entryTools("education", i)),
          h("div", { class: "bw-grid" },
            this.field("起止时间", e.period, (v) => { e.period = v; this.touch(); }, { placeholder: "2018.09 – 2021.06" }),
            this.field("学校", e.school, (v) => { e.school = v; this.touch(); }, { placeholder: "同济大学" }),
            this.field("专业", e.major, (v) => { e.major = v; this.touch(); }, { placeholder: "软件工程" }),
            this.field("学历", e.degree, (v) => { e.degree = v; this.touch(); }, { placeholder: "硕士" })))),
        h("button", { class: "btn btn-ghost btn-sm bw-add", onclick: () => { this.draft.education.push({ period: "", school: "", major: "", degree: "", bullets: [] }); this.renderSide({ keepScroll: true }); } }, icon("plus", 15), "添加一段教育")),
      h("div", { class: "bw-group" },
        h("h3", { class: "bw-group-title" }, "其他"),
        this.area(null, this.draft.extras.join("\n"), (v) => { this.draft.extras = lines(v); this.touch(); },
          { rows: 3, placeholder: "证书、分享、开源、语言，每行一条" })),
      this.importMini("skills", "有证书或技能清单？让 AI 只整理这一段"),
      h("div", { class: "bw-foot" },
        h("button", { class: "btn btn-ghost", onclick: () => this.go(3) }, "上一步"),
        h("button", { class: "btn btn-primary", onclick: () => this.go(5) }, "下一步：校对发布", icon("arrow", 15))));
  }

  // ------------------------------------------------------------ 第 5 步：校对发布
  chapter_review() {
    const d = this.draft;
    const rows = [
      { label: "基本信息", value: d.basic.name ? `${d.basic.name}${d.basic.title ? ` · ${d.basic.title}` : ""}` : "还没填", ch: 1 },
      { label: "求职意向", value: d.objective.roles || "还没填", ch: 1 },
      { label: "个人总结", value: d.summary ? `${d.summary.length} 字` : "还没填", ch: 1 },
      { label: "工作经历", value: d.experiences.length ? `${d.experiences.length} 段` : "还没填", ch: 2 },
      { label: "项目经历", value: d.projects.length ? `${d.projects.length} 个` : "还没填", ch: 3 },
      { label: "专业技能", value: `${d.skills.filter((s) => s.value.trim()).length} 类`, ch: 4 },
      { label: "教育背景", value: d.education.length ? `${d.education.length} 段` : "还没填", ch: 4 },
    ];
    this.checksEl = h("div", { class: "bw-checks" });
    this.renderChecks();
    return h("div", { class: "bw-step" },
      h("p", { class: "bw-kicker" }, "第 5 步 · 校对发布"),
      h("h2", { class: "bw-h2" }, "检查一遍，然后变成对话页"),
      h("p", { class: "bw-lead" }, "右边是最终版面；导出的 PDF 和它一模一样。带数字的要点更容易被 HR 记住。"),
      !d.basic.name.trim() ? h("div", { class: "bw-error", role: "alert" },
        "还没有填姓名，导出和发布都需要它。",
        h("button", { class: "btn btn-ghost btn-sm", style: { marginLeft: "10px" }, onclick: () => this.focusField("name") }, "去填姓名")) : null,
      this.checksEl,
      h("div", { class: "bw-review-list" }, rows.map((r) =>
        h("button", { class: "bw-review-row", onclick: () => this.go(r.ch) },
          h("span", { class: "bw-review-label" }, r.label),
          h("span", { class: "bw-review-value" }, r.value),
          h("span", { class: "bw-review-edit" }, "编辑", icon("arrow", 13))))),
      h("div", { class: "bw-group" },
        h("h3", { class: "bw-group-title" }, "对话页的建议问题"),
        this.area(null, d.suggested_questions.join("\n"), (v) => { d.suggested_questions = lines(v).slice(0, 8); this.touch(); },
          { rows: 3, placeholder: "介绍一下你自己\n最有代表性的项目是哪个？" }),
        h("p", { class: "bw-hint" }, "会显示在对话页开头，最多 8 条。")),
      h("div", { class: "bw-cards" },
        h("div", { class: "bw-card" },
          h("h3", null, "下载 PDF"),
          h("p", null, "A4 单页、文字可复制，招聘系统能按顺序解析。"),
          h("button", { class: "btn btn-primary", onclick: (e) => this.downloadPdf(e.currentTarget) }, icon("download", 16), "下载 PDF")),
        h("div", { class: "bw-card" },
          h("h3", null, "打印 / 另存为 PDF"),
          h("p", null, "用系统打印对话框，需要时选「另存为 PDF」。"),
          h("button", { class: "btn btn-ghost", onclick: () => this.print() }, icon("printer", 16), "打印")),
        this.publishCard()),
      h("p", { class: "bw-hint bw-privacy" }, "隐私：PDF 只存在你的电脑上；对话页默认隐藏电话和邮箱，薪资问题按「不正面回答」处理。"),
      h("div", { class: "bw-foot" },
        h("button", { class: "btn btn-ghost", onclick: () => this.go(4) }, "上一步"),
        h("button", { class: "btn btn-quiet btn-sm", onclick: () => this.resetDraft() }, "清空草稿，重新开始")));
  }

  renderChecks() {
    if (!this.checksEl) return;
    const list = completeness(this.draft);
    const done = list.filter((x) => x.ok).length;
    const pct = Math.round((done / list.length) * 100);
    clear(this.checksEl);
    this.checksEl.append(
      h("div", { class: "bw-check-head" },
        h("span", null, "简历完整度"),
        h("strong", null, `${done} / ${list.length}`),
        h("div", { class: "bw-bar", "aria-hidden": "true" }, h("i", { style: { width: `${pct}%` } }))),
      h("div", { class: "bw-check-rows" }, list.map((c) =>
        h("button", { class: "bw-check-row" + (c.ok ? " is-ok" : ""), onclick: () => this.go(CHECK_CHAPTER[c.id] || 1) },
          h("span", { class: "bw-check-dot" }, c.ok ? icon("check", 12) : ""),
          h("span", null, c.label),
          c.ok ? null : h("span", { class: "bw-check-hint" }, c.hint)))));
  }

  publishCard() {
    if (this.published) {
      const p = this.published;
      return h("div", { class: "bw-card bw-card-wide bw-ok" },
        h("div", { class: "bw-ok-head" }, icon("check", 18), h("h3", null, p.status === "published" ? "对话页已更新" : "已生成对话页（草稿）")),
        h("p", null, `已把「${p.name}」的简历、项目资料和名片写入知识库。`),
        h("div", { class: "bw-row" },
          h("a", { class: "btn btn-primary", href: `${p.studio_url}?tab=share` }, "去对话页检查并发布", icon("arrow", 15)),
          h("button", { class: "btn btn-ghost", onclick: () => this.go(1) }, "继续修改简历")),
        p.status !== "published" ? h("p", { class: "bw-hint" }, "对话页默认是草稿；在「回答与分享」里点发布，链接才能被 HR 打开。") : null);
    }
    const select = this.agentSelect = h("select", { class: "field" },
      h("option", { value: "" }, "新建一位候选人"),
      this.agents.map((a) => h("option", { value: a.id }, `${a.name}${a.title ? ` · ${a.title}` : ""}（${a.status === "published" ? "已发布" : "草稿"}）`)));
    return h("div", { class: "bw-card bw-card-wide" },
      h("h3", null, "发布成「履问」对话页"),
      h("p", null, "把这份简历同步到对话 agent 的知识库和名片，HR 打开链接可以直接提问。"),
      h("div", { class: "bw-publish-row" },
        select,
        h("button", { class: "btn btn-primary", onclick: (e) => this.publish(e.currentTarget) }, icon("arrow", 16), "生成对话页")),
      h("p", { class: "bw-hint" }, "新建的页面是草稿，生成后去「回答与分享」点发布，链接才会对外可见。"));
  }

  async publish(btn) {
    if (!this.draft.basic.name.trim()) {
      toast("先填上姓名");
      this.focusField("name");
      return;
    }
    const agentId = this.agentSelect?.value || null;
    if (agentId) {
      const a = this.agents.find((x) => x.id === agentId);
      if (!window.confirm(`会把「${a?.name || agentId}」的资料覆盖为这份简历，继续？`)) return;
    }
    btn.disabled = true;
    btn.textContent = "正在写入…";
    try {
      this.published = await api.post("/api/build/publish", { draft: this.draft, agent_id: agentId });
      this.renderSide({ keepScroll: true });
      toast("已生成对话页");
    } catch (err) {
      toast(err.message);
      btn.disabled = false;
      btn.textContent = "生成对话页";
    }
  }

  focusField(key) {
    if (this.chapter !== 1) this.go(1);
    setTimeout(() => {
      const el = this.panel.querySelector(`[data-field="${key}"]`);
      if (!el) return;
      el.scrollIntoView({ behavior: "smooth", block: "center" });
      el.focus({ preventScroll: true });
    }, 60);
  }

  // ------------------------------------------------------------ 公共字段
  field(label, value, onInput, { placeholder = "", type = "text", wide = false, key = "" } = {}) {
    return h("label", { class: "bw-field" + (wide ? " bw-wide" : "") },
      label ? h("span", null, label) : null,
      h("input", {
        class: "field", value: value || "", placeholder, type,
        dataset: key ? { field: key } : {},
        oninput: (e) => onInput(e.target.value),
      }));
  }

  area(label, value, onInput, { rows = 3, placeholder = "", wide = true } = {}) {
    return h("label", { class: "bw-field" + (wide ? " bw-wide" : "") },
      label ? h("span", null, label) : null,
      h("textarea", {
        class: "field", rows, value: value || "", placeholder,
        oninput: (e) => {
          e.target.rows = Math.min(9, Math.max(rows, e.target.value.split(/\r?\n/).length + 1));
          onInput(e.target.value);
        },
      }));
  }

  entryTools(kind, i) {
    const list = this.draft[kind];
    return h("div", { class: "bw-tools" },
      h("button", { class: "bw-icon", title: "上移", disabled: i === 0, onclick: () => this.moveEntry(kind, i, -1) }, icon("chevron", 15, "up")),
      h("button", { class: "bw-icon", title: "下移", disabled: i === list.length - 1, onclick: () => this.moveEntry(kind, i, 1) }, icon("chevron", 15)),
      h("button", { class: "bw-icon bw-danger", title: "删除", onclick: () => { list.splice(i, 1); this.renderSide({ keepScroll: true }); this.touch(); } }, icon("trash", 15)));
  }

  addEntry(kind) {
    const blank = kind === "projects"
      ? { name: "", period: "", role: "", bullets: [] }
      : { period: "", company: "", role: "", bullets: [] };
    this.draft[kind].push(blank);
    this.renderSide({ keepScroll: true });
    this.touch();
  }

  moveEntry(kind, i, delta) {
    const list = this.draft[kind];
    const j = i + delta;
    if (j < 0 || j >= list.length) return;
    [list[i], list[j]] = [list[j], list[i]];
    this.renderSide({ keepScroll: true });
    this.touch();
  }

  // ------------------------------------------------------------ 预览 / 保存
  renderPreview() {
    const has = hasContent(this.draft);
    this.sheet.innerHTML = renderResumeHTML(has ? this.draft : SAMPLE_RESUME, { placeholder: true, template: this.templateId });
    if (this.samplePill) this.samplePill.hidden = has;
    this.fitSummary();
    this.fit();
  }

  /** 总结末行太短时，收窄这一段的版心，避免「模型。」这种孤字压在一行。 */
  fitSummary() {
    const p = this.sheet.querySelector(".r-summary");
    const ref = p?.closest(".r-sec");
    if (!p || !ref) return;
    p.style.maxWidth = "";
    const refW = ref.getBoundingClientRect().width;
    if (refW < 100) return;
    const lastRatio = () => {
      const r = document.createRange();
      r.selectNodeContents(p);
      const rects = [...r.getClientRects()].filter((b) => b.width > 1);
      if (rects.length < 2) return 1;
      return rects[rects.length - 1].width / refW;
    };
    if (lastRatio() >= 0.1) return;
    let best = { width: "", ratio: lastRatio() };
    for (const width of [96, 92, 88, 84, 80, 76]) {
      p.style.maxWidth = `${width}%`;
      const ratio = lastRatio();
      if (ratio > best.ratio) best = { width: `${width}%`, ratio };
      if (ratio >= 0.14) break;
    }
    p.style.maxWidth = best.ratio >= 0.1 ? best.width : "";
  }

  fit() {
    if (!this.previewBody) return;
    const avail = Math.max(280, this.previewBody.clientWidth - 8);
    this.scale = Math.max(0.3, Math.min(1, avail / A4_WIDTH));
    this.sheet.style.transform = `scale(${this.scale})`;
    this.scaler.style.width = `${Math.round(A4_WIDTH * this.scale)}px`;
    this.scaler.style.height = `${Math.round(this.sheet.offsetHeight * this.scale)}px`;
    this.zoomLabel.textContent = `${Math.round(this.scale * 100)}%`;
    if (this.overflowEl) {
      const px = this.sheet.offsetHeight;
      const over = hasContent(this.draft) && px > A4_HEIGHT + 4;
      this.overflowEl.hidden = !over;
      if (over) this.overflowEl.textContent = `内容约 ${(px / A4_HEIGHT).toFixed(2)} 页，超过一页了——建议删掉几条次要要点，或压缩个人总结。`;
    }
  }

  touch() {
    this.renderPreview();
    this.renderChecks();
    this.saveSoon();
    this.coachSoon();
  }

  saveSoon() {
    clearTimeout(this.saveTimer);
    if (this.saveLabel) {
      this.saveLabel.textContent = "保存中…";
      this.saveLabel.classList.add("is-saving");
    }
    this.saveTimer = setTimeout(() => this.save(), 700);
  }

  async save() {
    if (this.saving) { this.queued = true; return; }
    this.saving = true;
    try {
      do {
        this.queued = false;
        const r = await api.put("/api/build/draft", { draft: this.draft });
        if (this.saveLabel) {
          this.saveLabel.textContent = `已保存 ${fmtClock(r.saved_at)}`;
          this.saveLabel.classList.remove("is-saving", "is-error");
        }
      } while (this.queued);
    } catch {
      if (this.saveLabel) {
        this.saveLabel.textContent = "保存失败";
        this.saveLabel.classList.remove("is-saving");
        this.saveLabel.classList.add("is-error");
      }
    } finally {
      this.saving = false;
    }
  }

  async resetDraft() {
    if (!window.confirm("清空当前简历和材料？已生成的对话页和 PDF 不受影响。")) return;
    clearTimeout(this.saveTimer);
    this.draft = emptyDraft();
    this.published = null;
    this.importError = null;
    this.importOpen = false;
    this.pending = {};
    this.pendingName = {};
    localStorage.removeItem(CHAPTER_KEY);
    this.renderPreview();
    this.go(0);
    try {
      await api.put("/api/build/draft", { draft: this.draft });
      if (this.saveLabel) this.saveLabel.textContent = "已保存";
    } catch {
      /* 下次编辑会重试 */
    }
    toast("已清空，可以开始新的一份");
  }

  // ------------------------------------------------------------ 导出
  async loadCss() {
    if (!this.cssText) this.cssText = await fetch("/static/build.css").then((r) => r.text());
    return this.cssText;
  }

  async pdfHtml() {
    const css = await this.loadCss();
    const name = safeName(this.draft.basic.name);
    // 用预览里已经排好的这一份（含孤行修正的行宽），保证 PDF 和看到的一致
    const article = this.sheet.querySelector(".resume")?.outerHTML || renderResumeHTML(this.draft);
    return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>${name} · 简历</title>` +
      `<style>${css}</style><style>body{margin:0;background:#fff}.resume{box-shadow:none;margin:0}</style></head>` +
      `<body>${article}</body></html>`;
  }

  async downloadPdf(btn) {
    if (!hasContent(this.draft)) {
      toast("先填写或上传简历，再导出");
      this.importOpen = true;
      this.go(0);
      return;
    }
    if (!this.draft.basic.name.trim()) {
      toast("先填上姓名，再导出");
      this.focusField("name");
      return;
    }
    const old = btn.textContent;
    btn.disabled = true;
    btn.textContent = "正在生成…";
    try {
      const html = await this.pdfHtml();
      const res = await fetch("/api/build/pdf", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ html }),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.detail || `PDF 生成失败（${res.status}）`);
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${safeName(this.draft.basic.name)}-简历.pdf`;
      document.body.append(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
      toast("PDF 已生成");
    } catch (err) {
      toast(err.message);
    } finally {
      btn.disabled = false;
      btn.textContent = old;
    }
  }

  print() {
    if (!hasContent(this.draft) || !this.draft.basic.name.trim()) {
      toast("先填好姓名和内容，再打印");
      return;
    }
    document.documentElement.classList.add("printing");
    window.print();
    setTimeout(() => document.documentElement.classList.remove("printing"), 800);
  }
}
