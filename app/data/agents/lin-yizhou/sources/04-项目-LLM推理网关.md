# 项目：LLM 推理网关

## 一句话介绍

给全公司的模型调用加一个统一入口：多供应商路由、按团队配额、Token 计量、缓存和降级。

## 背景与问题

2025 年底梳理时发现，各团队直接调用模型 API：密钥分散在十几处，成本按团队看不清，也没有统一限流。有一次一个业务的提示词写法有问题，一晚上烧掉了两万多的额度。

## 我的角色

发起人兼技术负责人，带 3 人小组（2 名后端、1 名 SRE）。我负责网关架构、路由与计量模块的核心代码，以及推动 11 个业务接入。

## 技术方案

- Go 实现的高性能网关，对外兼容 OpenAI 接口，业务方改一个 base URL 就能迁移。
- 多供应商路由：按模型、按团队配置路由规则，主供应商故障时自动切备用。
- 配额与计量：按团队、按业务设置每日 Token 配额，实时计量并输出到 Prometheus。
- 缓存与降级：相同请求的语义缓存；超过配额时降级到更小的模型而不是直接报错。

## 难点与解决

1. 流式响应下的 Token 计量：改成按 chunk 累加并在结束时统一上报，误差控制在 2% 以内。
2. 业务方担心接入后延迟变高：网关自身增加的延迟控制在 20ms 以内，用压测报告说服了业务方。

## 结果

- 接入 11 个业务，日均调用 200 万次。
- 推理成本降低 35%，主要是缓存和降级带来的。
- P95 首字延迟 1.2 秒，比业务方直连没有明显增加。

## 佐证材料（源码与在线实例）

- [GitHub 源码：llm-gateway-lite](https://github.com/linyizhou-demo/llm-gateway-lite) — Go 实现的 OpenAI 兼容多供应商路由、配额与降级网关（脱敏开源版）。
- [GitHub PR #42：流式 Token 计量与语义缓存](https://github.com/linyizhou-demo/llm-gateway-lite/pull/42) — 按 SSE chunk 累加计量、误差控制在 2% 以内的核心提交。
- [在线实例：LLM 网关沙盒与监控面板](https://demo.linyizhou.dev/llm-gateway) — 可直接测试多模型路由、配额降级与 Prometheus 指标面板。
- [压测报告：网关附加延迟 <20ms 基准测试](https://github.com/linyizhou-demo/llm-gateway-lite/blob/main/bench/latency-report.md) — k6 并发压测脚本与延迟分布报告。
