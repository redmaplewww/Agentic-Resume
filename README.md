# Agentic Resume · 履问

把一位求职者的简历和项目经历放进知识库，发布成一个**会回答问题的对话页**。HR 打开链接，直接向「这位候选人」提问；回答只来自求职者本人提供的资料，每条都标出依据，资料里没有的会明确说没有。

这是最初那版 Agentic Resume 的完整实现；后来做的简历工作台也已经并入同一套主人端，不再是独立工具。

## 三个入口

| 地址 | 谁用 | 是什么 |
| --- | --- | --- |
| `/a/<slug>` | HR | 公开对话页，纯对话 |
| `/studio` | 求职者 | 简历工作台：第一屏先看填满的模板，再 5 步逐段填写或导入旧简历 |
| `/studio/<id>` | 求职者 | 对话页 + 右侧主人抽屉（资料、回答与分享、动态） |

## 快速开始

```bash
cd app
py -3.12 -m pip install -r requirements.txt
py -3.12 -m playwright install chromium

# Windows
set LLM_API_KEY=你的-key
# macOS / Linux
export LLM_API_KEY=你的-key

py -3.12 -m uvicorn server.main:app --host 127.0.0.1 --port 8790
```

打开 <http://127.0.0.1:8790/a/lin-yizhou>（示例候选人「林亦舟」是虚构人物）。

模型走任何 OpenAI 兼容端点，可选环境变量：`LLM_BASE_URL`、`LLM_MODEL`。不配 key 也能启动，资料编辑、知识库、PDF 导出可用，只有对话和 AI 识别不可用。

Windows 下也可以双击 `app/run_server.cmd`（先设置 `LLM_API_KEY`）。

## 结构

```
app/
  server/                 FastAPI 服务端
    kb/                   知识库：分块、分词、BM25
    runtime/              对话编排、提示词、护栏
    resume.py             简历结构：Markdown、名片、发布
    resume_extract.py     分段格式识别 + 容错解析
    pdf.py                Playwright 渲染 A4 PDF
  web/                    零构建原生 ES 模块前端
    js/chat.js            对话页
    js/studio.js          主人抽屉
    js/build.js           简历工作台（欢迎页 + 5 步）
    js/template.js        A4 单栏模板（预览与 PDF 共用）
  scripts/                真实 API E2E、单测、视觉验收
  data/agents/<id>/       每位候选人：agent.yaml + sources/*.md
docs/功能设计.md          功能设计
```

## 验证

全部走真实 API（`deepseek-v4.1-flash` 兼容端点），没有假模型桩：

| 脚本 | 结果 |
| --- | --- |
| `scripts/e2e_build.py` | 24/24：欢迎页模板 → 逐段填写 7/7 → DOCX 真实识别 → PDF 单页 → 发布 → 分享深链 → 逐段材料 → 390px |
| `scripts/test_build_units.py` | 解析器容错、项目名日期去重、Markdown、发布、PDF 渲染 |
| `scripts/build_visual_fixture.py` | 固定版面 PDF；visual-judge 两页 pass |
| `scripts/e2e_chat.py` / `e2e_studio.py` / `e2e_page.py` | 对话 8 类问题、主人模式 12 项、页面交互 8 项 |

截图与验收 PDF 在 `app/shots/`。

## 说明

- 对话页默认隐藏电话和邮箱；薪资问题按「不正面回答」处理，可在主人抽屉里逐项调整。
- 简历工作台的草稿只存本机 `app/data/build-draft.json`；生成的对话页默认是草稿，要在「回答与分享」里发布，链接才对 HR 可见。
- 详细使用说明见 [app/README.md](app/README.md)，设计说明见 [docs/功能设计.md](docs/功能设计.md)。
