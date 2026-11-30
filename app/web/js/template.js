// 简历模板注册中心：支持后续按 ID 替换/扩展前端模板，默认内置「单栏经典（ATS）」。
// 结构参照 Jake's Resume（GitHub 上使用最广的单栏 LaTeX 模板）与 Harvard 简历指南，
// 中文适配：不放假照片、技能进度条、图标和表格，招聘系统（ATS）能按顺序读出文字。

export const DEFAULT_TEMPLATE_ID = "classic";
const REGISTRY = new Map();

/**
 * 注册一套前端简历模板。
 * @param {string} id 唯一标识（如 "classic"）
 * @param {{ name: string, description?: string, render: (data: object, opts?: { placeholder?: boolean }) => string }} spec
 */
export function registerTemplate(id, spec) {
  const key = String(id || "").trim();
  if (!key || typeof spec?.render !== "function") {
    throw new Error("模板注册需要有效的 id 和 render(data, opts) 函数");
  }
  REGISTRY.set(key, {
    id: key,
    name: spec.name || key,
    description: spec.description || "",
    render: spec.render,
  });
}

export function getTemplate(id) {
  return REGISTRY.get(id) || REGISTRY.get(DEFAULT_TEMPLATE_ID);
}

export function listTemplates() {
  return [...REGISTRY.values()].map(({ id, name, description }) => ({ id, name, description }));
}

const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ESC[c]);
const clean = (s) => String(s ?? "").trim();

const MD_LINK = /\[([^\]\n]{1,100})\]\((https?:\/\/[^\s)"']+)\)/g;
const escLinks = (s) => esc(s).replace(MD_LINK, '<a href="$2" target="_blank" rel="noopener" style="color:#2443B0;text-decoration:underline">$1</a>');

function bullet(text, used) {
  const m = clean(text).match(/^(背景|挑战|目标|方案|职责|做法|结果|成效|收益|影响|实证)[：:]\s*(.*)$/);
  if (!m) return `<li>${escLinks(text)}</li>`;
  // 同一段里重复的标签只标第一次，避免「结果：… / 结果：…」像编辑残留
  if (used?.has(m[1])) return `<li>${escLinks(m[2])}</li>`;
  used?.add(m[1]);
  return `<li><strong class="r-lab">${esc(m[1])}</strong>：${escLinks(m[2])}</li>`;
}

function period(text) {
  return clean(text) ? `<p class="r-period">${esc(text)}</p>` : `<p class="r-period"></p>`;
}

function section(title, body) {
  return `<section class="r-sec"><h2 class="r-h">${esc(title)}</h2>${body}</section>`;
}

function entry(periodText, title, sub, bullets) {
  const head = [
    clean(title) ? `<strong class="r-org">${esc(title)}</strong>` : "",
    clean(sub) ? `<span class="r-role">${esc(sub)}</span>` : "",
  ].join("");
  const list = (bullets || []).filter((b) => clean(b));
  const used = new Set();
  return `<div class="r-item">${period(periodText)}<div class="r-body">
    ${head ? `<p class="r-line">${head}</p>` : ""}
    ${list.length ? `<ul class="r-bullets">${list.map((b) => bullet(b, used)).join("")}</ul>` : ""}
  </div></div>`;
}

function renderClassicHTML(data, { placeholder = false } = {}) {
  const d = data || {};
  const b = d.basic || {};
  const o = d.objective || {};
  const exps = (d.experiences || []).filter((e) => clean(e.company) || (e.bullets || []).some(clean));
  const projs = (d.projects || []).filter((p) => clean(p.name) || (p.bullets || []).some(clean));
  const edus = (d.education || []).filter((e) => clean(e.school) || clean(e.major) || clean(e.degree));
  const skills = (d.skills || []).filter((s) => clean(s.value));
  const extras = (d.extras || []).filter(clean);
  const summary = clean(d.summary);

  const blank = !clean(b.name) && !summary && !exps.length && !projs.length && !edus.length && !skills.length;
  if (blank && placeholder) {
    return `<article class="resume r-blank" lang="zh-CN">
      <header class="r-head"><div class="r-who"><h1 class="r-name">你的姓名</h1><p class="r-title">目标职位</p></div>
      <div class="r-contact"><span>城市 · 电话 · 邮箱</span></div></header>
      <div class="r-empty"><p>上传旧简历，或从左侧开始填写</p><p class="r-empty-sub">这里会实时排成一份 A4 简历</p></div>
    </article>`;
  }

  const contactLines = [
    [b.city, b.phone].map(clean).filter(Boolean).join(" · "),
    clean(b.email),
    clean(b.links),
  ].filter(Boolean);
  const titleBits = [clean(b.title), clean(b.years) ? (/经验/.test(b.years) ? b.years : `${b.years}经验`) : ""].filter(Boolean);
  const aim = [clean(o.roles)];
  if (clean(o.city)) aim.push(clean(o.city));
  if (clean(o.availability)) aim.push(/到岗/.test(o.availability) ? o.availability : `${clean(o.availability)}到岗`);
  if (clean(o.salary)) aim.push(/薪/.test(o.salary) ? o.salary : `期望 ${clean(o.salary)}`);
  const aimText = aim.filter(Boolean).join('<span class="r-dot">·</span>');

  const head = `<header class="r-head">
    <div class="r-who"><h1 class="r-name">${esc(b.name || "你的姓名")}</h1>
      ${titleBits.length ? `<p class="r-title">${esc(titleBits.join(" · "))}</p>` : ""}</div>
    ${contactLines.length ? `<div class="r-contact">${contactLines.map((x) => `<span>${esc(x)}</span>`).join("")}</div>` : ""}
  </header>`;

  const aimHtml = aimText
    ? `<section class="r-aim"><span class="r-aim-label">求职意向</span><p class="r-aim-text">${aimText}</p></section>`
    : "";

  const summaryHtml = summary ? section("个人总结", `<p class="r-summary">${esc(summary)}</p>`) : "";

  const expHtml = exps.length
    ? section("工作经历", `<div class="r-items">${exps.map((e) => entry(e.period, e.company, e.role, e.bullets)).join("")}</div>`)
    : "";

  const projHtml = projs.length
    ? section("项目经历", `<div class="r-items">${projs.map((p) => entry(p.period, p.name, p.role, p.bullets)).join("")}</div>`)
    : "";

  const skillHtml = skills.length
    ? section("专业技能", `<dl class="r-skills">${skills.map((s) => `<div class="r-skill"><dt>${esc(s.label || "技能")}</dt><dd>${esc(s.value)}</dd></div>`).join("")}</dl>`)
    : "";

  const eduHtml = edus.length
    ? section("教育背景", `<div class="r-items">${edus.map((e) => entry(e.period, e.school, [e.major, e.degree].map(clean).filter(Boolean).join(" · "), e.bullets)).join("")}</div>`)
    : "";

  const extraHtml = extras.length ? section("其他", `<ul class="r-bullets">${extras.map((b) => bullet(b, new Set())).join("")}</ul>`) : "";

  return `<article class="resume" lang="zh-CN">${head}${aimHtml}${summaryHtml}${expHtml}${projHtml}${skillHtml}${eduHtml}${extraHtml}</article>`;
}

registerTemplate(DEFAULT_TEMPLATE_ID, {
  name: "单栏经典 · ATS",
  description: "参照 Jake's Resume 与 Harvard 简历指南的单栏 ATS 模板，所见即所得。",
  render: renderClassicHTML,
});

export function renderResumeHTML(data, { placeholder = false, template = DEFAULT_TEMPLATE_ID } = {}) {
  return getTemplate(template).render(data, { placeholder });
}
