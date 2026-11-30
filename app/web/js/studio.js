// 主人模式抽屉：维护知识库资料、回答边界、分享链接，查看 HR 问了什么。
import { h, clear, icon, toast, copyText, fmtTime } from "./dom.js";
import { api } from "./api.js";
import { applyPageTheme } from "./chat.js";

const TABS = [["profile", "资料"], ["share", "回答与分享"], ["activity", "动态"]];
const STATUS_LABEL = { answered: "已回答", gap: "资料里没有", boundary: "不在这里公开", offtopic: "超出范围", ungrounded: "没有依据" };

const clone = (v) => JSON.parse(JSON.stringify(v ?? null));
// 新建候选人时自带的空白简历占位，上传或粘贴真正的简历时应该顶替它
const PLACEHOLDER = /^#\s*简历\s*\n\s*（把简历内容粘贴到这里/;
const DAY = 86_400_000;

export class Studio {
  /** opts: agentId, agents, llm, data, onSaved(payload) */
  constructor(opts) {
    this.id = opts.agentId;
    this.agents = opts.agents || [];
    this.llm = opts.llm || {};
    this.onSaved = opts.onSaved;
    this.tab = "profile";
    this.editing = null; // 正在编辑的资料下标；-1 表示新建
    this.ai = null;
    this.activity = null;
    this.setData(opts.data);
  }

  url(path = "") {
    return `/api/studio/agents/${this.id}${path}`;
  }

  setData(data) {
    this.data = data;
    this.card = clone(data.card || {});
    this.voice = data.voice;
    this.template = data.template || "classic";
    this.templates = data.templates || [{ id: "classic", name: "单栏经典 · ATS", description: "" }];
    this.theme = data.theme || "transcript";
    this.themes = data.themes || [
      { id: "transcript", name: "访谈笔录 · 纸墨直角（默认）" },
      { id: "paper", name: "纸墨松影 · 暖宣松绿" },
      { id: "tech", name: "精密科技 · 深曜石工程橙" },
      { id: "lumen", name: "夜航 · 深蓝青绿" },
    ];
    this.boundaries = { ...data.boundaries };
    this.questions = [...(data.suggested_questions || [])];
    this.share = {
      slug: data.share.slug,
      status: data.share.status,
      expires_at: data.share.expires_at || "",
    };
    this.sources = clone(data.sources || []);
    this.sourcesDirty = false;
    this.dirty = false;
    // 有效期下拉框的当前选项
    const exp = this.share.expires_at;
    let mode = "";
    if (exp) {
      const days = Math.ceil((new Date(exp.slice(0, 10)).getTime() - Date.now()) / DAY);
      mode = [7, 30, 90].includes(days) ? String(days) : "custom";
    }
    this.expiryMode = mode;
  }

  // ------------------------------------------------------------ 外壳
  mount() {
    this.title = h("h2", { class: "studio-title" }, "资料设置");
    this.body = h("div", { class: "studio-body" });
    this.tabsEl = h("div", { class: "tabs", role: "tablist" }, TABS.map(([key, label]) =>
      h("button", { class: "tab", role: "tab", dataset: { tab: key }, onclick: () => this.switchTab(key) }, label)));
    this.foot = h("div", { class: "studio-foot" });
    this.el = h(
      "aside", { class: "studio", "aria-label": "资料设置" },
      h("div", { class: "studio-head" }, this.title,
        this.agents.length > 1 ? h("select", { class: "field", style: { width: "auto", maxWidth: "150px", padding: "5px 8px", fontSize: "13px" },
          "aria-label": "切换候选人", onchange: (e) => { location.href = "/studio/" + e.target.value; } },
          this.agents.map((a) => h("option", { value: a.id, selected: a.id === this.id }, a.name))) : null,
        h("button", { class: "btn btn-ghost btn-sm", onclick: () => this.createAgent() }, icon("plus", 15), "新建"),
        h("button", { class: "icon-btn", title: "关闭", "aria-label": "关闭", onclick: () => this.close() }, icon("close"))),
      this.tabsEl,
      this.body,
      this.foot,
    );
    document.body.append(this.el);
    this.render();
    this.open();
  }

