// 访谈笔录：HR 对话页。
// 左侧是案卷封面（候选人简历信息，常驻）；右侧是一份竖向延伸的访谈笔录：
// 逐行编号、问/答格式、每条回答的出处钉在右侧页边，输入框就是笔录的下一行。
import { h, clear, icon, toast, copyText } from "./dom.js";
import { api, streamChat } from "./api.js";
import { renderRich, plainText, renderResumeDoc } from "./markdown.js";

const STATUS = {
  gap: "资料未覆盖",
  boundary: "未公开",
  offtopic: "超出范围",
  ungrounded: "未标出处",
};
const COARSE = typeof matchMedia === "function" && matchMedia("(pointer: coarse)").matches;
const NUM_RE = /(\d+(?:\.\d+)?\s*(?:%|万|亿|倍|人|年|个月|周|天|ms|秒|次|个|条|套)?)/g;
let seq = 0;

/** 把一条成果拆成「事」和「结果」两段，结果里的数字加粗。 */
function splitResult(text) {
  const s = String(text || "").trim();
  const i = s.search(/[，,；;·]/);
  const head = i > 0 ? s.slice(0, i).trim() : s;
  const tail = i > 0 ? s.slice(i + 1).trim() : "";
  return { head, tail };
}

const LINK_RE = /\[([^\]\n]{1,100})\]\((https?:\/\/[^\s)"']+)\)/g;

function withNumbers(text) {
  const frag = document.createDocumentFragment();
  const s = String(text || "");
  let pos = 0;
  const appendNums = (seg) => {
    let last = 0;
    for (const m of seg.matchAll(NUM_RE)) {
      if (m.index > last) frag.append(seg.slice(last, m.index));
      frag.append(h("b", { class: "tx-num" }, m[0]));
      last = m.index + m[0].length;
    }
    if (last < seg.length) frag.append(seg.slice(last));
  };
  for (const m of s.matchAll(LINK_RE)) {
    if (m.index > pos) appendNums(s.slice(pos, m.index));
    frag.append(h("a", { class: "tx-ev-link", href: m[2], target: "_blank", rel: "noopener" }, `${m[1]} ↗`));
    pos = m.index + m[0].length;
  }
  if (pos < s.length) appendNums(s.slice(pos));
  return frag;
}

function today() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

export function applyPageTheme(theme) {
  const id = ["transcript", "paper", "tech", "lumen"].includes(theme) ? theme : "transcript";
  document.documentElement.dataset.theme = id;
  document.body.dataset.theme = id;
  let link = document.getElementById("luwen-theme-css");
  if (id === "tech" || id === "lumen") {
    if (!link) {
      link = document.createElement("link");
      link.id = "luwen-theme-css";
      link.rel = "stylesheet";
      document.head.append(link);
    }
    const href = `/static/themes/${id}.css`;
    if (!link.href.endsWith(href)) link.href = href;
  } else if (link) {
    link.remove();
  }
}

export class ChatApp {
  /**
   * opts: profile, mode("visitor"|"studio"), chatUrl, leadUrl, resumeUrl, storeKey,
   *       onOpenStudio(), onOpenResume(), onLead(), onTurn()
   */
  constructor(root, opts) {
    this.root = root;
    this.opts = opts;
    this.mode = opts.mode || "visitor";
    this.storeKey = opts.storeKey;
    this.messages = [];
    this.busy = false;
    this.controller = null;
    this.sessionId = null;
    this.startedAt = today();
    this.jdOpen = false;
    this.leadOpen = false;
    this._resumeCache = null;
    this._numberQueued = false;
    this.setProfile(opts.profile);
    this._onKey = (e) => {
      if (e.key !== "Escape") return;
      if (this.annex) this.closeAnnex();
      else if (this.el?.classList.contains("is-cover-open")) this.toggleCover(false);
    };
  }

  setProfile(profile) {
    this.profile = profile || {};
    this.card = this.profile.card || {};
    this.resume = this.profile.resume || {};
    this.evidence = this.profile.evidence || [];
    this.name = this.card.name || this.resume.basic?.name || "候选人";
    applyPageTheme(this.profile.theme || "transcript");
    this._resumeCache = null;
    document.title = `${this.name} · 访谈笔录 · 履问`;
    if (this.el) {
      this.renderCover();
      this.renderMobileHead();
      this.renderLog(false);
    }
  }

  get kb() {
    const kb = this.profile.kb || {};
    return { docs: kb.docs || kb.documents || 0, chunks: kb.chunks || 0 };
  }

  // ------------------------------------------------------------ 外壳
  mount() {
    document.body.classList.add("tx-page");
    this.cover = h("aside", { class: "tx-cover", "aria-label": "候选人案卷" });
    this.mhead = h("header", { class: "tx-mhead" });
    this.head = h("div", { class: "tx-head" });
    this.log = h("div", { class: "tx-log", role: "log", "aria-live": "polite" });
    this.threadInner = this.log;

    this.input = h("textarea", {
      rows: 1,
      maxlength: 2400,
      placeholder: "写下你想问的…",
      "aria-label": "输入问题",
      oninput: () => this.autosize(),
      onkeydown: (e) => {
        if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !COARSE) {
          e.preventDefault();
          this.submit();
        }
      },
    });
    this.sendBtn = h("button", { class: "tx-send", type: "button", onclick: () => (this.busy ? this.stop() : this.submit()) });
    this.nextLn = h("span", { class: "tx-ln-next", "aria-hidden": "true" });
    this.suggest = h("div", { class: "tx-suggest" });
    this.compose = h("div", { class: "tx-compose" },
      h("div", { class: "tx-row tx-row-compose" },
        h("div", { class: "tx-gut" }, this.nextLn),
        h("div", { class: "tx-cell" },
          h("div", { class: "tx-say" },
            h("span", { class: "tx-tag" }, "问："),
            h("div", { class: "tx-field" }, this.input, this.sendBtn)),
          this.suggest),
        h("div", { class: "tx-margin" })));

    this.sheet = h("div", { class: "tx-sheet" }, this.head, this.log);
    this.main = h("main", { class: "tx-main", id: "thread" }, this.mhead, this.sheet, this.compose);
    this.main.addEventListener("click", (e) => this.onLogClick(e));
    this.el = h("div", { class: "tx" + (this.mode === "studio" ? " is-studio" : "") },
      h("div", { class: "tx-scrim", onclick: () => this.toggleCover(false) }),
      this.cover, this.main);
    this.root.append(this.el);
    document.addEventListener("keydown", this._onKey);

    this.restore();
    this.renderCover();
    this.renderMobileHead();
    this.renderHead();
    this.renderLog(false);
    this.updateComposer();
    this.ro = new ResizeObserver(() => this.queueNumber());
    this.ro.observe(this.sheet);
    requestAnimationFrame(() => this.scroll(true));
  }

  titleLine() {
    const c = this.card;
    return [c.title, c.years, c.location].filter(Boolean).join(" · ");
  }

  // ------------------------------------------------------------ 左侧案卷（完整简历 + 预留槽位）
  slot(text, onEdit) {
    if (this.mode === "studio") {
      return h("button", {
        class: "tx-slot is-editable",
        type: "button",
        onclick: onEdit || this.opts.onOpenStudio || (() => { location.href = "/studio"; }),
      }, `+ ${text}`);
    }
    return h("p", { class: "tx-slot" }, text);
  }

  coverSection(title, children, { emptyText = "", editTarget = null } = {}) {
    const items = (Array.isArray(children) ? children : [children]).filter(Boolean);
    const hasBody = items.length > 0;
    if (!hasBody && !emptyText) return null;
    const isOwner = this.mode === "studio";
    const openEdit = editTarget || this.opts.onOpenStudio || (() => { location.href = "/studio"; });
    return h("section", { class: "tx-sec" },
      h("div", { class: "tx-sec-head" },
        h("h2", { class: "tx-sec-title" }, title),
        isOwner ? h("button", { class: "tx-sec-edit", type: "button", onclick: openEdit }, "编辑") : null),
      hasBody ? items : this.slot(emptyText, openEdit));
  }

  renderCover() {
    const c = this.card || {};
    const r = this.resume || {};
    const b = r.basic || {};
    const o = r.objective || {};
    const kb = this.kb;
    const isOwner = this.mode === "studio";
    const results = (c.highlights || []).slice(0, 3);
    const summary = r.summary || c.summary || "";
    const exps = r.experiences || [];
    const projs = r.projects || [];
    const edus = r.education || [];
    const skillGroups = r.skills || [];
    const extras = r.extras || [];

    // 合并档案行：求职意向 + 名片档案 + 个人链接
    const factRows = [];
    const pushFact = (label, val) => {
      if (val && !factRows.some((x) => x.label === label)) factRows.push({ label, value: val });
    };
    if (o.roles) pushFact("意向岗位", o.roles);
    if (o.city) pushFact("期望城市", o.city);
    if (o.availability) pushFact("到岗时间", o.availability);
    for (const f of c.facts || []) {
      if (f.label && f.value) pushFact(f.label, f.value);
    }
    if (b.links) pushFact("个人链接", b.links);

    const openEdit = this.opts.onOpenStudio || (() => { location.href = "/studio"; });
    const openWorkbench = this.opts.onOpenResume || (() => { location.href = "/studio"; });

    const scrollBody = h("div", { class: "tx-cover-scroll" },
      // 1. 身份与个人总结
      h("div", { class: "tx-id" },
        h("h1", { class: "tx-name" }, this.name),
        this.titleLine()
          ? h("p", { class: "tx-role" }, this.titleLine())
          : this.slot("填写目标职位、工作年限与所在城市", openEdit),
        summary
          ? h("p", { class: "tx-summary" }, summary)
          : this.slot("填写个人总结（2–3 句话概括经验与方向）", openEdit)),

      // 2. 求职意向与基本档案
      this.coverSection("求职意向与档案", [
        factRows.length
          ? h("dl", { class: "tx-facts" }, factRows.flatMap((f) => {
              const parts = /^https?:\/\//i.test(f.value)
                ? f.value.split(/\s*[·,，]\s*/).filter(Boolean).flatMap((u, idx) => [
                    idx ? " · " : null,
                    /^https?:\/\//i.test(u)
                      ? h("a", { class: "tx-ev-link", href: u, target: "_blank", rel: "noopener" }, u.replace(/^https?:\/\//i, ""))
                      : u,
                  ])
                : f.value;
              return [h("dt", null, f.label), h("dd", null, parts)];
            }))
          : null,
        !b.links && isOwner ? this.slot("补充个人链接 / GitHub / 作品集", openWorkbench) : null,
      ], { emptyText: "填写目标岗位、期望城市、学历与个人链接", editTarget: openWorkbench }),

      // 3. 核心成果
      this.coverSection("核心成果", results.length
        ? h("ol", { class: "tx-results", "aria-label": "核心成果" }, results.map((item, i) => {
            const { head, tail } = splitResult(item);
            return h("li", { class: `tx-result w${i + 1}` },
              h("span", { class: "tx-result-head" }, head),
              tail ? h("span", { class: "tx-result-tail" }, withNumbers(tail)) : null);
          }))
        : null, { emptyText: "提炼 3 条带量化指标的代表成果", editTarget: openEdit }),

      // 3b. 开源与项目实证（GitHub / 在线实例 / PR / 公开演讲 / 压测报告）
      this.coverSection("开源与项目实证", [
        this.evidence?.length
          ? h("ul", { class: "tx-ev-list", "aria-label": "可核验外部实证" }, this.evidence.slice(0, 8).map((ev) =>
              h("li", { class: "tx-ev-row" },
                h("span", { class: `tx-ev-tag is-${ev.type || "link"}` }, ev.type_label || "链接"),
                h("a", { class: "tx-ev-link", href: ev.url, target: "_blank", rel: "noopener" }, `${ev.label} ↗`))))
          : null,
        isOwner
          ? this.slot("有 GitHub 源码 / 在线实例 / PR / 公开演讲请尽可能补充（AI 回答会优先引用佐证）", openEdit)
          : null,
      ], { emptyText: "强烈建议补充：GitHub 源码、在线项目实例、PR 或公开演讲（有则尽可能提供）", editTarget: openEdit }),

      // 4. 工作经历
      this.coverSection("工作经历", exps.length
        ? h("div", { class: "tx-timeline" }, exps.map((e) =>
            h("article", { class: "tx-entry" },
              h("div", { class: "tx-entry-top" },
                h("strong", { class: "tx-entry-org" }, e.company || "未填写公司"),
                e.period ? h("span", { class: "tx-entry-period" }, e.period) : null),
              e.role ? h("p", { class: "tx-entry-role" }, e.role) : null,
              e.bullets?.length
                ? h("ul", { class: "tx-entry-bullets" }, e.bullets.slice(0, 4).map((line) => h("li", null, withNumbers(line))))
                : null)))
        : null, { emptyText: "按时间倒序添加公司、职位与主要职责", editTarget: openWorkbench }),

      // 5. 项目经历
      this.coverSection("项目经历", projs.length
        ? h("div", { class: "tx-timeline" }, projs.map((p) =>
            h("article", { class: "tx-entry" },
              h("div", { class: "tx-entry-top" },
                h("strong", { class: "tx-entry-org" }, p.name || "未命名项目"),
                p.period ? h("span", { class: "tx-entry-period" }, p.period) : null),
              p.role ? h("p", { class: "tx-entry-role" }, p.role) : null,
              p.bullets?.length
                ? h("ul", { class: "tx-entry-bullets" }, p.bullets.slice(0, 3).map((line) => h("li", null, withNumbers(line))))
                : null)))
        : null, { emptyText: "补充代表项目（背景 / 方案 / 量化结果）", editTarget: openWorkbench }),

      // 6. 教育背景
      this.coverSection("教育背景", edus.length
        ? h("div", { class: "tx-timeline" }, edus.map((e) =>
            h("article", { class: "tx-entry tx-entry-compact" },
              h("div", { class: "tx-entry-top" },
                h("strong", { class: "tx-entry-org" }, e.school || "未填写院校"),
                e.period ? h("span", { class: "tx-entry-period" }, e.period) : null),
              (e.major || e.degree)
                ? h("p", { class: "tx-entry-role" }, [e.major, e.degree].filter(Boolean).join(" · "))
                : null)))
        : null, { emptyText: "添加院校、专业、学历与起止时间", editTarget: openWorkbench }),

      // 7. 专业技能
      this.coverSection("专业技能", skillGroups.length
        ? h("dl", { class: "tx-skill-dl" }, skillGroups.flatMap((s) => [
            h("dt", null, s.label || "技能"),
            h("dd", null, s.value),
          ]))
        : (c.skills?.length ? h("p", { class: "tx-skills" }, c.skills.slice(0, 14).join(" · ")) : null),
        { emptyText: "按类别列出编程语言、框架、工具与语言能力", editTarget: openWorkbench }),

      // 8. 其他 / 证书与分享
      this.coverSection("其他与公开分享", extras.length
        ? h("ul", { class: "tx-entry-bullets tx-extras" }, extras.map((x) => h("li", null, x)))
        : null, { emptyText: "预留位置：证书、开源贡献、公开演讲或个人爱好", editTarget: openWorkbench }),
    );

    clear(this.cover);
    this.cover.append(
      h("div", { class: "tx-brand" },
        h("span", { class: "tx-brand-mark" }, "履问"),
        h("span", { class: "tx-brand-sub" }, isOwner ? "主人预览" : "候选人简历"),
        h("button", { class: "tx-cover-close", type: "button", "aria-label": "收起简历", onclick: () => this.toggleCover(false) }, icon("close", 18))),
      scrollBody,
      h("div", { class: "tx-cover-foot" },
        h("div", { class: "tx-links" },
          (this.opts.pdfUrl || this.opts.resumeUrl)
            ? h("button", { class: "tx-link", type: "button", onclick: () => this.openAnnex() }, "完整简历 PDF")
            : null,
          h("button", { class: "tx-link", type: "button", onclick: () => this.openJd() }, "JD 匹配"),
          this.opts.onOpenStudio
            ? h("button", { class: "tx-link", type: "button", onclick: this.opts.onOpenStudio }, "资料设置")
            : null,
          this.opts.onOpenResume
            ? h("button", { class: "tx-link", type: "button", onclick: this.opts.onOpenResume }, "简历工作台")
            : null,
          isOwner && this.profile.slug
            ? h("a", { class: "tx-link", href: `/a/${encodeURIComponent(this.profile.slug)}`, target: "_blank", rel: "noopener" }, "查看发布页 ↗")
            : null),
        h("button", { class: "tx-primary", type: "button", onclick: () => this.showLead() }, `预约面试 · 联系${this.name}`)),
    );
  }

  renderMobileHead() {
    const first = (this.card.highlights || [])[0];
    clear(this.mhead);
    this.mhead.append(
      h("div", { class: "tx-mhead-row" },
        h("div", { class: "tx-mhead-id" },
          h("strong", { class: "tx-mhead-name" }, this.name),
          h("span", { class: "tx-mhead-role" }, this.titleLine())),
        h("button", { class: "tx-link", type: "button", onclick: () => this.toggleCover(true) }, "案卷"),
        h("button", { class: "tx-primary tx-primary-sm", type: "button", onclick: () => this.showLead() }, "预约面试")),
      first ? h("p", { class: "tx-mhead-top" }, withNumbers(first)) : null,
    );
  }

  toggleCover(open) {
    this.el.classList.toggle("is-cover-open", open);
  }

  renderHead() {
    clear(this.head);
    this.head.append(
      h("div", { class: "tx-head-title" },
        h("h2", null, "访谈笔录"),
        h("p", null, `记录对象 ${this.name}　·　${this.startedAt}`)),
      h("div", { class: "tx-head-actions" },
        (this.opts.pdfUrl || this.opts.resumeUrl) ? h("button", { class: "tx-link", type: "button", onclick: () => this.openAnnex() }, "完整简历 PDF") : null,
        h("button", { class: "tx-link", type: "button", onclick: () => this.openJd() }, "JD 匹配"),
        h("button", { class: "tx-link", type: "button", title: "清空对话", onclick: () => this.reset() }, "清空记录")),
    );
  }

  // ------------------------------------------------------------ 笔录
  row(kind, tag, bodyChildren, marginChildren, extraClass = "") {
    return h("div", { class: `tx-row tx-${kind} ${extraClass}`.trim() },
      h("div", { class: "tx-gut", "aria-hidden": "true" }),
      h("div", { class: "tx-cell" },
        tag ? h("div", { class: "tx-say" }, h("span", { class: "tx-tag" }, tag), h("div", { class: "tx-text" }, bodyChildren)) : bodyChildren),
      h("div", { class: "tx-margin" }, marginChildren || null));
  }

  blank() {
    return h("div", { class: "tx-row tx-blank" }, h("div", { class: "tx-gut", "aria-hidden": "true" }), h("div", { class: "tx-cell" }), h("div", { class: "tx-margin" }));
  }

  renderLog(scroll = true) {
    if (!this.log) return;
    clear(this.log);

    if (!this.messages.length) {
      const c = this.card;
      if (c.summary) {
        this.log.append(this.row("remark", null, h("span", { class: "tx-remark-head" }, c.summary)));
        this.log.append(this.blank());
      }
      const qs = this.profile.suggested_questions || [];
      if (qs.length) {
        this.log.append(this.row("remark", null, [h("p", null, "可以这样问："), h("ul", { class: "tx-asks" }, qs.slice(0, 6).map((q) =>
            h("li", null, h("button", { class: "tx-ask", type: "button", disabled: this.busy, onclick: () => this.send(q) }, q))))]));
      }
    } else {
      this.messages.forEach((m, i) => {
        if (m.role === "user") this.log.append(this.row("q", "问：", m.text));
        else {
          this.log.append(this.renderAgent(m));
          if (i < this.messages.length - 1) this.log.append(this.blank());
        }
      });
    }
    if (this.jdOpen) this.log.append(this.blank(), this.jdRow());
    if (this.leadOpen) this.log.append(this.blank(), (this.leadEl = this.leadRow()));
    this.renderSuggest();
    this.queueNumber();
    if (scroll) this.scroll(true);
  }

  renderAgent(m) {
    m.textEl = h("div", { class: "tx-text" });
    m.marginEl = h("div", { class: "tx-margin" });
    m.el = h("div", { class: "tx-row tx-a", dataset: { id: String(m.id) } },
      h("div", { class: "tx-gut", "aria-hidden": "true" }),
      h("div", { class: "tx-cell" }, h("div", { class: "tx-say" }, h("span", { class: "tx-tag" }, "答："), m.textEl)),
      m.marginEl);
    this.paintAgent(m);
    return m.el;
  }

  paintAgent(m) {
    clear(m.textEl);
    clear(m.marginEl);
    if (!m.text) {
      if (m.streaming) m.textEl.append(h("span", { class: "tx-pending" }, m.working || "正在查阅资料", h("span", { class: "tx-caret" })));
      else if (m.error) m.textEl.append(this.errorLine(m));
      else m.textEl.append(this.stopLine(m));
      this.queueNumber();
      return;
    }
    const rich = renderRich(m.text, { citations: m.streaming ? "dot" : true });
    if (m.streaming) rich.append(h("span", { class: "tx-caret", "aria-hidden": "true" }));
    m.textEl.append(rich);
    if (m.streaming) { this.queueNumber(); return; }

    const verifiedSources = (m.sources || []).filter((s) => Array.isArray(s.evidence) && s.evidence.length > 0);
    const verifiedNums = new Set(verifiedSources.map((s) => String(s.n)));
    for (const sup of rich.querySelectorAll("sup.cite[data-n]")) {
      if (!verifiedNums.has(sup.dataset.n)) sup.remove();
    }

    const tag = STATUS[m.status];
    if (tag) {
      m.marginEl.append(h("p", { class: "tx-status" + (m.status === "boundary" ? " is-boundary" : "") }, tag));
      m.textEl.prepend(h("p", { class: "tx-status tx-status-inline" + (m.status === "boundary" ? " is-boundary" : "") }, `（${tag}）`));
    }
    if (verifiedSources.length) {
      m.marginEl.append(h("ol", { class: "tx-notes" }, verifiedSources.map((s, i) => {
        const title = [s.title, s.section].filter(Boolean).join(" · ");
        const evs = s.evidence;
        return h("li", {
          class: "tx-note is-verified",
          dataset: { n: String(s.n) },
          style: { "--i": i },
          tabindex: 0,
          onclick: (e) => {
            if (e.target.closest("a")) return;
            e.currentTarget.classList.toggle("is-open");
          },
          onkeydown: (e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              e.currentTarget.classList.toggle("is-open");
            }
          },
        },
          h("span", { class: "tx-note-n" }, s.n),
          h("div", { class: "tx-note-body" },
            h("div", { class: "tx-note-head" },
              h("span", { class: "tx-note-title" }, title)),
            h("div", { class: "tx-note-links" }, evs.slice(0, 3).map((ev) =>
              h("a", {
                class: "tx-note-ev",
                href: ev.url,
                target: "_blank",
                rel: "noopener",
              }, `${ev.type_label || "链接"} · ${ev.label} ↗`))),
            s.excerpt ? h("span", { class: "tx-note-text" }, String(s.excerpt).replace(/\[([^\]\n]{1,120})\]\((https?:\/\/[^\s)]+)\)/g, "$1")) : null));
      })));
    }
    const actions = h("div", { class: "tx-actions" },
      h("button", { class: "tx-mini", type: "button", onclick: async () => toast((await copyText(plainText(m.text))) ? "已复制回答" : "复制失败") }, "复制"));
    m.textEl.append(actions);
    if (m.error) m.textEl.append(this.errorLine(m));
    else if (m.aborted) m.textEl.append(this.stopLine(m));
    if ((m.status === "gap" || m.status === "boundary") && !m.leadDone) m.textEl.append(this.leadForm(m));
    this.queueNumber();
  }

  errorLine(m) {
    return h("p", { class: "tx-error", role: "alert" }, m.error, " ",
      h("button", { class: "tx-mini", type: "button", onclick: () => this.retry(m) }, "再问一次"));
  }

  stopLine(m) {
    return h("p", { class: "tx-muted" }, "（已停止）",
      h("button", { class: "tx-mini", type: "button", onclick: () => this.retry(m) }, "再问一次"));
  }

  onLogClick(e) {
    const cite = e.target.closest("sup.cite");
    if (!cite) return;
    const row = cite.closest(".tx-a");
    const n = cite.dataset.n;
    if (!row || !n) return;
    for (const el of row.querySelectorAll(".tx-note.is-active, sup.cite.is-active")) el.classList.remove("is-active");
    cite.classList.add("is-active");
    const note = row.querySelector(`.tx-note[data-n="${n}"]`);
    if (note) {
      note.classList.add("is-active", "is-open");
      note.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
    this.queueNumber();
  }

  renderSuggest() {
    if (!this.suggest) return;
    clear(this.suggest);
    const asked = new Set(this.messages.filter((m) => m.role === "user").map((m) => m.text));
    const qs = (this.profile.suggested_questions || []).filter((q) => !asked.has(q)).slice(0, 3);
    if (this.messages.length && qs.length) {
      this.suggest.append(h("span", { class: "tx-suggest-label" }, "也可以问"),
        ...qs.map((q) => h("button", { class: "tx-ask", type: "button", disabled: this.busy, onclick: () => this.send(q) }, q)));
    }
    this.suggest.append(h("button", { class: "tx-ask hint-lead", type: "button", onclick: () => this.showLead() }, "留下联系方式"));
  }

  // ------------------------------------------------------------ 行号：每一行都对齐到同一条行距网格
  queueNumber() {
    if (this._numberQueued) return;
    this._numberQueued = true;
    requestAnimationFrame(() => {
      this._numberQueued = false;
      this.number();
    });
  }

  number() {
    if (!this.log) return;
    const rows = this.log.querySelectorAll(":scope > .tx-row");
    let n = 1;
    let lh = 0;
    for (const row of rows) {
      const gut = row.querySelector(".tx-gut");
      if (!lh) lh = parseFloat(getComputedStyle(gut).lineHeight) || 28;
      row.style.minHeight = "";
      const lines = Math.max(1, Math.ceil((row.getBoundingClientRect().height - 1) / lh));
      row.style.minHeight = `${lines * lh}px`;
      if (gut.childElementCount !== lines || gut.dataset.start !== String(n)) {
        gut.dataset.start = String(n);
        clear(gut);
        for (let i = 0; i < lines; i++) gut.append(h("span", null, String(n + i)));
      }
      n += lines;
    }
    if (this.nextLn) this.nextLn.textContent = String(n);
  }

  // ------------------------------------------------------------ JD 匹配：在笔录里插入一行，而不是弹窗
  openJd() {
    this.toggleCover(false);
    this.jdOpen = true;
    this.renderLog(true);
    requestAnimationFrame(() => this.log.querySelector(".tx-jd textarea")?.focus());
  }

  jdRow() {
    const ta = h("textarea", {
      class: "tx-input-area", rows: 5, maxlength: 2000,
      placeholder: "粘贴岗位职责或任职要求，例如：3 年以上 Go/Python 后端经验；熟悉向量检索或 LLM 推理网关…",
    });
    const info = h("span", { class: "tx-muted" }, "只对照候选人已提供的资料评估。");
    const go = () => {
      const jd = ta.value.trim();
      if (jd.length < 10) { info.textContent = "至少贴一段岗位要求（10 字以上）。"; ta.focus(); return; }
      this.jdOpen = false;
      const prompt = `请结合你的真实简历与项目资料，客观评估与以下岗位 JD 的匹配度（列出：1. 核心匹配点与量化依据；2. 潜在短板或资料未覆盖项；3. 建议面试重点追问的问题）：\n\n${jd.slice(0, 2100)}`;
      this.send(prompt, `请对照这份岗位描述评估匹配度：${jd.slice(0, 60)}${jd.length > 60 ? "…" : ""}`);
    };
    return this.row("jd", "JD：", h("div", { class: "tx-form" },
      ta,
      h("div", { class: "tx-form-actions" },
        info,
        h("button", { class: "tx-mini", type: "button", onclick: () => { this.jdOpen = false; this.renderLog(false); } }, "取消"),
        h("button", { class: "tx-primary tx-primary-sm", type: "button", onclick: go }, "开始评估"))));
  }

  // ------------------------------------------------------------ 留下联系方式
  leadForm(m) {
    const name = h("input", { class: "tx-input", placeholder: "称呼 / 公司", maxlength: 30, "aria-label": "称呼" });
    const contact = h("input", { class: "tx-input", placeholder: "手机 / 邮箱 / 微信", maxlength: 120, "aria-label": "联系方式" });
    const note = h("input", { class: "tx-input tx-input-wide", placeholder: "岗位或方便沟通的时间（选填）", maxlength: 500, "aria-label": "补充说明" });
    const info = h("span", { class: "tx-muted", "aria-live": "polite" });
    const btn = h("button", { class: "tx-primary tx-primary-sm", type: "button" }, "转达");
    const box = h("div", { class: "tx-lead" },
      h("p", { class: "tx-lead-title" }, `转达给${this.name}：`),
      h("div", { class: "tx-lead-fields" }, name, contact, note),
      h("div", { class: "tx-form-actions" }, info, btn));
    btn.addEventListener("click", async () => {
      const value = contact.value.trim();
      if (value.length < 2) { info.textContent = "先填一个联系方式。"; contact.focus(); return; }
      btn.disabled = true;
      info.textContent = "正在转达…";
      try {
        if (this.mode === "studio") await new Promise((r) => setTimeout(r, 300));
        else await api.post(this.opts.leadUrl, { session_id: this.sessionId, name: name.value, contact: value, note: note.value });
        clear(box).append(h("p", { class: "tx-lead-done" }, icon("check", 15),
          this.mode === "studio" ? " 已转达（主人模式下不会真的保存）" : ` 已转达，${this.name}会尽快联系你。`));
        if (m) m.leadDone = true;
        else this.leadOpen = false;
        this.save();
        this.opts.onLead?.();
        this.queueNumber();
      } catch (err) {
        info.textContent = err.message || "没有转达成功，再试一次。";
        btn.disabled = false;
      }
    });
    return box;
  }

  leadRow() {
    return this.row("lead-row", "联系：", this.leadForm(null));
  }

  showLead() {
    this.toggleCover(false);
    if (!this.leadOpen) {
      this.leadOpen = true;
      this.renderLog(true);
    } else this.scroll(true);
    requestAnimationFrame(() => this.leadEl?.querySelector("input")?.focus());
  }

  // ------------------------------------------------------------ 完整简历：A4 PDF 弹窗
  async openAnnex() {
    const pdfUrl = this.opts.pdfUrl || this.profile.pdf_url;
    if (!pdfUrl && !this.opts.resumeUrl) return;
    this.toggleCover(false);
    this.closeAnnex();

    const loading = h("div", { class: "tx-pdf-loading" }, "正在排版生成标准 A4 PDF 简历…");
    const frame = h("iframe", {
      class: "tx-pdf-frame",
      title: `${this.name}的完整简历 PDF`,
    });
    const stage = h("div", { class: "tx-pdf-stage" }, loading, frame);
    const foot = h("div", { class: "tx-pdf-foot", hidden: true });
    const sub = h("p", null, "标准 A4 排版 · 可直接选中文字与 ATS 解析 · 已按隐私设置隐藏联系方式与薪资");

    const dlHref = pdfUrl ? `${pdfUrl}${pdfUrl.includes("?") ? "&" : "?"}download=1` : "#";
    this.annex = h("div", { class: "tx-annex-wrap", onclick: (e) => { if (e.target === this.annex) this.closeAnnex(); } },
      h("section", { class: "tx-annex tx-pdf-modal", role: "dialog", "aria-modal": "true", "aria-label": `${this.name}的完整简历 PDF` },
        h("header", { class: "tx-annex-head" },
          h("div", { class: "tx-annex-meta" },
            h("h2", null, `${this.name} · 完整简历`),
            sub),
          h("div", { class: "tx-annex-actions" },
            pdfUrl ? h("a", { class: "tx-link", href: pdfUrl, target: "_blank", rel: "noopener" }, "新标签打开") : null,
            pdfUrl ? h("a", { class: "tx-primary tx-primary-sm", href: dlHref, download: `${this.name}-简历.pdf` }, "下载 PDF") : null,
            h("button", { class: "tx-icon", type: "button", "aria-label": "关闭", onclick: () => this.closeAnnex() }, icon("close", 18)))),
        stage,
        foot));
    document.body.append(this.annex);
    document.body.classList.add("modal-open");

    if (pdfUrl) {
      fetch(pdfUrl)
        .then((res) => {
          if (!res.ok) throw new Error("PDF 生成失败");
          return res.blob();
        })
        .then((blob) => {
          if (!this.annex) return;
          this._pdfBlobUrl = URL.createObjectURL(blob);
          frame.src = `${this._pdfBlobUrl}#view=FitH`;
          loading.hidden = true;
        })
        .catch((err) => {
          if (!this.annex) return;
          loading.textContent = err.message || "PDF 暂时无法预览，请点击右上角「下载 PDF」查看。";
        });
    }

    // 异步拉取附加项目资料列表，方便访客在弹窗底部一键追问
    if (this.opts.resumeUrl) {
      try {
        if (!this._resumeCache) this._resumeCache = await api.get(this.opts.resumeUrl);
        const d = this._resumeCache;
        if (d.redacted === false) sub.textContent = "标准 A4 排版 · 可直接选中文字与 ATS 解析";
        const extra = (d.docs || []).filter((x) => !x.is_resume);
        if (extra.length) {
          foot.hidden = false;
          clear(foot).append(
            h("span", { class: "tx-pdf-foot-label" }, "补充项目资料（点击追问）："),
            h("div", { class: "tx-pdf-foot-links" }, extra.map((x) =>
              h("button", { class: "tx-ask", type: "button", onclick: () => {
                this.closeAnnex();
                this.send(`请详细介绍一下「${x.title}」的背景、你的核心职责、技术方案和最终量化成果`, `详细讲讲「${x.title}」`);
              } }, x.title))));
        }
      } catch {
        // 附加资料列表获取失败不影响 PDF 展示
      }
    }
  }

  closeAnnex() {
    if (!this.annex) return;
    if (this._pdfBlobUrl) {
      URL.revokeObjectURL(this._pdfBlobUrl);
      this._pdfBlobUrl = null;
    }
    this.annex.remove();
    this.annex = null;
    document.body.classList.remove("modal-open");
  }

  // ------------------------------------------------------------ 发送
  autosize() {
    this.input.style.height = "auto";
    this.input.style.height = Math.min(this.input.scrollHeight, 168) + "px";
    this.updateComposer();
    this.queueNumber();
  }

  updateComposer() {
    if (!this.sendBtn) return;
    const can = !!this.input.value.trim();
    this.sendBtn.disabled = !this.busy && !can;
    this.sendBtn.textContent = this.busy ? "停止" : "提交";
    this.sendBtn.setAttribute("aria-label", this.busy ? "停止" : "发送");
    for (const el of this.el.querySelectorAll(".tx-ask:not(.hint-lead)")) el.disabled = this.busy;
  }

  submit() {
    if (this.busy) return;
    const text = this.input.value.trim();
    if (!text) return;
    this.input.value = "";
    this.autosize();
    this.send(text);
  }

  send(text, display) {
    if (this.busy) return;
    text = String(text || "").trim();
    if (!text) return;
    this.busy = true;
    this.messages.push({ id: ++seq, role: "user", text: display || text });
    const m = { id: ++seq, role: "agent", text: "", streaming: true, working: "正在查阅资料", status: "", sources: [] };
    this.messages.push(m);
    this.renderLog(true);
    this.updateComposer();
    this.save();
    this.run(m, text);
  }

  async run(m, text) {
    this.controller = new AbortController();
    try {
      await streamChat(this.opts.chatUrl, { message: text, session_id: this.sessionId }, {
        meta: (d) => {
          if (d.session_id) { this.sessionId = d.session_id; this.save(); }
          if (d.status) m.status = d.status;
        },
        status: (d) => { m.working = d.text; if (!m.text) this.paintAgent(m); this.scroll(); },
        delta: (d) => { m.text += d.text; this.paintAgent(m); this.scroll(); },
        reset: () => { m.text = ""; m.working = "正在整理"; this.paintAgent(m); },
        sources: (d) => {
          m.sources = d.items || [];
          const remap = new Map(m.sources.map((s) => [String(s.key), s.n]));
          m.text = m.text.replace(/\[(\d{1,3})\]/g, (w, k) => (remap.has(k) ? `[${remap.get(k)}]` : ""));
        },
        error: (d) => { m.error = d.message || "这次没有答上来"; },
      }, this.controller.signal);
    } catch (err) {
      if (err.name === "AbortError") m.aborted = true;
      else m.error = err.message || "网络出了点问题";
    } finally {
      m.streaming = false;
      m.working = null;
      this.busy = false;
      this.controller = null;
      if (!m.error && !m.aborted && !m.text) m.error = "这次没有收到回答，请再试一次。";
      if (m.text && m.error) m.error = null;
      this.paintAgent(m);
      this.renderSuggest();
      this.updateComposer();
      this.save();
      this.scroll(true);
      this.opts.onTurn?.(m);
    }
  }

  stop() { this.controller?.abort(); }

  retry(m) {
    const i = this.messages.indexOf(m);
    if (i < 1 || this.busy) return;
    const text = this.messages[i - 1].text;
    this.messages.splice(i - 1, 2);
    this.send(text);
  }

  // ------------------------------------------------------------ 存储
  save() {
    if (!this.storeKey) return;
    try {
      localStorage.setItem(this.storeKey, JSON.stringify({
        session: this.sessionId,
        startedAt: this.startedAt,
        messages: this.messages.map(({ id, role, text, status, sources, leadDone }) => ({ id, role, text, status, sources, leadDone })),
      }));
    } catch { /* 存满了就算了 */ }
  }

  restore() {
    if (!this.storeKey) return;
    try {
      const d = JSON.parse(localStorage.getItem(this.storeKey) || "null");
      if (!d || !Array.isArray(d.messages)) return;
      this.sessionId = d.session || null;
      if (d.startedAt) this.startedAt = d.startedAt;
      this.messages = d.messages.filter((m) => m && !m.intro && (m.role === "user" || m.role === "agent"));
      seq = Math.max(seq, ...this.messages.map((m) => m.id || 0));
    } catch { /* 损坏就丢掉 */ }
  }

  reset() {
    if (this.busy) this.stop();
    this.messages = [];
    this.sessionId = null;
    this.jdOpen = false;
    this.leadOpen = false;
    this.startedAt = today();
    if (this.storeKey) localStorage.removeItem(this.storeKey);
    this.renderHead();
    this.renderLog(false);
    this.main.scrollTop = 0;
    this.input.focus();
    toast("记录已清空");
  }

  scroll(force) {
    const el = this.main;
    if (!el) return;
    const near = el.scrollHeight - el.scrollTop - el.clientHeight < 200;
    if (force || near) requestAnimationFrame(() => { el.scrollTop = el.scrollHeight; });
  }
}
