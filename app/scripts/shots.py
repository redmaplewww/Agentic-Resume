"""浏览器实测：用 Playwright 走一遍对话页和主人模式，截图到 shots/，并打印页面报错。

用法：py -3.12 scripts/shots.py [--base http://127.0.0.1:8790] [--keep]
"""

import argparse
import asyncio
import sys
from pathlib import Path

from playwright.async_api import async_playwright

OUT = Path(__file__).resolve().parent.parent / "shots"


async def wait_answer(page, timeout=90_000):
    # 等到出现一条「已完成」的回答（有 .msg-meta 或有正文且没有光标）
    await page.wait_for_function(
        """() => {
            const msgs = [...document.querySelectorAll('.msg.agent:not([data-id="0"])')];
            const last = msgs[msgs.length - 1];
            return last && !last.querySelector('.caret') && !last.querySelector('.working') && last.querySelector('.rich');
        }""",
        timeout=timeout,
    )
    await page.wait_for_timeout(500)


async def run(base: str, keep: bool) -> int:
    OUT.mkdir(exist_ok=True)
    errors = []
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        ctx = await browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1, locale="zh-CN")
        page = await ctx.new_page()
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)

        await page.goto(f"{base}/a/lin-yizhou", wait_until="networkidle")
        await page.evaluate("localStorage.clear()")
        await page.reload(wait_until="networkidle")
        await page.wait_for_selector(".hero-name")
        await page.screenshot(path=OUT / "01-hero-desktop.png")

        await page.click(".chip:nth-child(2)")
        await page.wait_for_timeout(1200)
        await page.screenshot(path=OUT / "02-working.png")
        await wait_answer(page)
        await page.screenshot(path=OUT / "03-answer.png")

        toggle = page.locator(".msg-meta .linklike").last
        if await toggle.count():
            await toggle.click()
            await page.wait_for_timeout(400)
            await page.locator(".source").first.click()
            await page.wait_for_timeout(400)
            await page.screenshot(path=OUT / "04-sources.png")

        await page.fill(".composer textarea", "期望薪资多少？")
        await page.keyboard.press("Enter")
        await wait_answer(page)
        await page.screenshot(path=OUT / "05-boundary-lead.png")

        await page.fill(".composer textarea", "会 Rust 吗？")
        await page.keyboard.press("Enter")
        await wait_answer(page)
        await page.screenshot(path=OUT / "06-gap.png", full_page=False)

        # 手机
        m = await browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True, locale="zh-CN")
        mp = await m.new_page()
        mp.on("pageerror", lambda e: errors.append(f"pageerror(mobile): {e}"))
        await mp.goto(f"{base}/a/lin-yizhou", wait_until="networkidle")
        await mp.evaluate("localStorage.clear()")
        await mp.reload(wait_until="networkidle")
        await mp.wait_for_selector(".hero-name")
        await mp.screenshot(path=OUT / "07-hero-mobile.png")
        await mp.click(".chip:nth-child(1)")
        await wait_answer(mp)
        await mp.screenshot(path=OUT / "08-answer-mobile.png")

        # 主人模式
        s = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        sp = await s.new_page()
        sp.on("pageerror", lambda e: errors.append(f"pageerror(studio): {e}"))
        await sp.goto(f"{base}/studio/lin-yizhou", wait_until="networkidle")
        await sp.wait_for_selector(".topbar")
        await sp.click(".text-btn")
        await sp.wait_for_timeout(700)
        await sp.screenshot(path=OUT / "09-studio-profile.png")
        await sp.click('.tab[data-tab="share"]')
        await sp.wait_for_timeout(300)
        await sp.screenshot(path=OUT / "10-studio-share.png")
        await sp.click('.tab[data-tab="activity"]')
        await sp.wait_for_timeout(900)
        await sp.screenshot(path=OUT / "11-studio-activity.png")

        await browser.close()
    if not keep:
        pass
    if errors:
        print("页面报错：")
        for e in errors:
            print("  ", e)
        return 1
    print("没有页面报错；截图在", OUT)
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8790")
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()
    sys.exit(asyncio.run(run(args.base, args.keep)))