  async createAgent() {
    const name = prompt("新候选人的姓名");
    if (!name || !name.trim()) return;
    try {
      const data = await api.post("/api/studio/agents/create", { name: name.trim() });
      location.href = "/studio/" + data.id;
    } catch (err) {
      toast(err.message);
    }
  }

  open() {
    document.body.classList.add("studio-open");
    if (this.tab === "activity") this.loadActivity();
  }

  close() {
    document.body.classList.remove("studio-open");
  }

  toggle() {
    if (document.body.classList.contains("studio-open")) this.close();
    else this.open();
  }

  switchTab(key) {
    if (this.editing != null && !this.confirmDiscard()) return;
    this.tab = key;
    this.render();
    if (key === "activity") this.loadActivity();
  }

  confirmDiscard() {
    this.editing = null;
    return true;
  }

  render() {
    for (const b of this.tabsEl.children) b.classList.toggle("is-active", b.dataset.tab === this.tab);
    clear(this.body);
    if (this.tab === "profile") this.body.append(this.renderProfile());
    else if (this.tab === "share") this.body.append(this.renderShare());
    else this.body.append(this.renderActivityShell());
    this.renderFoot();
  }

  renderFoot() {
    clear(this.foot);
    if (this.tab === "activity") return;
    if (this.dirty) this.foot.append(h("span", { class: "foot-note" }, "有还没保存的修改"));
    this.foot.append(h("button", { class: "btn btn-primary", disabled: this.saving, onclick: () => this.save() },
      this.saving ? icon("loader", 16, "spin") : null, "保存"));
  }

  sec(title, sub, ...children) {
    return h("section", { class: "sec" },
      h("h3", { class: "sec-title" }, title, sub ? h("small", null, sub) : null),
      ...children);
  }

  text(label, value, onInput, props = {}) {
    return h("div", null,
      label ? h("label", { class: "label" }, label) : null,
      h("input", { class: "field", value: value ?? "", onInput: (e) => { onInput(e.target.value); this.mark(); }, ...props }));
  }

  area(label, value, onInput, props = {}) {
    return h("div", null,
      label ? h("label", { class: "label" }, label) : null,
      h("textarea", { class: "field", onInput: (e) => { onInput(e.target.value); this.mark(); }, ...props }, value ?? ""));
  }

  mark() {
    if (!this.dirty) {
      this.dirty = true;
      this.renderFoot();
    }
  }

  // ------------------------------------------------------------ 资料
  renderProfile() {
    const c = this.card;
    const lines = (s) => String(s || "").split(/\r?\n/).map((x) => x.trim()).filter(Boolean);
    return h(
      "div", null,
      this.sec("名片", "HR 打开页面最先看到的内容",
        h("div", { class: "grid2" },
          this.text("姓名", c.name, (v) => (c.name = v)),
          this.text("职位", c.title, (v) => (c.title = v)),
          this.text("城市", c.location, (v) => (c.location = v)),
          this.text("经验", c.years, (v) => (c.years = v), { placeholder: "如：5 年经验" })),
        this.area("简介", c.summary, (v) => (c.summary = v), { rows: 3, placeholder: "一两句话：做过什么、正在找什么机会" }),
        this.area("亮点（每行一条）", (c.highlights || []).join("\n"), (v) => (c.highlights = lines(v)), { rows: 3 }),
        this.area("基本信息（每行一条，写成「标签：内容」）",
          (c.facts || []).map((f) => `${f.label}：${f.value}`).join("\n"),
          (v) => (c.facts = lines(v).map((l) => { const i = l.search(/[：:]/); return i < 0 ? { label: l, value: "" } : { label: l.slice(0, i).trim(), value: l.slice(i + 1).trim() }; })),
          { rows: 3 }),
        this.text("技能（用逗号分隔）", (c.skills || []).join("、"), (v) => (c.skills = v.split(/[、,，\s]+/).map((x) => x.trim()).filter(Boolean))),
        h("div", { class: "row-end" },
          h("button", { class: "btn btn-ghost", disabled: this.ai?.loading, onclick: () => this.aiExtract() },
            this.ai?.loading ? icon("loader", 16, "spin") : icon("sparkles", 16),
            this.ai?.loading ? "正在读简历…" : "用 AI 从简历整理名片")),
        this.ai && !this.ai.loading ? this.aiResult() : null,
      ),
      this.sec("简历与资料", `${this.data.stats.docs} 份资料 · ${this.data.stats.chunks} 个可引用片段`,
        h("p", { class: "sec-sub" }, "HR 的回答只从这里出。实证优先：如有 GitHub 源码、PR、在线项目实例（Demo）、压测报告或公开演讲链接，请尽可能用 [名称](https://...) 写入资料中，AI 回答与页边证据会自动优先引用并提供可核验链接。"),
        h("a", { class: "studio-build-link", href: "/studio" },
          icon("sparkles", 15),
          h("span", null, h("strong", null, "在简历工作台里编辑"), "逐段引导、实时预览 A4、导出 PDF，也能直接生成对话页"),
          icon("arrow", 14)),
        ...this.sources.map((s, i) => (this.editing === i ? this.docEditor(i) : this.docRow(s, i))),
        this.editing === -1 ? this.docEditor(-1) : null,
        h("div", { class: "row", style: { marginTop: "12px" } },
          h("button", { class: "btn btn-ghost btn-sm", onclick: () => { this.editing = -1; this.render(); } }, icon("plus", 15), "添加资料"),
          this.uploadButton()),
      ),
      this.sec("建议问题", "显示在对话开头的快捷提问，每行一条",
        this.area(null, this.questions.join("\n"), (v) => (this.questions = lines(v)), { rows: 5 })),
    );
  }

