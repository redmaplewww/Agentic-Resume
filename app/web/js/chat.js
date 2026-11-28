// 对话页（HR 展示端）：桌面端左侧常驻候选人档案 + 右侧 AI 面试对话台；移动端收起为抽屉。
import { h, clear, icon, toast, monogram, copyText } from "./dom.js";
import { api, streamChat } from "./api.js";
import { renderRich, plainText, renderResumeDoc } from "./markdown.js";

const STATUS_TAG = {
  gap: { text: "资料里没有这一项，已记下", warn: true },
  boundary: { text: "这部分不在这里公开", warn: false },
  offtopic: { text: "超出可回答的范围", warn: true },
  ungrounded: { text: "这条回答没有标出依据", warn: true },
};
const COARSE = typeof matchMedia === "function" && matchMedia("(pointer: coarse)").matches;
const METRIC_RE = /(\d+(?:\.\d+)?(?:\s*(?:%|万|亿|倍|人|年|个月|周|天|ms|秒|次|个|条|套))?|从\s*0\s*到\s*1)/g;
const LEAD_INTENTS = ["预约初面", "技术深入交流", "了解薪资与到岗"];
let seq = 0;

/** 把亮点中的量化数字高亮，方便 HR 扫一眼抓住成果。 */
function formatHighlight(text) {
  const frag = document.createDocumentFragment();
  const s = String(text || "");
  let last = 0;
  for (const m of s.matchAll(METRIC_RE)) {
    if (m.index > last) frag.append(document.createTextNode(s.slice(last, m.index)));
    frag.append(h("strong", { class: "metric" }, m[0]));
    last = m.index + m[0].length;
  }
  if (last < s.length) frag.append(document.createTextNode(s.slice(last)));
  return frag;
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
    this.setProfile(opts.profile);
    this.messages = [];
    this.busy = false;
    this.controller = null;
    this.sessionId = null;
    this.leadEl = null;
    this.dossierOpen = false;
    this._resumeCache = null;
    this._modal = null;
    this._onEsc = (e) => {
      if (e.key === "Escape") {
        if (this._modal) this.closeModal();
        else if (this.dossierOpen) this.setDossierOpen(false);
      }
    };
  }

  setProfile(profile) {
    this.profile = profile || {};
    const card = this.profile.card || {};
    this.card = card;
    this.name = card.name || "候选人";
    this._resumeCache = null;
    document.title = `${this.name} · AI 交互简历`;
  }

  // ------------------------------------------------------------ 搭建
  mount() {
    this.avatar = (extra) => h("span", { class: "avatar" + (extra ? " " + extra : ""), "aria-hidden": "true" }, monogram(this.name));
    this.whoName = h("div", { class: "who-name" }, this.name);
    this.whoTitle = h("div", { class: "who-title" }, this.titleLine());

    this.dossierBackdrop = h("div", {
      class: "dossier-backdrop",
      onclick: () => this.setDossierOpen(false),
    });
    this.dossier = h("aside", { class: "dossier", "aria-label": "候选人档案" });

    this.header = h(
      "header", { class: "topbar" },
      h("button", {
        class: "dossier-toggle",
        type: "button",
        "aria-label": "查看候选人档案",
        onclick: () => this.setDossierOpen(!this.dossierOpen),
      }, icon("user", 16), "档案"),
      h("div", { class: "topbar-id" },
        this.avatar("avatar-sm"),
        h("div", { class: "who" }, this.whoName, this.whoTitle),
      ),
      h("span", { class: "assurance" }, h("i"), "AI 严格依据本人资料作答 · 每条标出依据"),
      h(
        "div", { class: "topbar-right" },
        this.opts.resumeUrl
          ? h("button", { class: "top-pill", type: "button", onclick: () => this.openResumeModal() }, icon("file", 15), h("span", null, "完整简历"))
          : null,
        h("button", { class: "top-pill top-pill-accent", type: "button", onclick: () => this.openJdModal() }, icon("briefcase", 15), h("span", null, "JD 匹配")),
        this.opts.onOpenResume
          ? h("button", { class: "text-btn", type: "button", onclick: this.opts.onOpenResume }, icon("layers", 15), "工作台")
          : null,
        this.opts.onOpenStudio
          ? h("button", { class: "text-btn", type: "button", onclick: this.opts.onOpenStudio }, icon("edit", 15), "编辑资料")
          : null,
        h("button", { class: "icon-btn", type: "button", title: "清空对话", "aria-label": "清空对话", onclick: () => this.reset() }, icon("refresh", 17)),
      ),
    );

    this.thread = h("main", { class: "thread", id: "thread", "aria-label": "对话记录" });
    this.threadInner = h("div", { class: "thread-inner" });
    this.thread.append(this.threadInner);
    this.thread.addEventListener("click", (e) => this.onThreadClick(e));
    this.thread.addEventListener("keydown", (e) => {
      if ((e.key === "Enter" || e.key === " ") && e.target.matches("sup.cite")) {
        e.preventDefault();
        this.onThreadClick(e);
      }
    });

    this.quickStrip = h("div", { class: "quick-strip", hidden: true });

    this.input = h("textarea", {
      rows: 1,
      placeholder: `向${this.name}的 AI 简历分身提问，例如项目细节、技术栈或带队经验…`,
      "aria-label": "输入问题",
      maxlength: 2400,
      oninput: () => this.autosize(),
      onkeydown: (e) => this.onKey(e),
    });
    this.sendBtn = h("button", {
      class: "send",
      type: "button",
      "aria-label": "发送",
      onclick: () => (this.busy ? this.stop() : this.submit()),
    }, icon("send"));
    this.hintLead = h("button", { class: "linklike", type: "button", onclick: () => this.showLead() }, "想进一步沟通？留下联系方式");

    this.stage = h(
      "div", { class: "stage" },
      this.header,
      this.thread,
      h("div", { class: "composer-wrap" },
        this.quickStrip,
        h("div", { class: "composer" }, this.input, this.sendBtn),
        h("div", { class: "composer-hints" },
          h("span", { class: "hint-src" }, `回答来自${this.name}本人提供的资料，点击角标可核对原文`),
          h("span", { class: "hint-lead" }, this.hintLead),
        ),
      ),
    );

    this.app = h("div", { class: "app" }, this.dossierBackdrop, this.dossier, this.stage);
    this.root.append(this.app);
    document.addEventListener("keydown", this._onEsc);

    this.restore();
    this.renderDossier();
    this.renderQuickStrip();
    this.renderAll(false);
    this.updateComposer();
  }

  setDossierOpen(open) {
    this.dossierOpen = Boolean(open);
    this.app?.classList.toggle("is-dossier-open", this.dossierOpen);
  }

  titleLine() {
    return [this.card.title, this.card.years, this.card.location ? `现居${this.card.location}` : ""].filter(Boolean).join(" · ");
  }

  refreshIdentity() {
    if (this.whoName) this.whoName.textContent = this.name;
    if (this.whoTitle) this.whoTitle.textContent = this.titleLine();
    for (const el of this.root.querySelectorAll(".topbar .avatar")) el.textContent = monogram(this.name);
    this.renderDossier();
    this.renderQuickStrip();
    this.renderAll(false);
  }

  greeting() {
    const c = this.card;
    if (c.greeting) return c.greeting;
    const head = c.title || "";
    const summary = c.summary ? (/[。！？.]$/.test(c.summary) ? c.summary : `${c.summary}。`) : "";
    return `你好，我是${this.name}的简历分身。${head ? `${head}。` : ""}${summary}想了解什么，直接问就好。`;
  }

  // ------------------------------------------------------------ 候选人档案侧栏
  renderDossier() {
    if (!this.dossier) return;
    clear(this.dossier);
    const c = this.card;
    const kb = this.profile.kb || {};
    const metaTags = [c.years, c.location].filter(Boolean);

    const head = h(
      "div", { class: "dossier-head" },
      h("div", { class: "dossier-brand" },
        h("span", { class: "live-pill" }, h("i"), "AI 简历分身在线"),
        h("button", {
          class: "icon-btn dossier-close",
          type: "button",
          "aria-label": "关闭档案",
          onclick: () => this.setDossierOpen(false),
        }, icon("close", 17)),
      ),
      h("div", { class: "dossier-id" },
        this.avatar("avatar-lg"),
        h("div", { class: "dossier-id-text" },
          h("h2", { class: "dossier-name" }, this.name),
          c.title ? h("p", { class: "dossier-role" }, c.title) : null,
          metaTags.length
            ? h("div", { class: "dossier-meta-pills" }, metaTags.map((t) => h("span", { class: "meta-pill" }, t)))
            : null,
        ),
      ),
      c.summary ? h("p", { class: "dossier-summary" }, c.summary) : null,
    );

    const body = h("div", { class: "dossier-body" });

    if (c.highlights?.length) {
      body.append(
        h("section", { class: "d-sec" },
          h("h3", { class: "d-sec-title" }, "核心成果"),
          h("ul", { class: "d-highlights" }, c.highlights.map((x) => h("li", null, formatHighlight(x)))),
        ),
      );
    }

    if (c.facts?.length) {
      body.append(
        h("section", { class: "d-sec" },
          h("h3", { class: "d-sec-title" }, "基本档案"),
          h("dl", { class: "d-facts" }, c.facts.flatMap((f) => [h("dt", null, f.label), h("dd", null, f.value)])),
        ),
      );
    }

    if (c.skills?.length) {
      body.append(
        h("section", { class: "d-sec" },
          h("h3", { class: "d-sec-title" }, "核心技术栈"),
          h("div", { class: "skill-tags" }, c.skills.slice(0, 14).map((s) => h("span", { class: "skill-tag" }, s))),
        ),
      );
    }

    const kbDocs = kb.docs || kb.documents || 0;
    const kbChunks = kb.chunks || 0;
    body.append(
      h("section", { class: "d-sec d-kb" },
        h("div", { class: "d-kb-info" },
          icon("shield", 16),
          h("div", null,
            h("div", { class: "d-kb-title" }, "真实资料支撑 · 拒绝编造"),
            h("div", { class: "d-kb-sub" },
              kbDocs ? `基于 ${kbDocs} 份一手资料（${kbChunks} 条可追溯证据）` : "每条回答均附本人原文依据"),
          ),
        ),
        this.opts.resumeUrl
          ? h("button", {
              class: "btn btn-ghost btn-sm d-kb-btn",
              type: "button",
              onclick: () => {
                this.setDossierOpen(false);
                this.openResumeModal();
              },
            }, icon("file", 14), "查看完整简历")
          : null,
      ),
    );

    const foot = h(
      "div", { class: "dossier-foot" },
      h("button", {
        class: "btn btn-primary dossier-cta",
        type: "button",
        onclick: () => {
          this.setDossierOpen(false);
          this.showLead();
        },
      }, icon("calendar", 16), `预约面试 / 联系${this.name}`),
      h("button", {
        class: "btn btn-ghost dossier-cta",
        type: "button",
        onclick: () => {
          this.setDossierOpen(false);
          this.openJdModal();
        },
      }, icon("briefcase", 16), "贴入岗位 JD 评估匹配度"),
    );

    this.dossier.append(head, body, foot);
  }

  renderQuickStrip() {
    if (!this.quickStrip) return;
    clear(this.quickStrip);
    const qs = (this.profile.suggested_questions || []).slice(0, 5);
    if (!qs.length) return;
    const row = h("div", { class: "quick-strip-inner" },
      h("span", { class: "quick-strip-label" }, "继续问："),
      ...qs.map((q) => h("button", {
        class: "quick-pill",
        type: "button",
        disabled: this.busy,
        onclick: () => this.send(q),
      }, q)),
    );
    this.quickStrip.append(row);
  }

  // ------------------------------------------------------------ 渲染主对话区
  renderAll(scroll = true) {
    clear(this.threadInner);
    if (this.mode === "studio") {
      this.threadInner.append(h("div", { class: "owner-note" }, icon("sparkles", 15), "主人模式：这里的对话只有你看得到，用来预览 HR 视角并测试回答。"));
    }
    if (!this.messages.length) {
      this.threadInner.append(this.renderHero());
      if (this.quickStrip) this.quickStrip.hidden = true;
    } else {
      for (const m of this.messages) this.threadInner.append(this.renderMessage(m));
      if (this.quickStrip) this.quickStrip.hidden = !(this.profile.suggested_questions?.length);
    }
    if (scroll) this.scroll(true);
  }

  renderHero() {
    const c = this.card;
    const facts = [...(c.facts || [])];
    const chips = (this.profile.suggested_questions || []).map((q) =>
      h("button", { class: "chip", type: "button", disabled: this.busy, onclick: () => this.send(q) },
        h("span", { class: "chip-text" }, q),
        icon("arrow", 14, "chip-arrow"),
      ));

    return h(
      "section", { class: "hero", "aria-label": "候选人名片" },
      h("div", { class: "hero-card" },
        h("div", { class: "hero-kicker" },
          icon("sparkles", 14),
          h("span", null, "交互式 AI 简历 · 30 秒深入了解候选人"),
        ),
        h("div", { class: "hero-id" },
          this.avatar("avatar-hero"),
          h("div", { class: "hero-id-text" },
            h("h1", { class: "hero-name" }, this.name),
            h("p", { class: "hero-title" }, this.titleLine()),
          ),
        ),
        c.summary ? h("p", { class: "hero-summary" }, c.summary) : null,

        // 移动端/窄屏保留关键成果与技能，避免在手机上丢失核心卖点
        h("div", { class: "hero-compact-dossier" },
          c.highlights?.length
            ? h("ul", { class: "hero-highlights" }, c.highlights.map((x) => h("li", null, formatHighlight(x))))
            : null,
          facts.length
            ? h("dl", { class: "hero-facts" }, facts.flatMap((f) => [h("dt", null, f.label), h("dd", null, f.value)]))
            : null,
          c.skills?.length
            ? h("div", { class: "skill-tags hero-skills" }, c.skills.slice(0, 10).map((s) => h("span", { class: "skill-tag" }, s)))
            : null,
          h("div", { class: "hero-mobile-actions" },
            this.opts.resumeUrl
              ? h("button", { class: "btn btn-ghost btn-sm", type: "button", onclick: () => this.openResumeModal() }, icon("file", 14), "查看完整简历")
              : null,
            h("button", { class: "btn btn-primary btn-sm", type: "button", onclick: () => this.showLead() }, icon("calendar", 14), "预约面试"),
          ),
        ),

        h("button", { class: "jd-banner", type: "button", onclick: () => this.openJdModal() },
          h("div", { class: "jd-banner-icon" }, icon("briefcase", 18)),
          h("div", { class: "jd-banner-body" },
            h("div", { class: "jd-banner-title" }, "有具体岗位 JD？一键评估人岗匹配度"),
            h("div", { class: "jd-banner-sub" }, `贴入岗位描述，AI 对照${this.name}的真实项目与经历输出匹配点与短板`),
          ),
          icon("arrow", 16, "jd-banner-arrow"),
        ),
      ),

      chips.length
        ? h("div", { class: "ask-block" },
            h("p", { class: "ask-label" }, "HR 常问这些问题，点击直接开始对话"),
            h("div", { class: "chips" }, chips),
          )
        : null,
    );
  }

  renderMessage(m) {
    if (m.role === "user") return h("div", { class: "msg user" }, h("div", { class: "bubble" }, m.text));
    const body = h("div", { class: "msg-body" + (m.intro ? " intro" : "") });
    m.body = body;
    m.el = h("div", { class: "msg agent", "data-id": m.id }, this.avatar(), body);
    this.paintAgent(m);
    return m.el;
  }

  richOf(m) {
    const rich = renderRich(m.text, { citations: m.streaming ? "dot" : true });
    if (m.streaming) rich.append(h("span", { class: "caret", "aria-hidden": "true" }));
    return rich;
  }

  paintAgent(m) {
    clear(m.body);
    if (m.intro) {
      m.body.append(renderRich(m.text, { citations: false }));
      return;
    }
    if (!m.text) {
      if (m.streaming) {
        m.body.append(h("div", { class: "working", "aria-live": "polite" },
          h("span", { class: "dots" }, h("span"), h("span"), h("span")), m.working || "正在翻阅资料并整理回答"));
      } else if (m.error) {
        m.body.append(this.errorRow(m));
      } else {
        m.body.append(this.stopRow(m));
      }
      return;
    }
    m.body.append(this.richOf(m));
    if (m.streaming) return;

    const tag = STATUS_TAG[m.status];
    const meta = h("div", { class: "msg-meta" });
    if (tag) meta.append(h("span", { class: "tag" + (tag.warn ? " warn" : "") }, tag.text));
    if (m.sources?.length) {
      meta.append(h("button", { class: "linklike", type: "button", onclick: () => this.toggleSources(m) }, m.open ? "收起依据" : `查看依据 ${m.sources.length} 条`));
    }
    meta.append(h("button", {
      class: "meta-action",
      type: "button",
      title: "复制回答用于面试记录",
      onclick: async () => {
        const ok = await copyText(plainText(m.text));
        toast(ok ? "已复制回答" : "复制失败");
      },
    }, icon("copy", 13), "复制"));
    if (meta.childNodes.length) m.body.append(meta);

    if (m.sources?.length) {
      m.sourcesEl = h("div", { class: "sources", hidden: !m.open });
      for (const s of m.sources) {
        const isCard = s.key === 0 || s.n === 0;
        const label = isCard ? "名片" : s.section || s.title;
        m.sourcesEl.append(h(
          "div", { class: "source", dataset: { n: String(s.n) }, role: "button", tabindex: 0,
            onclick: (e) => { e.currentTarget.classList.toggle("is-open"); },
            onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); e.currentTarget.classList.toggle("is-open"); } } },
          h("div", { class: "source-n" }, s.n),
          h("div", null,
            h("div", { class: "source-label" }, s.section && !isCard ? h("span", null, `${s.title} › `) : null, label),
            h("div", { class: "source-text" }, s.excerpt),
          ),
        ));
      }
      m.body.append(m.sourcesEl);
    }
    if (m.error) m.body.append(this.errorRow(m));
    else if (m.aborted) m.body.append(this.stopRow(m));
    if (m.status === "gap" || m.status === "boundary") m.body.append(this.leadCard());
  }

  errorRow(m) {
    return h("div", { class: "error-row", role: "alert" },
      h("span", null, m.error),
      h("button", { class: "btn btn-sm btn-ghost", type: "button", onclick: () => this.retry(m) }, "再问一次"),
    );
  }

  stopRow(m) {
    return h("div", { class: "stop-row" },
      h("span", { class: "muted" }, "已停止"),
      h("button", { class: "linklike", type: "button", onclick: () => this.retry(m) }, "再问一次"),
    );
  }

  toggleSources(m, n) {
    m.open = n != null ? true : !m.open;
    this.paintAgent(m);
    if (m.open && n != null) {
      const target = m.sourcesEl?.querySelector(`.source[data-n="${n}"]`);
      if (target) {
        for (const el of m.sourcesEl.querySelectorAll(".source.is-active")) el.classList.remove("is-active");
        target.classList.add("is-open", "is-active");
        target.scrollIntoView({ block: "nearest", behavior: "smooth" });
      }
    }
  }

  onThreadClick(e) {
    const cite = e.target.closest("sup.cite");
    if (!cite) return;
    const m = this.messages.find((x) => x.el === cite.closest(".msg"));
    if (m) this.toggleSources(m, Number(cite.dataset.n));
  }

  // ------------------------------------------------------------ 弹窗：JD 匹配 / 完整简历
  closeModal() {
    if (!this._modal) return;
    this._modal.remove();
    this._modal = null;
    document.body.classList.remove("modal-open");
  }

  openModal(title, subtitle, bodyEl, footEl, extraClass = "") {
    this.closeModal();
    const box = h(
      "div", { class: `modal ${extraClass}`.trim(), role: "dialog", "aria-modal": "true", "aria-label": title },
      h("div", { class: "modal-head" },
        h("div", { class: "modal-head-text" },
          h("h2", { class: "modal-title" }, title),
          subtitle ? h("p", { class: "modal-sub" }, subtitle) : null,
        ),
        h("button", { class: "icon-btn", type: "button", "aria-label": "关闭", onclick: () => this.closeModal() }, icon("close", 18)),
      ),
      h("div", { class: "modal-body" }, bodyEl),
      footEl ? h("div", { class: "modal-foot" }, footEl) : null,
    );
    const backdrop = h(
      "div", {
        class: "modal-backdrop",
        onclick: (e) => { if (e.target === backdrop) this.closeModal(); },
      },
      box,
    );
    document.body.append(backdrop);
    document.body.classList.add("modal-open");
    this._modal = backdrop;
    return box;
  }

  openJdModal() {
    const ta = h("textarea", {
      class: "field jd-textarea",
      rows: 8,
      maxlength: 2000,
      placeholder: "请粘贴岗位职责或任职要求，例如：\n- 3年以上 Go/Python 后端开发经验\n- 熟悉向量检索、RAG 或 LLM 推理网关落地\n- 有高并发分布式架构或带队经验优先…",
    });
    const info = h("span", { class: "muted", "aria-live": "polite" }, "AI 只基于候选人已提供的真实资料客观评估");
    const submitBtn = h("button", {
      class: "btn btn-primary",
      type: "button",
      onclick: () => {
        const jd = ta.value.trim();
        if (jd.length < 10) {
          info.textContent = "请至少贴入一段岗位要求（10 字以上）";
          ta.focus();
          return;
        }
        const prompt = `请结合你的真实简历与项目资料，客观评估与以下岗位 JD 的匹配度（列出：1. 核心匹配点与量化依据；2. 潜在短板或资料未覆盖项；3. 建议面试重点追问的问题）：\n\n${jd.slice(0, 2100)}`;
        this.closeModal();
        this.send(prompt);
      },
    }, icon("sparkles", 15), "开始评估匹配度");

    const cancelBtn = h("button", { class: "btn btn-quiet", type: "button", onclick: () => this.closeModal() }, "取消");
    this.openModal(
      `评估${this.name}与岗位的匹配度`,
      "直接粘贴岗位 JD，30 秒获得带原文依据的匹配分析与面试建议。",
      ta,
      [info, h("div", { class: "modal-actions" }, cancelBtn, submitBtn)],
      "modal-jd",
    );
    requestAnimationFrame(() => ta.focus());
  }

  async openResumeModal() {
    if (!this.opts.resumeUrl) return;
    const container = h("div", { class: "resume-modal-content" },
      h("div", { class: "working" }, h("span", { class: "dots" }, h("span"), h("span"), h("span")), "正在加载完整简历…"),
    );
    const printBtn = h("button", {
      class: "btn btn-ghost btn-sm",
      type: "button",
      disabled: true,
      onclick: () => window.print(),
    }, icon("printer", 14), "打印 / 另存 PDF");
    const contactBtn = h("button", {
      class: "btn btn-primary btn-sm",
      type: "button",
      onclick: () => {
        this.closeModal();
        this.showLead();
      },
    }, icon("calendar", 14), `联系${this.name}`);

    this.openModal(
      `${this.name} · 完整简历`,
      "展示内容已按候选人的隐私边界自动脱敏，支持打印或另存为 PDF。",
      container,
      [h("span", { class: "muted" }, "需要项目深挖？关闭后直接向 AI 提问"), h("div", { class: "modal-actions" }, printBtn, contactBtn)],
      "modal-resume",
    );

    try {
      if (!this._resumeCache) {
        this._resumeCache = await api.get(this.opts.resumeUrl);
      }
      const data = this._resumeCache;
      clear(container);
      if (data.redacted) {
        container.append(h("div", { class: "resume-privacy-note" },
          icon("shield", 14),
          "隐私保护提示：手机、邮箱、期望薪资等私密字段已按候选人设置隐藏，可通过「预约面试 / 留联系方式」直接联系本人。",
        ));
      }
      if (data.content) {
        container.append(renderResumeDoc(data.content));
      } else {
        container.append(h("p", { class: "empty" }, "暂未上传可预览的简历正文，可直接通过对话向 AI 了解候选人经历。"));
      }
      const extraDocs = (data.docs || []).filter((d) => !d.is_resume);
      if (extraDocs.length) {
        container.append(
          h("div", { class: "resume-extra-docs" },
            h("div", { class: "resume-extra-title" }, "知识库还包含以下深度项目资料（可直接向 AI 追问细节）："),
            h("div", { class: "resume-doc-chips" }, extraDocs.map((d) =>
              h("button", {
                class: "doc-chip",
                type: "button",
                onclick: () => {
                  this.closeModal();
                  this.send(`请详细介绍一下「${d.title}」的背景、你的核心职责、技术方案和最终量化成果`);
                },
              }, icon("file", 13), d.title),
            )),
          ),
        );
      }
      printBtn.disabled = !data.content;
    } catch (err) {
      clear(container);
      container.append(h("div", { class: "error-row" }, err.message || "简历加载失败，请稍后重试"));
    }
  }

  // ------------------------------------------------------------ 发送
  onKey(e) {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !COARSE) {
      e.preventDefault();
      this.submit();
    }
  }

  autosize() {
    this.input.style.height = "auto";
    this.input.style.height = Math.min(this.input.scrollHeight, 168) + "px";
    this.updateComposer();
  }

  updateComposer() {
    if (!this.sendBtn) return;
    const canSend = !this.busy && !!this.input.value.trim();
    this.sendBtn.disabled = !this.busy && !canSend;
    this.sendBtn.setAttribute("aria-label", this.busy ? "停止" : "发送");
    this.sendBtn.title = this.busy ? "停止回答" : "发送";
    clear(this.sendBtn).append(icon(this.busy ? "stop" : "send"));
    for (const el of this.root.querySelectorAll(".chip, .quick-pill")) el.disabled = this.busy;
  }

  submit() {
    if (this.busy) return;
    const text = this.input.value.trim();
    if (!text) return;
    this.input.value = "";
    this.autosize();
    this.send(text);
  }

  send(text) {
    if (this.busy) return;
    text = text.trim();
    if (!text) return;
    this.busy = true;
    this.updateComposer();

    if (!this.messages.length) {
      this.messages.push({ id: ++seq, role: "agent", intro: true, text: this.greeting() });
    }
    this.messages.push({ id: ++seq, role: "user", text });
    const m = { id: ++seq, role: "agent", text: "", streaming: true, working: "正在翻阅资料并整理回答", status: "", sources: [] };
    this.messages.push(m);
    this.renderAll(true);
    this.save();
    this.run(m, text);
  }

  async run(m, text) {
    this.controller = new AbortController();
    this.thread.style.scrollBehavior = "auto";
    try {
      await streamChat(this.chatUrl(), { message: text, session_id: this.sessionId }, {
        meta: (d) => {
          if (d.session_id) {
            this.sessionId = d.session_id;
            this.save();
          }
          if (d.status) m.status = d.status;
        },
        status: (d) => {
          m.working = d.text;
          if (!m.text) this.paintAgent(m);
          this.scroll();
        },
        delta: (d) => {
          if (!m.text) {
            m.working = null;
            clear(m.body);
            m.body.append((m.richEl = this.richOf(m)));
          }
          m.text += d.text;
          const fresh = this.richOf(m);
          m.richEl.replaceWith(fresh);
          m.richEl = fresh;
          this.scroll();
        },
        reset: () => {
          m.text = "";
          m.working = "正在整理";
          this.paintAgent(m);
        },
        sources: (d) => {
          m.sources = d.items || [];
          const remap = new Map(m.sources.map((s) => [String(s.key), s.n]));
          m.text = m.text.replace(/\[(\d{1,3})\]/g, (whole, k) => (remap.has(k) ? `[${remap.get(k)}]` : ""));
        },
        error: (d) => {
          m.error = d.message || "这次没有答上来";
        },
      }, this.controller.signal);
    } catch (err) {
      if (err.name === "AbortError") m.aborted = true;
      else m.error = err.message || "网络出了点问题";
    } finally {
      m.streaming = false;
      m.working = null;
      this.busy = false;
      this.controller = null;
      this.thread.style.scrollBehavior = "";
      if (!m.error && !m.aborted && !m.text) m.error = "这次没有收到回答，请再试一次。";
      if (m.text && m.error) m.error = null;
      this.paintAgent(m);
      this.updateComposer();
      this.save();
      this.scroll(true);
      this.opts.onTurn?.(m);
    }
  }

  chatUrl() {
    return this.opts.chatUrl;
  }

  stop() {
    this.controller?.abort();
  }

  retry(m) {
    const i = this.messages.indexOf(m);
    if (i < 1 || this.busy) return;
    const text = this.messages[i - 1].text;
    this.messages.splice(i - 1, 2);
    this.send(text);
  }

  // ------------------------------------------------------------ 留下联系方式
  leadCard() {
    const name = h("input", { class: "field", placeholder: "您的称呼 / 公司（选填）", maxlength: 30, "aria-label": "称呼" });
    const contact = h("input", { class: "field", placeholder: "手机 / 邮箱 / 微信（必填）", maxlength: 120, "aria-label": "联系方式" });
    const note = h("textarea", { class: "field", rows: 2, placeholder: "岗位名称或方便沟通的时间（选填）", maxlength: 500, "aria-label": "补充说明" });
    const btn = h("button", { class: "btn btn-primary btn-sm", type: "button" }, "转达给" + this.name);
    const info = h("span", { class: "muted", "aria-live": "polite" });

    const intents = h("div", { class: "lead-intents" }, LEAD_INTENTS.map((label) =>
      h("button", {
        class: "intent-pill",
        type: "button",
        onclick: (e) => {
          const active = e.currentTarget.classList.toggle("is-selected");
          if (active && !note.value.includes(label)) {
            note.value = note.value ? `${note.value.trim()}；${label}` : `${label}：`;
            note.focus();
          }
        },
      }, label),
    ));

    const card = h(
      "div", { class: "lead" },
      h("div", { class: "lead-title" }, icon("calendar", 16), `留下联系方式，${this.name}会直接与您对接`),
      intents,
      h("div", { class: "lead-row" }, name, contact),
      note,
      h("div", { class: "lead-actions" }, info, btn),
    );
    const submit = async () => {
      const value = contact.value.trim();
      if (value.length < 2) {
        info.textContent = "先填一个联系方式";
        contact.focus();
        return;
      }
      btn.disabled = true;
      info.textContent = "正在转达…";
      try {
        if (this.mode === "studio") {
          await new Promise((r) => setTimeout(r, 400));
          clear(card).append(h("div", { class: "lead-done" }, icon("check", 18), `已转达（主人模式下不会真的保存）`));
        } else {
          await api.post(this.opts.leadUrl, { session_id: this.sessionId, name: name.value, contact: value, note: note.value });
          clear(card).append(h("div", { class: "lead-done" }, icon("check", 18), `已转达，${this.name}会尽快联系您。`));
          this.leadEl = null;
          this.opts.onLead?.();
        }
      } catch (err) {
        info.textContent = err.message || "没有转达成功，再试一次";
        btn.disabled = false;
      }
    };
    btn.addEventListener("click", submit);
    return card;
  }

  showLead() {
    if (this.leadEl && this.leadEl.isConnected) {
      this.leadEl.scrollIntoView({ block: "nearest", behavior: "smooth" });
      this.leadEl.querySelector("input")?.focus();
      return;
    }
    this.leadEl = this.leadCard();
    this.threadInner.append(this.leadEl);
    this.scroll(true);
    this.leadEl.querySelector("input")?.focus();
  }

  // ------------------------------------------------------------ 存储
  save() {
    if (!this.storeKey) return;
    const data = {
      session: this.sessionId,
      messages: this.messages.map(({ id, role, text, status, sources, intro, open }) => ({ id, role, text, status, sources, intro, open })),
    };
    try {
      localStorage.setItem(this.storeKey, JSON.stringify(data));
    } catch {
      /* 存储满了就忽略 */
    }
  }

  restore() {
    if (!this.storeKey) return;
    try {
      const data = JSON.parse(localStorage.getItem(this.storeKey) || "null");
      if (!data || !Array.isArray(data.messages)) return;
      this.sessionId = data.session || null;
      this.messages = data.messages.filter((m) => m && (m.role === "user" || m.role === "agent"));
    } catch {
      /* 损坏的记录直接丢弃 */
    }
  }

  reset() {
    if (this.busy) this.stop();
    this.messages = [];
    this.sessionId = null;
    this.leadEl = null;
    if (this.storeKey) localStorage.removeItem(this.storeKey);
    this.renderAll(false);
    this.input.focus();
    toast("对话已清空");
  }

  scroll(force) {
    const el = this.thread;
    const near = el.scrollHeight - el.scrollTop - el.clientHeight < 160;
    if (force || near) el.scrollTop = el.scrollHeight;
  }
}
