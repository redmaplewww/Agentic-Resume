"""真实 API 验证：上传 DOCX → 结构化识别 → 存草稿。只跑后端，不碰浏览器。"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import httpx
from docx import Document

BASE = "http://127.0.0.1:8790"

RAW = [
    ("个人信息", "heading"),
    ("周明，男，1995 年生，现居杭州，手机 139 0000 1234，邮箱 zhouming.dev@example.com，GitHub github.com/zhouming-dev", "normal"),
    ("求职方向", "heading"),
    ("想找高级后端 / 基础架构方向，杭州或上海都可以，期望年薪 45-55 万，一个月内到岗。", "normal"),
    ("个人简介", "heading"),
    ("6 年后端开发经验，做过电商交易、支付和 SaaS 多租户。最近两年在带 5 人小组做订单中台。平时喜欢把系统做简单，能不上中间件就不上。", "normal"),
    ("工作经历", "heading"),
    ("2022 年 3 月 - 至今  杭州云帆科技  后端技术负责人", "normal"),
    ("带 5 人小组从零做订单中台，支撑公司 3 条业务线，大促峰值每秒 1.2 万单。", "normal"),
    ("把订单状态机从 12 个状态收敛到 7 个，线上问题下降约 60%。", "normal"),
    ("推动支付回调幂等改造，重复入账投诉从每月 8 起降到 0。", "normal"),
    ("2019.07-2022.02 上海拾光网络  高级后端工程师", "normal"),
    ("负责 SaaS 多租户权限和计费，服务 2000+ 企业客户。", "normal"),
    ("把单体拆成 4 个服务，发布耗时从 40 分钟降到 8 分钟。", "normal"),
    ("2017.07-2019.06 南京极星信息  后端工程师", "normal"),
    ("做电商后台的订单、库存模块，QPS 从 800 优化到 3000。", "normal"),
    ("项目", "heading"),
    ("订单中台（2022.06-2024.12，负责人）", "normal"),
    ("背景：三条业务线各自维护订单表，口径不一致，财务对账要两天。", "normal"),
    ("方案：统一订单模型 + 状态机 + 事件总线，提供下单、履约、售后三类 API。", "normal"),
    ("结果：接入 3 条业务线，对账时间从 2 天缩到 2 小时，大促零故障。", "normal"),
    ("技能", "heading"),
    ("Java（主力，6 年）、Go（2 年）、Spring Boot、MySQL、Redis、Kafka、Kubernetes、DDD", "normal"),
    ("教育", "heading"),
    ("2013.09-2017.06 南京理工大学 计算机科学与技术 本科", "normal"),
    ("其他", "heading"),
    ("2025 年公司内部技术分享《订单状态机的收敛》获最佳分享；英语 CET-6，可读写技术文档。", "normal"),
]


def make_docx() -> bytes:
    doc = Document()
    for text, style in RAW:
        p = doc.add_paragraph(text)
        if style == "heading":
            p.style = doc.styles["Heading 2"]
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def main() -> int:
    docx = make_docx()
    out = Path("shots")
    out.mkdir(exist_ok=True)
    (out / "build-test-resume.docx").write_bytes(docx)

    with httpx.Client(base_url=BASE, timeout=180) as c:
        up = c.post("/api/build/upload", files={"file": ("周明-旧简历.docx", docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")})
        up.raise_for_status()
        material = up.json()
        print(f"[1/3] 上传解析：{material['name']} · {material['chars']} 字")

        r = c.post("/api/build/extract", json={"materials": [{"name": material["name"], "text": material["text"]}]})
        if r.status_code != 200:
            print("识别失败：", r.status_code, r.text[:500])
            return 1
        data = r.json()["resume"]
        print("[2/3] 识别完成")
        print(json.dumps(data, ensure_ascii=False, indent=1)[:2600])

        draft = {**data, "materials": [{"name": material["name"], "text": material["text"]}]}
        s = c.put("/api/build/draft", json={"draft": draft})
        s.raise_for_status()
        print("[3/3] 草稿已保存：", s.json()["saved_at"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