  docRow(s, i) {
    return h("div", { class: "doc", role: "button", tabindex: 0, onclick: () => { this.editing = i; this.render(); },
      onkeydown: (e) => { if (e.key === "Enter") { this.editing = i; this.render(); } } },
      h("span", { class: "doc-name" }, s.filename.replace(/\.md$/i, "")),
      h("span", { class: "doc-meta" }, `${s.content.length} 字`),
      icon("edit", 15),
    );
  }

  docEditor(i) {
    const s = i >= 0 ? this.sources[i] : this.pendingDoc || { filename: "", content: "" };
    const name = h("input", { class: "field", value: s.filename.replace(/\.md$/i, ""), placeholder: "资料名称，如：项目：推荐系统",
      onInput: (e) => { s.filename = e.target.value.trim() + ".md"; } });
    const content = h("textarea", { class: "field code", placeholder: "# 标题\n\n## 小节\n内容…", onInput: (e) => { s.content = e.target.value; } }, s.content);
    const commit = () => {
      if (!s.content.trim()) return toast("内容是空的，写点什么再保存");
      s.filename = (s.filename || (i >= 0 ? this.sources[i].filename : `资料-${this.sources.length + 1}.md`)).replace(/\.md$/i, "") + ".md";
      if (i < 0) this.sources.push(s);
      this.sourcesDirty = true;
      this.editing = null;
      this.pendingDoc = null;
      this.mark();
      this.render();
    };
    const remove = () => {
      if (!confirm(`删除「${s.filename.replace(/\.md$/i, "")}」？保存后生效。`)) return;
      this.sources.splice(i, 1);
      this.sourcesDirty = true;
      this.editing = null;
      this.mark();
      this.render();
    };
    return h("div", { class: "doc-editor" },
      name,
      h("label", { class: "label" }, "内容"),
      content,
      h("div", { class: "row-end" },
        i >= 0 ? h("button", { class: "btn btn-quiet btn-sm btn-danger", onclick: remove }, "删除") : null,
        h("button", { class: "btn btn-ghost btn-sm", onclick: () => { this.editing = null; this.pendingDoc = null; this.render(); } }, "取消"),
        h("button", { class: "btn btn-primary btn-sm", onclick: commit }, "完成"),
      ),
    );
  }

  uploadButton() {
    const input = h("input", { type: "file", class: "sr", accept: ".md,.markdown,.txt,.docx,.pdf" });
    const btn = h("button", { class: "btn btn-ghost btn-sm", onclick: () => input.click() }, icon("upload", 15), "上传文件");
    input.addEventListener("change", async () => {
      const file = input.files?.[0];
      if (!file) return;
      clear(btn).append(icon("loader", 15, "spin"), "正在读取…");
      btn.disabled = true;
      try {
        const fd = new FormData();
        fd.append("file", file);
        const r = await api.upload(this.url("/upload"), fd);
        const doc = { filename: r.filename, content: r.text.trim() };
        const slot = this.sources.findIndex((s) => PLACEHOLDER.test(s.content.trim()));
        if (slot >= 0) this.sources[slot] = doc;
        else this.sources.push(doc);
        this.sourcesDirty = true;
        this.editing = slot >= 0 ? slot : this.sources.length - 1;
        this.mark();
        this.render();
        toast(`已读取 ${file.name}`);
      } catch (err) {
        toast(err.message, 5000);
      }
      btn.disabled = false;
      input.value = "";
    });
    return h("span", null, input, btn);
  }

