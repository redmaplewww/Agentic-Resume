"""固定内容的版面验收：不调用模型，用一份固定草稿出预览和 PDF，检查排版细节。"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import fitz
import httpx
from playwright.sync_api import expect, sync_playwright

BASE = "http://127.0.0.1:8790"
SHOTS = Path("shots")

DRAFT = {
    "basic": {"name": "周明", "title": "高级后端 / 基础架构", "city": "杭州", "years": "6 年",
              "phone": "139 0000 1234", "email": "zhouming.dev@example.com", "links": "github.com/zhouming-dev"},
    "objective": {"roles": "高级后端、基础架构", "city": "杭州、上海", "availability": "一个月内", "salary": "期望年薪 45-55 万"},
    "summary": "6 年后端经验，带 5 人小组从零搭建订单中台，大促峰值每秒 1.2 万单；擅长把复杂状态机收敛成可维护的模型。",
    "experiences": [
        {"period": "2022.03 - 至今", "company": "杭州云帆科技", "role": "后端技术负责人", "bullets": [
            "带 5 人小组从零搭建订单中台，支撑公司 3 条业务线。",
            "大促峰值每秒 1.2 万单。",
            "把订单状态机从 12 个状态收敛到 7 个，线上问题下降约 60%。",
            "推动支付回调幂等改造，重复入账投诉从每月 8 起降到 0。",
        ]},
        {"period": "2019.07 - 2022.02", "company": "上海拾光网络", "role": "高级后端工程师", "bullets": [
            "负责 SaaS 多租户权限和计费，服务 2000+ 企业客户。",
            "把单体拆成 4 个服务，发布耗时从 40 分钟降到 8 分钟。",
        ]},
        {"period": "2017.07 - 2019.06", "company": "南京极星信息", "role": "后端工程师", "bullets": [
            "开发电商后台订单、库存模块，QPS 从 800 优化到 3000。",
        ]},
    ],
    "projects": [
        {"name": "订单中台", "period": "2022.06 - 2024.12", "role": "负责人", "bullets": [
            "背景：三条业务线各自维护订单表，口径不一致，财务对账要两天。",
            "方案：统一订单模型 + 状态机 + 事件总线，提供下单、履约、售后三类 API。",
            "结果：接入 3 条业务线，对账时间从 2 天缩到 2 小时。",
            "结果：大促零故障。",
        ]},
    ],
    "skills": [
        {"label": "编程语言", "value": "Java（主力，6 年）、Go（2 年）"},
        {"label": "框架与架构", "value": "Spring Boot、DDD"},
        {"label": "数据与中间件", "value": "MySQL、Redis、Kafka"},
        {"label": "基础设施", "value": "Kubernetes"},
    ],
    "education": [{"period": "2013.09 - 2017.06", "school": "南京理工大学", "major": "计算机科学与技术", "degree": "本科", "bullets": []}],
    "extras": ["2025 年公司内部技术分享《订单状态机的收敛》获最佳分享", "英语 CET-6，可读写技术文档"],
    "suggested_questions": ["订单中台团队怎么分工？", "峰值每秒 1.2 万单怎么测的？", "状态机 12 减到 7，砍了哪些？"],
    "materials": [],
}


def main() -> int:
    SHOTS.mkdir(exist_ok=True)
    httpx.put(f"{BASE}/api/build/draft", json={"draft": DRAFT}, timeout=30).raise_for_status()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 940}, device_scale_factor=2, accept_downloads=True)
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{BASE}/studio", wait_until="networkidle")
        page.locator(".bw-rail-list li").nth(4).click()
        expect(page.locator(".bw-check-row.is-ok")).to_have_count(7, timeout=15000)
        expect(page.locator(".bw-sheet .r-summary")).to_be_visible()
        page.screenshot(path=str(SHOTS / "build-fixture-editor.png"))
        with page.expect_download(timeout=120000) as dl:
            page.get_by_role("button", name=re.compile("下载 PDF")).click()
        pdf = SHOTS / "build-fixture.pdf"
        dl.value.save_as(str(pdf))
        doc = fitz.open(pdf)
        doc[0].get_pixmap(dpi=150).save(str(SHOTS / "build-fixture-page1.png"))
        print("PDF 页数：", len(doc), "大小：", pdf.stat().st_size)

        # 手机版面：欢迎页与预览
        mobile = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
        mobile.goto(f"{BASE}/studio", wait_until="networkidle")
        expect(mobile.locator(".bw-peek")).to_be_visible()
        mobile.screenshot(path=str(SHOTS / "build-fixture-mobile-edit.png"))
        mobile.locator(".bw-preview").scroll_into_view_if_needed()
        mobile.screenshot(path=str(SHOTS / "build-fixture-mobile-preview.png"))
        print("手机端欢迎页与预览截图完成；JS 错误：", errors or "无")
        browser.close()
    httpx.put(f"{BASE}/api/build/draft", json={"draft": {}}, timeout=30)
    return 0


if __name__ == "__main__":
    sys.exit(main())
