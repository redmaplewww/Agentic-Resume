// 主题切换：「纸墨」（paper，保留版）与「夜航」（lumen，新科技版）。
// 默认 lumen；支持 URL ?theme=paper|lumen 与 localStorage 持久化。旧值 tech 自动迁移到 lumen。
import { h, icon } from "./dom.js";

const KEY = "luwen:theme";
const VALID = new Set(["lumen", "paper"]);
const DEFAULT = "lumen";
const THEME_COLORS = { lumen: "#0C1017", paper: "#F3F1EA" };
const listeners = new Set();

const normalize = (t) => (t === "tech" ? "lumen" : t);

export function getTheme() {
  const cur = document.documentElement.dataset.theme;
  return VALID.has(cur) ? cur : DEFAULT;
}

export function applyTheme(theme, { persist = true } = {}) {
  const t = normalize(theme);
  const next = VALID.has(t) ? t : DEFAULT;
  document.documentElement.dataset.theme = next;
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", THEME_COLORS[next]);
  if (persist) {
    try { localStorage.setItem(KEY, next); } catch { /* ignore */ }
  }
  for (const fn of listeners) fn(next);
  return next;
}

export function initTheme() {
  const q = normalize(new URLSearchParams(location.search).get("theme"));
  if (VALID.has(q)) return applyTheme(q, { persist: true });
  let saved = "";
  try { saved = normalize(localStorage.getItem(KEY) || ""); } catch { /* ignore */ }
  return applyTheme(VALID.has(saved) ? saved : DEFAULT, { persist: VALID.has(saved) });
}

export function toggleTheme() {
  return applyTheme(getTheme() === "lumen" ? "paper" : "lumen");
}

export function themeSwitchButton() {
  const label = h("span");
  const btn = h("button", { class: "theme-toggle", type: "button", onclick: () => toggleTheme() }, icon("theme", 14), label);
  const sync = (t) => {
    const dark = t === "lumen";
    label.textContent = dark ? "纸墨" : "夜航";
    btn.title = dark ? "切换到「纸墨」版" : "切换到「夜航」版";
    btn.setAttribute("aria-label", btn.title);
  };
  sync(getTheme());
  listeners.add(sync);
  return btn;
}