  async aiExtract() {
    this.ai = { loading: true };
    this.render();
    try {
      // 用编辑区里的第一份资料（可能还没保存到磁盘），没有的话服务端会去读已保存的
      const first = this.sources.find((s) => !PLACEHOLDER.test(s.content.trim()) && s.content.trim()) || this.sources[0];
      const r = await api.post(this.url("/extract"), first?.content?.trim() ? { text: first.content } : {});
      this.ai = { loading: false, markdown: r.markdown || "", card: r.card || {}, questions: r.suggested_questions || [] };
    } catch (err) {
      this.ai = null;
      toast(err.message, 6000);
    }
    this.render();
  }

  aiResult() {
    const a = this.ai;
    const ta = h("textarea", { class: "field", onInput: (e) => (a.markdown = e.target.value) }, a.markdown);
    return h("div", { class: "ai-result" },
      h("h4", null, "AI 整理结果"),
      h("p", null, `名片：${a.card.name || "—"}，${a.card.title || "—"}。${a.card.summary || ""} 下面是整理后的简历，可以改；点「填入」后记得保存。`),
      ta,
      h("div", { class: "row-end" },
        h("button", { class: "btn btn-ghost btn-sm", onclick: () => { this.ai = null; this.render(); } }, "放弃"),
        h("button", { class: "btn btn-primary btn-sm", onclick: () => this.applyAi() }, "填入名片和简历")),
    );
  }

  applyAi() {
    const a = this.ai;
    if (a.markdown.trim()) {
      const slot = this.sources.findIndex((s) => PLACEHOLDER.test(s.content.trim()));
      const at = slot >= 0 ? slot : 0;
      this.sources[at] = { filename: this.sources[at]?.filename || "01-简历.md", content: a.markdown.trim() };
      this.sourcesDirty = true;
    }
    // 只覆盖 AI 真的填了的字段，空值不动原来手写的内容
    const merged = { ...this.card };
    for (const [k, v] of Object.entries(a.card)) {
      if (Array.isArray(v) ? v.length : String(v || "").trim()) merged[k] = v;
    }
    this.card = merged;
    if (a.questions.length) this.questions = a.questions;
    this.ai = null;
    this.mark();
    this.render();
    toast("已填入，检查一下再点保存");
  }

