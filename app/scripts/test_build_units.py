"""简历工坊的离线单测：解析器、Markdown、发布、PDF 渲染。不调用模型。"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from server import resume  # noqa: E402
from server.agents import Registry  # noqa: E402
from server.pdf import render_pdf  # noqa: E402
from server.resume_extract import parse_resume_output  # noqa: E402

SAMPLE = """<<<基本信息
姓名：林亦舟
职位：高级后端工程师
城市：上海
经验：5 年
电话：138 0000 0000
邮箱：lin.yizhou@example.com
链接：github.com/linyizhou-demo
<<<求职意向
岗位：高级后端工程师 / AI 应用基础设施
城市：上海
到岗：4 周内
薪资：55–65 万
<<<个人总结
5 年后端经验，近 3 年专注检索与推荐系统。主导多模态检索服务从 0 到 1，日请求 800 万。
<<<工作经历
### 2024.06 – 至今 | 云枢科技 | 高级后端工程师 · 检索平台组
- 负责多模态检索服务从 0 到 1 的架构与落地，服务 6 条业务线，日请求 800 万。
- 主导 LLM 推理网关建设，推理成本降低 35%。
### 2021.07 – 2023.02 | 擎数信息 | 后端工程师 · 交易系统组
- 重构订单导出链路，导出耗时从 40 分钟降到 3 分钟。
<<<项目经历
### 多模态检索服务 | 2024.09 – 2025.06 | 技术负责人
- 背景：6 条业务线各自维护图片搜索，重复建设严重。
- 方案：统一的文本 + 图片向量检索服务，支持增量索引与灰度。
- 结果：替代 4 套旧服务，召回率提升 18%，成本下降 40%。
<<<专业技能
- 编程语言：Go（主力，4 年）、Python（熟练，5 年）、Java（了解）
- 存储与中间件：PostgreSQL、Redis、Kafka、Elasticsearch、Milvus
<<<教育背景
### 2018.09 – 2021.06 | 同济大学 | 软件工程 | 硕士
### 2014.09 – 2018.06 | 浙江工业大学 | 计算机科学与技术 | 本科
<<<其他
- 2026 年在 QCon 上海分享《多模态检索服务从 0 到 1》
<<<建议问题
- 介绍一下你自己
- 最有代表性的项目是哪个？
- 为什么看新机会？
"""


def main() -> int:
    data = parse_resume_output(SAMPLE)
    b = data["basic"]
    assert b["name"] == "林亦舟", b
    assert b["phone"] == "138 0000 0000"
    assert len(data["experiences"]) == 2, data["experiences"]
    assert data["experiences"][0]["company"] == "云枢科技"
    assert len(data["experiences"][0]["bullets"]) == 2
    assert data["projects"][0]["role"] == "技术负责人"
    assert data["education"][0]["degree"] == "硕士"
    assert data["skills"][0]["label"] == "编程语言"
    assert data["suggested_questions"][0] == "介绍一下你自己"
    print("[1/4] 解析器 OK：", b["name"], len(data["experiences"]), "段经历", len(data["projects"]), "个项目")

    # 模型偶尔不写「-」项目符号、或者用编号/加粗标题，解析器都要能吃下
    plain = """<<<基本信息
姓名：周明
- 职位：**后端技术负责人**
<<<工作经历
**### 2022.03 - 至今 | 杭州云帆科技 | 后端技术负责人**
1. 带 5 人小组从零搭建订单中台，大促峰值每秒 1.2 万单。
– 把状态机从 12 个收敛到 7 个，线上问题下降 60%。
2022.06 - 2024.12 | 订单中台 | 负责人
背景：三条业务线各自维护订单表，财务对账要两天。
<<<专业技能
1）语言：Java、Go
2）存储：MySQL、Redis
"""
    p2 = parse_resume_output(plain)
    assert p2["basic"]["name"] == "周明"
    assert p2["basic"]["title"] == "后端技术负责人", p2["basic"]
    assert len(p2["experiences"]) == 2, p2["experiences"]
    assert len(p2["experiences"][0]["bullets"]) == 2, p2["experiences"][0]
    assert p2["experiences"][1]["company"] == "订单中台"
    assert p2["skills"][0]["label"] == "语言", p2["skills"]
    print("[1b/4] 解析器容错 OK：无符号要点 / 编号 / 加粗标题 / 竖线标题")

    # 模型有时把起止时间写进项目名括号，不能让它和日期列重复
    dated = """<<<项目经历
### 订单中台（2022.06-2024.12） | 2022.06-2024.12 | 负责人
- 结果：大促峰值每秒 1.2 万单。
### 数据归档平台（2021.03-2021.12） | 核心开发
- 结果：冷数据成本下降 50%。
"""
    p3 = parse_resume_output(dated)
    assert p3["projects"][0]["name"] == "订单中台", p3["projects"][0]
    assert p3["projects"][0]["period"] == "2022.06-2024.12", p3["projects"][0]
    assert p3["projects"][0]["role"] == "负责人", p3["projects"][0]
    assert p3["projects"][1]["name"] == "数据归档平台", p3["projects"][1]
    assert p3["projects"][1]["period"] == "2021.03-2021.12", p3["projects"][1]
    assert p3["projects"][1]["role"] == "核心开发", p3["projects"][1]
    print("[1c/4] 解析器去重 OK：项目名里的括号时间已拆到日期列")

    clean = resume.normalize({**data, "materials": [{"name": "旧简历", "text": "x" * 100}]})
    md = resume.to_markdown(clean)
    for section in ("## 基本信息", "## 工作经历", "## 项目经历", "## 专业技能", "## 教育背景"):
        assert section in md, section
    assert "（待补充）" not in md
    print("[2/4] Markdown OK：", len(md), "字符")

    with tempfile.TemporaryDirectory() as tmp:
        reg = Registry(Path(tmp))
        agent = resume.publish(reg, clean)
        sources = sorted(p.name for p in agent.sources_dir.iterdir())
        assert "01-简历.md" in sources, sources
        assert any(name.startswith("02-项目-") for name in sources), sources
        assert agent.card["name"] == "林亦舟"
        assert agent.card["highlights"], agent.card
        assert any("学历" == f["label"] for f in agent.card["facts"]), agent.card["facts"]
        assert agent.suggested_questions
        # 再次发布（更新已有 agent）不应留下旧项目文件
        clean2 = {**clean, "projects": clean["projects"][:1]}
        resume.publish(reg, clean2, agent.id)
        again = sorted(p.name for p in reg.get(agent.id).sources_dir.iterdir())
        assert len([n for n in again if n.startswith("02-项目-")]) == 1, again
    print("[3/4] 发布 OK：agent + 简历 + 项目文档 + 名片")

    html = """<!doctype html><meta charset="utf-8">
<style>@page{size:A4;margin:0}body{margin:0;font-family:"Noto Sans SC",sans-serif}
.resume{width:210mm;height:297mm;padding:16mm;box-sizing:border-box}</style>
<div class="resume"><h1>林亦舟</h1><p>高级后端工程师 · PDF 渲染测试</p></div>"""
    pdf = render_pdf(html)
    assert pdf[:4] == b"%PDF", pdf[:8]
    assert len(pdf) > 2000
    print("[4/4] PDF OK：", len(pdf), "字节")
    print("全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
