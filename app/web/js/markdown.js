// 把模型输出的轻量 Markdown 渲染成 DOM：段落、列表、加粗、行内代码，以及 [n] 引用角标。
// 先整体转义再拼 HTML，不会被注入。

function escapeHtml(s) {
  return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

const LIST = /^(?:[-*•·]|\d{1,2}[.、)）])\s+(.*)$/;

export function renderRich(text, { citations = true } = {}) {
  const wrap = document.createElement("div");
  wrap.className = "rich";
  const src = String(text || "");
  if (!src) return wrap;

  let html = escapeHtml(src)
    .replace(/\[([^\]\n]{1,120})\]\((https?:\/\/[^\s)"'<>]+)\)/g, '<a class="tx-ext-link" href="$2" target="_blank" rel="noopener">$1 ↗</a>')
    .replace(/(^|[\s(（:：、，。；])(https?:\/\/[^\s)"'<>，。；、）]+)/g, '$1<a class="tx-ext-link" href="$2" target="_blank" rel="noopener">$2 ↗</a>')
    .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>")
    .replace(/`([^`\n]+)`/g, "<code>$1</code>");
  if (citations === "dot") {
    // 流式输出时编号还没定，先画成小圆点
    html = html.replace(/\[(\d{1,3})\]/g, '<sup class="cite cite-pending"></sup>');
  } else if (citations) {
    html = html.replace(/\[(\d{1,3})\]/g, '<sup class="cite" data-n="$1" role="button" tabindex="0" aria-label="查看依据 $1">$1</sup>');
  }

  const out = [];
  let list = false;
  let para = [];
  const closeList = () => {
    if (list) {
      out.push("</ul>");
      list = false;
    }
  };
  const flush = () => {
    if (para.length) {
      out.push(`<p>${para.join("<br>")}</p>`);
      para = [];
    }
  };
  for (const raw of html.split("\n")) {
    const line = raw.trim();
    const heading = line.match(/^#{1,6}\s+(.*)$/);
    if (heading) {
      flush();
      closeList();
      para.push(`<strong>${heading[1]}</strong>`);
      continue;
    }
    const item = line.match(LIST);
    if (item) {
      flush();
      if (!list) {
        out.push("<ul>");
        list = true;
      }
      out.push(`<li>${item[1]}</li>`);
      continue;
    }
    if (!line) {
      flush();
      closeList();
      continue;
    }
    closeList();
    para.push(line);
  }
  flush();
  closeList();
  wrap.innerHTML = out.join("");
  return wrap;
}

/** 纯文本版（去掉 Markdown 记号），用于列表和标题等处。 */
export function plainText(text) {
  return String(text || "")
    .replace(/\[(\d{1,3})\]/g, "")
    .replace(/\*\*([^*]+)\*\*/g, "$1")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/^#{1,6}\s+/gm, "")
    .trim();
}

/** 渲染完整简历预览的 Markdown（保留一二三级标题层级）。 */
export function renderResumeDoc(text) {
  const wrap = document.createElement("div");
  wrap.className = "resume-doc";
  const src = String(text || "");
  if (!src) return wrap;

  const html = escapeHtml(src)
    .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>")
    .replace(/`([^`\n]+)`/g, "<code>$1</code>");

  const out = [];
  let list = false;
  let para = [];
  const closeList = () => {
    if (list) {
      out.push("</ul>");
      list = false;
    }
  };
  const flush = () => {
    if (para.length) {
      out.push(`<p>${para.join("<br>")}</p>`);
      para = [];
    }
  };
  for (const raw of html.split("\n")) {
    const line = raw.trim();
    const hMatch = line.match(/^(#{1,3})\s+(.*)$/);
    if (hMatch) {
      flush();
      closeList();
      const lvl = hMatch[1].length;
      out.push(`<h${lvl}>${hMatch[2]}</h${lvl}>`);
      continue;
    }
    const item = line.match(LIST);
    if (item) {
      flush();
      if (!list) {
        out.push("<ul>");
        list = true;
      }
      out.push(`<li>${item[1]}</li>`);
      continue;
    }
    if (!line) {
      flush();
      closeList();
      continue;
    }
    closeList();
    para.push(line);
  }
  flush();
  closeList();
  wrap.innerHTML = out.join("");
  return wrap;
}