  // ------------------------------------------------------------ 回答与分享
  renderShare() {
    const b = this.boundaries;
    const status = this.share.status;
    const statusText = {
      published: ["已发布", "HR 打开链接就能提问"],
      paused: ["已暂停", "HR 打开会看到「链接已暂停」，恢复后继续可用"],
      draft: ["还没发布", "只有你在主人模式里能看到对话"],
    }[status];
    const url = h("input", { class: "field", readonly: true, value: this.data.share_url, style: { flex: "1", width: "auto", minWidth: 0 }, onclick: (e) => e.target.select() });
    const expiry = h("select", { class: "field", onchange: (e) => { this.expiryMode = e.target.value; this.share.expires_at = this.expiryDate(e.target.value); this.mark(); } },
      [["", "永久有效"], ["7", "7 天"], ["30", "30 天"], ["90", "90 天"], ["custom", "自定义日期"]].map(([v, l]) =>
        h("option", { value: v, selected: v === this.expiryMode }, l)));
    const publish = h("button", { class: "btn " + (status === "published" ? "btn-ghost" : "btn-primary"), onclick: () => this.publish(status === "published" ? "paused" : "published") },
      status === "published" ? "暂停分享" : "发布");
    return h(
      "div", null,
      this.sec("说话方式", "决定回答用「我」还是第三人称",
        this.radioRow("first_person", "第一人称", "像本人在回答：「我做过推荐召回」"),
        this.radioRow("assistant", "第三人称", "像助理在介绍：「他做过推荐召回」")),
      this.sec("不在这里回答", "关掉的项目，页面会请 HR 留下联系方式，不给任何数字",
        this.switchRow("salary", "期望薪资", "资料里写了也不回答", b.salary !== "deflect"),
        this.switchRow("contact", "联系方式", "关掉后电话、邮箱、微信会被打码", b.contact === "public"),
        this.switchRow("availability", "到岗时间", "关掉后转到私下沟通", b.availability !== "deflect")),
      this.sec("发布页视觉主题", "切换对外发布页的前端视觉模板（选择即实时预览，保存后生效）",
        h("label", { class: "label" }, "当前主题"),
        h("select", {
          class: "field",
          "aria-label": "选择发布页视觉主题",
          onchange: (e) => {
            this.theme = e.target.value;
            applyPageTheme(this.theme);
            this.mark();
          },
        }, this.themes.map((t) => h("option", { value: t.id, selected: t.id === this.theme }, t.name))),
        h("p", { class: "sec-sub", style: { marginTop: "6px" } }, "内置访谈笔录、纸墨松影、精密科技与夜航 4 套主题模板（位于 web/themes/）。")),
      this.sec("简历 PDF 模板", "决定对外发布页点击「完整简历 PDF」时的排版样式",
        h("label", { class: "label" }, "当前模板"),
        h("select", {
          class: "field",
          "aria-label": "选择简历 PDF 模板",
          onchange: (e) => { this.template = e.target.value; this.mark(); },
        }, this.templates.map((t) => h("option", { value: t.id, selected: t.id === this.template }, `${t.name} (${t.id})`))),
        h("p", { class: "sec-sub", style: { marginTop: "6px" } }, "已预留可替换模板接口（GET /api/templates）。后续在后端注册新模板后会自动出现在此列表，保存后发布页 PDF 立即切换。")),
      this.sec("分享链接", null,
        h("p", { class: "sec-sub" }, `${statusText[0]}：${statusText[1]}`),
        h("label", { class: "label" }, "链接"),
        h("div", { class: "row" }, url,
          h("button", { class: "icon-btn", title: "复制链接", "aria-label": "复制链接", onclick: async () => { if (await copyText(url.value)) toast("链接已复制"); } }, icon("copy")),
          h("a", { class: "icon-btn", href: this.data.share_url, target: "_blank", rel: "noopener", title: "打开访客页面", "aria-label": "打开访客页面" }, icon("external"))),
        this.text("链接名（只能用小写字母、数字和连字符）", this.share.slug, (v) => (this.share.slug = v.trim().toLowerCase()), { spellcheck: false }),
        h("label", { class: "label" }, "有效期"),
        expiry,
        this.expiryMode === "custom" ? this.text(null, this.share.expires_at, (v) => (this.share.expires_at = v), { type: "date" }) : null,
        h("div", { class: "row-end" }, publish),
      ),
    );
  }

  expiryDate(mode) {
    if (!mode || mode === "custom") return this.share.expires_at;
    const d = new Date(Date.now() + Number(mode) * DAY);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  }

  radioRow(value, title, desc) {
    const id = "voice-" + value;
    return h("label", { class: "radio-row", for: id },
      h("input", { type: "radio", name: "voice", id, checked: this.voice === value, onchange: () => { this.voice = value; this.mark(); } }),
      h("span", { class: "sw-text" }, h("div", { class: "sw-title" }, title), h("div", { class: "sw-desc" }, desc)),
    );
  }

  switchRow(key, title, desc, on) {
    const input = h("input", { type: "checkbox", checked: on, onchange: (e) => {
      this.boundaries[key] = key === "contact" ? (e.target.checked ? "public" : "private") : (e.target.checked ? "answer" : "deflect");
      this.mark();
    } });
    return h("div", { class: "switch-row" },
      h("span", { class: "sw-text" }, h("div", { class: "sw-title" }, title), h("div", { class: "sw-desc" }, desc)),
      h("span", { class: "switch" }, input, h("i")),
    );
  }

  async publish(status) {
    this.share.status = status;
    await this.save();
  }

  // ------------------------------------------------------------ 动态
  renderActivityShell() {
    const shell = h("div", null, h("div", { class: "empty" }, "正在加载…"));
    this.activityEl = shell;
    return shell;
  }

