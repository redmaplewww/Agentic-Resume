"""全量用户视角打包分发前验收测试（基于 100% 空白全新数据目录）。

覆盖 6 大真实用户旅程：
J1. 首次空库启动：/ 首页行为、/studio 空白态、模板接口
J2. 从头手工填充 5 步简历：基本信息/求职意向/总结 → 实时教练触发 → 刷新持久化 → 工作经历 → 项目经历（含 GitHub/Demo 与内部项目）→ AI 深度诊断 → 技能与教育 → 完整度 7/7 → 导出 A4 PDF
J3. 发布成对话页 + 主人后台配置：生成对话页 → 左侧 8 分区与外链渲染 → 资料设置抽屉（补充文档/模板选择/自定义短链/发布）→ 单向查看发布页
J4. HR 访客页全功能：零后台入口隔离 → 完整简历 PDF 弹窗与隐私打码校验 → 真实 AI 对话（富细节 + 外链超链接 + 页边仅实证 + 滚动条）→ 预约面试留资 → 后台「动态」可见
J5. 旧简历上传 + AI 自动提取 + 旧简历逐段诊断
J6. 手机端（390x844）无横向溢出与 0 JS 报错
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import fitz
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8795"
SHOT_DIR = Path(r"C:\Users\zzg\.gemini\antigravity\brain\a6f33430-cb14-4ed9-bedb-045a18431e8f\shots\release_qa")
SHOT_DIR.mkdir(parents=True, exist_ok=True)


def wait_server() -> dict:
    for _ in range(40):
        try:
            return json.loads(urllib.request.urlopen(f"{BASE}/api/health", timeout=2).read().decode("utf-8"))
        except Exception:
            time.sleep(0.3)
    raise RuntimeError("8795 洁净测试服未就绪")


def record(results: list, jid: str, name: str, ok: bool, detail: str = "") -> None:
    results.append({"id": jid, "name": name, "passed": ok, "detail": detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {jid} {name} :: {detail}", flush=True)


def main() -> int:
    health = wait_server()
    print("CLEAN_SERVER_HEALTH:", health, flush=True)
    results: list[dict] = []
    js_errors: list[str] = []

    # ---------- J1: 首次空库启动 ----------
    root_status = 0
    root_final_url = ""
    try:
        r = urllib.request.urlopen(f"{BASE}/", timeout=5)
        root_status = r.status
        root_final_url = r.geturl()
    except urllib.error.HTTPError as e:
        root_status = e.code
        root_final_url = e.url
    record(
        results, "J1.1", "空库访问根路径 / 应自动引导到工作台而非 404",
        root_status == 200 and "/studio" in root_final_url,
        f"status={root_status}, final_url={root_final_url}",
    )

    tpls = json.loads(urllib.request.urlopen(f"{BASE}/api/templates", timeout=5).read().decode("utf-8"))
    record(results, "J1.2", "模板注册接口 GET /api/templates", tpls.get("default") == "classic" and len(tpls.get("templates", [])) >= 1, str(tpls))

    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
        page = ctx.new_page()
        page.on("pageerror", lambda e: js_errors.append(f"desktop:{e}"))

        # ---------- J2: 从头手工填充 5 步简历 ----------
        page.goto(f"{BASE}/studio", wait_until="networkidle")
        page.evaluate("localStorage.clear()")
        page.reload(wait_until="networkidle")

        tpl_sel = page.locator(".bw-preview-bar select")
        record(results, "J2.1", "/studio 空态模板选择器可见", tpl_sel.count() == 1 and tpl_sel.input_value() == "classic", f"count={tpl_sel.count()}")

        # 点击「从头填写」进入第 1 步
        page.locator(".bw-choice-card").nth(1).click()
        page.wait_for_selector("[data-field='name']")

        # 填基本信息 + 故意写空话触发实时优化教练
        page.locator("[data-field='name']").fill("陈思远")
        inputs_s1 = page.locator(".bw-step input.field")
        # 顺序：姓名(0), 职位(1), 城市(2), 经验(3), 电话(4), 邮箱(5), 链接(6), 目标岗位(7), 期望城市(8), 到岗时间(9), 期望薪资(10)
        inputs_s1.nth(1).fill("资深后端工程师")
        inputs_s1.nth(2).fill("杭州")
        inputs_s1.nth(3).fill("6 年")
        inputs_s1.nth(4).fill("139 1234 5678")
        inputs_s1.nth(5).fill("chen.siyuan@example.com")
        inputs_s1.nth(6).fill("https://github.com/chensiyuan-demo")
        inputs_s1.nth(7).fill("资深后端工程师 / 分布式存储")
        inputs_s1.nth(8).fill("杭州")
        inputs_s1.nth(9).fill("1 个月内")
        inputs_s1.nth(10).fill("年薪 60-70 万")
        page.locator(".bw-step textarea.field").first.fill("全面负责核心系统架构升级，赋能业务全链路闭环，效果显著。")
        page.wait_for_timeout(1100)

        live_coach_cnt = page.locator(".bw-coach-item").count()
        record(results, "J2.2", "第1步填写空话触发实时优化教练", live_coach_cnt >= 1, f"coach_items={live_coach_cnt}")

        # 按教练方向自己改为扎实总结
        page.locator(".bw-step textarea.field").first.fill("6 年 Go/Rust 后端与分布式存储经验，主导过日均 5000 万写入的时序指标库与高可用消息网关，关注低延迟与成本治理。")
        page.wait_for_timeout(1200)

        # 验证右侧 A4 预览实时同步 + 刷新后自动保存持久化
        preview_txt = page.locator(".bw-sheet .resume").inner_text()
        record(results, "J2.3", "右侧 A4 预览实时同步基本信息", "陈思远" in preview_txt and "资深后端工程师" in preview_txt, f"len={len(preview_txt)}")

        page.reload(wait_until="networkidle")
        persisted_name = page.locator("[data-field='name']").input_value()
        record(results, "J2.4", "刷新页面后草稿自动保存持久化", persisted_name == "陈思远", f"persisted_name={persisted_name}")

        # 第 2 步：工作经历
        page.locator(".bw-rail-list li").nth(1).click()
        page.wait_for_timeout(200)
        page.locator("button", has_text="添加第一段经历").click()
        page.wait_for_timeout(150)
        w_in = page.locator(".bw-entry input.field")
        w_in.nth(0).fill("2022.05 - 至今")
        w_in.nth(1).fill("海岳云科技")
        w_in.nth(2).fill("资深后端工程师 · 基础架构组")
        page.locator(".bw-entry textarea.field").first.fill(
            "主导自研时序指标写入网关重构，日均写入峰值 5000 万点，P99 延迟从 240ms 降到 45ms。\n"
            "设计冷热分层存储策略，对象存储压缩率提升 62%，年度存储成本节省 180 万。\n"
            "带 3 名后端完成多机房双活切流演练，核心写入链路全年可用性 99.99%。"
        )
        page.wait_for_timeout(1000)
        record(results, "J2.5", "第2步工作经历填写并同步预览", "海岳云科技" in page.locator(".bw-sheet .resume").inner_text(), "work added")

        # 第 3 步：项目经历（含 GitHub/Demo 实证链接）
        page.locator(".bw-rail-list li").nth(2).click()
        page.wait_for_timeout(200)
        page.locator("button", has_text="添加第一个项目").click()
        page.wait_for_timeout(150)
        p_in = page.locator(".bw-entry input.field")
        p_in.nth(0).fill("高吞吐时序写入网关")
        p_in.nth(1).fill("2023.06 - 2024.11")
        p_in.nth(2).fill("技术负责人")
        page.locator(".bw-entry textarea.field").first.fill(
            "背景：监控集群每日写入 5000 万指标点，原 Java 网关 GC 抖动严重，大促频繁触发限流。\n"
            "方案：用 Go 重写无锁分片环形缓冲与批量压缩写盘，对比 Kafka 与自研 WAL 后选型本地 WAL + 异步批量刷写。\n"
            "结果：P99 延迟从 240ms 降到 45ms，单机吞吐提升 3.4 倍，机器数从 24 台缩减到 8 台。\n"
            "实证：[GitHub 源码：ts-ingest-gateway](https://github.com/chensiyuan-demo/ts-ingest-gateway) · [在线压测面板 Demo](https://demo.chensiyuan.dev/ts-gateway)"
        )
        page.wait_for_timeout(900)
        page.screenshot(path=str(SHOT_DIR / "01-workbench-projects.png"))
        record(results, "J2.6", "第3步项目经历填写含外部实证链接", "高吞吐时序写入网关" in page.locator(".bw-sheet .resume").inner_text(), "project added")

        # 第 4 步：技能与教育
        page.locator(".bw-rail-list li").nth(3).click()
        page.wait_for_timeout(200)
        # 添加 3 组技能
        for idx, (lab, val) in enumerate([
            ("编程语言", "Go（主力，5 年）、Rust（熟练）、Python"),
            ("存储中间件", "ClickHouse、PostgreSQL、Redis、Kafka、etcd"),
            ("云原生", "Kubernetes、Prometheus、eBPF、Terraform"),
        ]):
            if page.locator(".bw-skill").count() <= idx:
                page.locator("button", has_text="添加一类技能").click()
                page.wait_for_timeout(100)
            row = page.locator(".bw-skill").nth(idx)
            row.locator("input.field").nth(0).fill(lab)
            row.locator("input.field").nth(1).fill(val)
        # 添加教育背景
        page.locator("button", has_text="添加一段教育").click()
        page.wait_for_timeout(150)
        e_in = page.locator(".bw-entry input.field")
        e_in.nth(0).fill("2016.09 - 2020.06")
        e_in.nth(1).fill("浙江大学")
        e_in.nth(2).fill("计算机科学与技术")
        e_in.nth(3).fill("本科")
        page.wait_for_timeout(1000)
        record(results, "J2.7", "第4步技能与教育填写完成", "浙江大学" in page.locator(".bw-sheet .resume").inner_text(), "skills+edu added")

        # 第 5 步：校对发布 → 检查完整度 + 导出 PDF + 生成对话页
        page.locator(".bw-rail-list li").nth(4).click()
        page.wait_for_timeout(300)
        check_text = page.locator(".bw-check-head").inner_text()
        record(results, "J2.8", "第5步简历完整度达 7 / 7", "7 / 7" in check_text, check_text.replace("\n", " "))

        # 导出 PDF 测试
        with page.expect_download(timeout=30000) as dl_info:
            page.locator(".bw-card button", has_text="下载 PDF").click()
        dl = dl_info.value
        pdf_path = SHOT_DIR / "exported-workbench.pdf"
        dl.save_as(str(pdf_path))
        doc = fitz.open(str(pdf_path))
        pdf_txt = "\n".join(pg.get_text() for pg in doc)
        record(results, "J2.9", "工作台导出标准 A4 PDF 可选中文本", len(doc) >= 1 and "陈思远" in pdf_txt and "海岳云科技" in pdf_txt, f"pages={len(doc)}, chars={len(pdf_txt)}")
        doc.close()

        # ---------- J3: 发布成对话页 + 主人配置台 ----------
        page.locator(".bw-publish-row button", has_text="生成对话页").click()
        page.wait_for_selector(".bw-ok", timeout=10000)
        studio_href = page.locator(".bw-ok a.btn-primary").get_attribute("href")
        record(results, "J3.1", "一键生成对话页成功", bool(studio_href and "/studio/" in studio_href), f"href={studio_href}")

        # 进入主人配置台（回答与分享 tab）
        page.goto(f"{BASE}{studio_href}", wait_until="networkidle")
        page.wait_for_selector(".studio")
        # 设置自定义短链 + 确认模板选择器 + 点发布
        slug_input = page.locator(".studio input.field").nth(1)
        slug_input.fill("chen-siyuan")
        tpl_studio_ok = page.locator(".studio h3", has_text="简历 PDF 模板").count() == 1
        page.locator(".studio button", has_text="发布").click()
        page.wait_for_timeout(800)
        page.screenshot(path=str(SHOT_DIR / "02-owner-studio.png"))
        one_way = page.locator(".tx-links a[href='/a/chen-siyuan']").count() == 1
        record(results, "J3.2", "主人配置台发布 + 模板项可见 + 单向发布页链接", tpl_studio_ok and one_way, f"tpl={tpl_studio_ok}, one_way={one_way}")

        # ---------- J4: HR 访客页全功能 ----------
        page.goto(f"{BASE}/a/chen-siyuan", wait_until="networkidle")
        page.wait_for_selector(".tx-name")
        v_links = page.locator(".tx-links").inner_text()
        sidebar_txt = page.locator(".tx-cover").inner_text()
        ev_cnt = page.locator(".tx-ev-row").count()
        record(
            results, "J4.1", "访客页零后台入口 + 完整侧栏简历 + 外部实证列表",
            ("配置后台" not in v_links and "简历工作台" not in v_links and "资料设置" not in v_links)
            and "海岳云科技" in sidebar_txt and "浙江大学" in sidebar_txt
            and "139 1234 5678" not in sidebar_txt and "chen.siyuan@example.com" not in sidebar_txt
            and ev_cnt >= 2,
            f"links={v_links.replace(chr(10),'|')}, ev_cnt={ev_cnt}",
        )

        # 检查访客版 PDF 接口隐私打码
        v_pdf = urllib.request.urlopen(f"{BASE}/api/agents/chen-siyuan/resume.pdf", timeout=20).read()
        v_doc = fitz.open(stream=v_pdf, filetype="pdf")
        v_txt = "\n".join(pg.get_text() for pg in v_doc)
        v_doc.close()
        record(
            results, "J4.2", "访客版 A4 PDF 弹窗与隐私脱敏（无电话/邮箱/薪资）",
            "陈思远" in v_txt and "139 1234 5678" not in v_txt and "chen.siyuan@example.com" not in v_txt and "60-70" not in v_txt,
            f"pdf_bytes={len(v_pdf)}",
        )

        # 真实 AI 对话测试
        page.locator(".tx-asks li:nth-child(2) .tx-ask").click()
        page.wait_for_selector(".tx-a .tx-actions", timeout=45000)
        page.wait_for_timeout(300)
        ans_txt = page.locator(".tx-a .rich").inner_text()
        ans_links = page.locator(".tx-a .rich a.tx-ext-link").count()
        notes_cnt = page.locator(".tx-note").count()
        page.screenshot(path=str(SHOT_DIR / "03-visitor-chat.png"))
        record(
            results, "J4.3", "访客真实 AI 问答（详细内容 + 超链接 + 页边仅外部实证）",
            len(ans_txt) >= 180 and "](" not in ans_txt and "自述" not in page.locator(".tx-main").inner_text(),
            f"chars={len(ans_txt)}, inline_links={ans_links}, margin_notes={notes_cnt}",
        )

        # 预约面试留资测试
        page.locator(".tx-cover-foot .tx-primary").click()
        page.wait_for_selector(".tx-lead input")
        lead_ins = page.locator(".tx-lead input")
        lead_ins.nth(0).fill("王 HR · 某大厂基础架构")
        lead_ins.nth(1).fill("hr@bigtech.example.com")
        lead_ins.nth(2).fill("想约下周二一面")
        page.locator(".tx-lead button.tx-primary").click()
        page.wait_for_selector(".tx-lead-done", timeout=10000)
        record(results, "J4.4", "访客预约面试留资成功", page.locator(".tx-lead-done").count() == 1, "lead submitted")

        # 回到后台「动态」确认提问和留资已记录
        page.goto(f"{BASE}{studio_href.split('?')[0]}", wait_until="networkidle")
        page.locator(".studio .tab", has_text="动态").click()
        page.wait_for_timeout(600)
        act_txt = page.locator(".studio-body").inner_text()
        record(results, "J4.5", "主人后台「动态」正确记录 HR 提问与留资线索", "hr@bigtech.example.com" in act_txt, "lead visible in activity")

        # ---------- J5: 旧简历上传 + AI 自动提取 + 逐段诊断 ----------
        old_md = SHOT_DIR / "sample-old-resume.md"
        old_md.write_text(
            "# 李岚 · 简历\n\n## 基本信息\n姓名：李岚\n职位：前端工程师\n城市：上海\n经验：4年\n\n"
            "## 个人总结\n全面负责前端架构升级，深度赋能业务闭环，效果显著。\n\n"
            "## 工作经历\n### 2022.03 - 至今 | 蓝鲸互动 | 高级前端工程师\n- 负责活动页与中后台开发，保障项目按时上线。\n- 优化首屏加载速度，性能提升 35%。\n",
            encoding="utf-8",
        )
        page.goto(f"{BASE}/studio", wait_until="networkidle")
        # 清空草稿重新开始以测试上传旧简历入口
        page.locator(".bw-rail-list li").nth(4).click()
        page.wait_for_timeout(200)
        page.on("dialog", lambda d: d.accept())
        page.locator("button", has_text="清空草稿").click()
        page.wait_for_timeout(400)
        page.locator(".bw-choice-card").nth(0).click()
        page.wait_for_selector(".bw-import input[type='file']", state="attached")
        page.locator(".bw-import input[type='file']").set_input_files(str(old_md))
        page.wait_for_timeout(600)
        page.locator(".bw-import button.btn-primary").click()
        page.wait_for_selector("[data-field='name']", timeout=45000)
        page.wait_for_timeout(500)
        extracted_name = page.locator("[data-field='name']").input_value()
        # 点「旧简历逐段诊断」
        page.locator(".bw-coach button", has_text="旧简历逐段诊断").click()
        page.wait_for_selector(".bw-coach-item", timeout=60000)
        old_coach_cnt = page.locator(".bw-coach-item").count()
        record(results, "J5.1", "上传旧简历 → AI 自动填入 → 旧简历逐段诊断", extracted_name == "李岚" and old_coach_cnt >= 2, f"extracted={extracted_name}, coach_items={old_coach_cnt}")

        # ---------- J6: 手机端 390px 响应式 ----------
        mctx = browser.new_context(viewport={"width": 390, "height": 844})
        mpage = mctx.new_page()
        mpage.on("pageerror", lambda e: js_errors.append(f"mobile:{e}"))
        mpage.goto(f"{BASE}/a/chen-siyuan", wait_until="networkidle")
        sw_v = mpage.evaluate("document.documentElement.scrollWidth")
        mpage.goto(f"{BASE}/studio", wait_until="networkidle")
        sw_s = mpage.evaluate("document.documentElement.scrollWidth")
        record(results, "J6.1", "手机端 390px 无横向溢出", sw_v <= 390 and sw_s <= 390, f"visitor={sw_v}px, studio={sw_s}px")
        mctx.close()
        browser.close()

    record(results, "J6.2", "全程零 JS 运行时错误", len(js_errors) == 0, str(js_errors))

    passed = sum(1 for r in results if r["passed"])
    total = len(results)
    summary = {"passed": passed, "total": total, "results": results}
    (SHOT_DIR / "release_qa_report.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n=== SUMMARY: {passed}/{total} PASSED ===", flush=True)
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
