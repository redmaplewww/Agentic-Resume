"""把简历模板 HTML 渲染成 PDF。

用 Playwright（Chromium）的打印通道，和浏览器预览同一套 HTML/CSS，所见即所得。
这是一个本地工具，但渲染的 HTML 来自请求体，所以关掉 JS、拦掉一切外部/本地文件请求，
只允许 data: 资源，避免被当成读本地文件的通道。
"""

from __future__ import annotations

MAX_HTML_CHARS = 400_000


class PDFError(RuntimeError):
    pass


def _guard(route) -> None:
    url = route.request.url
    if url.startswith(("data:", "about:", "blob:")):
        route.continue_()
    else:
        route.abort()


def render_pdf(html: str) -> bytes:
    if not html or len(html) > MAX_HTML_CHARS:
        raise PDFError("简历内容为空或过大，无法导出")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover
        raise PDFError("没有安装 Playwright，无法导出 PDF") from exc
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            context = browser.new_context(java_script_enabled=False)
            page = context.new_page()
            page.route("**/*", _guard)
            page.set_content(html, wait_until="load")
            page.emulate_media(media="print")
            pdf = page.pdf(format="A4", print_background=True, prefer_css_page_size=True,
                           margin={"top": "0", "bottom": "0", "left": "0", "right": "0"})
            browser.close()
            return pdf
    except Exception as exc:  # noqa: BLE001
        raise PDFError(f"PDF 渲染失败：{exc.__class__.__name__}") from exc