  async loadActivity() {
    try {
      this.activity = await api.get(this.url("/activity"));
    } catch (err) {
      toast(err.message);
      return;
    }
    if (this.tab !== "activity" || !this.activityEl) return;
    const a = this.activity;
    clear(this.activityEl);

    const hr = a.questions.filter((q) => q.channel !== "studio");
    const mine = a.questions.length - hr.length;
    const badge = (q) => h("span", { class: "badge" + (q.status === "gap" ? " gap" : q.status === "boundary" ? " boundary" : "") }, STATUS_LABEL[q.status] || "已回答");
    const questions = hr.length
      ? h("div", null,
        hr.map((q) => h("div", { class: "act" }, h("div", { class: "act-q" }, q.content), h("div", { class: "act-meta" }, fmtTime(q.created_at), badge(q)))),
        mine ? h("p", { class: "sec-sub", style: { marginTop: "12px" } }, `另有 ${mine} 条是你自己在主人模式里测试的，没有计入。`) : null)
      : h("div", { class: "empty" }, "还没有 HR 提问。把分享链接发出去后，对方问过的每一句话都会出现在这里。");

    const gaps = a.gaps.filter((g) => g.status !== "ignored");
    const gapList = gaps.length
      ? gaps.map((g) => h("div", { class: "act" },
        h("div", { class: "act-q" }, g.question),
        h("div", { class: "act-meta" }, fmtTime(g.created_at),
          g.channel === "studio" ? h("span", { class: "badge mine" }, "你测试的") : null,
          h("span", { class: "badge" + (g.status === "resolved" ? "" : " gap") }, g.status === "resolved" ? "已补充" : "待补充"),
          h("span", { class: "act-actions" },
            g.status === "open" ? h("button", { class: "btn btn-ghost btn-sm", onclick: () => this.supplement(g) }, "去补充") : null,
            h("button", { class: "btn btn-quiet btn-sm", onclick: () => this.setGap(g, "ignored") }, "忽略")))))
      : h("div", { class: "empty" }, "目前没有被问倒的问题。");

    const leads = a.leads.length
      ? a.leads.map((l) => h("div", { class: "act" },
        h("div", { class: "act-q" }, [l.name, l.contact].filter(Boolean).join("　")),
        l.note ? h("div", { class: "act-meta", style: { color: "var(--ink-soft)" } }, l.note) : null,
        h("div", { class: "act-meta" }, fmtTime(l.created_at))))
      : h("div", { class: "empty" }, "还没有人留下联系方式。");

    this.activityEl.append(
      this.sec("HR 问过的问题", `${hr.length} 条`, questions),
      this.sec("资料里没有的问题", "补一条资料，下次就能答上", gapList),
      this.sec("留下的联系方式", "", leads),
    );
  }

  supplement(gap) {
    this.tab = "profile";
    this.editing = -1;
    this.render();
    this.pendingDoc = { filename: `补充：${gap.question.slice(0, 18)}`, content: `# 补充：${gap.question}\n\n` };
    toast("写好答案后点「完成」，再保存");
  }

  async setGap(gap, status) {
    try {
      await api.post(this.url(`/gaps/${gap.id}`), { status });
      gap.status = status;
      await this.loadActivity();
    } catch (err) {
      toast(err.message);
    }
  }

  // ------------------------------------------------------------ 保存
  async save() {
    if (this.saving) return;
    this.saving = true;
    this.renderFoot();
    try {
      let payload = await api.put(this.url(), {
        card: this.card, voice: this.voice, boundaries: this.boundaries,
        suggested_questions: this.questions, share: this.share, template: this.template, theme: this.theme,
      });
      if (this.sourcesDirty) payload = await api.put(this.url("/sources"), { sources: this.sources });
      const wasPublished = this.data.share.status;
      this.setData(payload);
      this.render();
      this.onSaved?.(payload);
      if (wasPublished !== payload.share.status) toast(payload.share.status === "published" ? "已发布，链接可以访问了" : "已暂停分享");
      else toast(`已保存，知识库现在是 ${payload.stats.chunks} 个片段`);
    } catch (err) {
      toast(err.message, 6000);
    } finally {
      this.saving = false;
      this.renderFoot();
    }
  }
}
