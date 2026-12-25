# 执行引擎落地细则与阶段交接模板（按需读取）

> 仅在准备派发子 Agent、开启 Swarm、调用工作流脚本或做跨阶段会话交接时读取对应小节。

---

## 1. 子 Agent 精确配档（同时兼容 Antigravity 原生与 T3 Code）

### 通道 A：Antigravity 原生端（`define_subagent` + `invoke_subagent`）
- **显式传 `Model` 分档**：调用 `invoke_subagent` 时，**按 `SKILL.md` §1.5 显式指定 `Model`**（例如 `Gemini Helium (High)`、`Gemini Neon (Medium)`、`Gemini Neon (High)`、`flash` 等，以当前工具枚举实际可用项为准），严禁偷懒全传 `inherit` 让轻量任务吃满旗舰额度。
- **角色封装**：需要自定义写权限或专用 SystemPrompt 时，用 `define_subagent` 创建角色并强制设 `EnableSubagentTools: false`（防套娃派生）；不需要 MCP 时设 `EnableMCPTools: false`（减少每轮系统提示词消耗）。
- **原生内置类型**：调用 `research`、`browser`、`image-generator` 等内置类型时，按需显式传 `Model: "flash"`（除非用户点名更高模型）。
- **复验复用**：同一轮的原生质检子 Agent 可通过 `send_message` 复用上下文，只核对上一轮 P0/P1 修复与回归。

### 通道 B：T3 Code / 外部编排端（`delegate_task`）
- 若当前环境提供 `delegate_task` 与 `orchestrator_capabilities`，跨档派发优先走 `delegate_task`：每线程先调一次 `orchestrator_capabilities` 确认可用 ID，传入：
  `target: {providerInstanceId: "antigravity", model: "gemini-4-neon" | "gemini-helium", options: {thought_level: "low" | "medium" | "high" | "xhigh"}}`（以 capabilities 实际返回为准）。
- `Orchestrator (Neon)` 等组合路由模型**没有** `thought_level` 选项，不要传 `options`；且多 Agent 场景本就禁用 Orchestrator。
- 角色 SystemPrompt 直接贴在 `task` 正文顶部（见 `role-blueprints.md` 通道分流表）；该通道不接收 `EnableWriteTools` 等参数，读写权限靠提示词约束。
- 复验时新开一个**降一档的轻量 `delegate_task`**（传入上一轮缺陷清单与改动摘要）。

### 长任务哨兵
- 仅对预计 >10 分钟的重任务与派发同回合设 `schedule` 提醒；交付前务必 `manage_task(kill)` 清理未触发的定时器。

---

## 2. Swarm 方式（最后手段：仅在 ≥3 轨须现场商量接口或用户点名时启用）

1. 任务书须已获用户确认，且协调者**严禁处于 `Orchestrator` 模式**（切换底层模型会清空 Prompt Cache）。
2. 先读取客户端内置的 Swarm 技能说明（如 `native_swarm/SKILL.md`）；若技能列表有 `swarm_pane`，同步加载。
   - **模型冲突说明**：原生 Swarm 默认让成员继承协调者模型，本技能的第 5 步分档**代表用户的明确指定**；`add` 成员时显式传 `model`，并在首帖说明“按用户总管技能分档”。
3. 成员简报用 [role-blueprints.md](./role-blueprints.md) 七段模板（简报公开，绝不写密钥）；并行改代码/构建的成员用 `workspace: "share"`，合并后移除。
4. 每 2~4 名执行者配 1 名质检员，简报内写展开后的 `review-rubric.md` 真实绝对路径、用户原话与任务书。
5. **选档**：先 `swarm{action:"models"}` 查实时 ID，核心执行与终审质检用 `Gemini Neon (High)`，常规/中间质检用 `Gemini Neon (Medium)`，边界清晰并行执行用 `Gemini Helium (High)`，纯工具采集用 `Gemini Helium (Medium)`，仅单点攻坚用 `Gemini Neon (XHigh)`。
6. 总管不亲自改代码，小瑕疵交原作者修；**单成员完成合并后立即 `kill`**，绝不让已完成成员挂机等待触发冷缓存重算。

---

## 3. 工作流脚本（批量同类确定性任务）

- 脚本：[deliver_with_review.py](../scripts/deliver_with_review.py)，用 `run_workflow(ScriptPath=..., Args=..., Description=...)` 调用。
- `Args`：`user_request`（用户原话）、`goal`（任务书）、`context`（可选）、`max_review_rounds`（默认 2）、`enable_plan_audit`（默认自动：≥3 轨启用）、`light_worker_model`（默认 `"flash"`）、`medium_worker_model`（默认 `"flash"`）。
  另有 `planner_model` / `worker_model` / `critic_model`（默认 `"inherit"`，即总管当前模型）与对应 `*_type`。
- `final_verdict != "PASS"` 不得宣称完成；报告里 `unassigned_findings` 非空时，由总管亲自处理这些找不到归属轨道的缺陷后再复验。
- **档位局限**：原生 `run_workflow` 仅支持 `inherit/pro/flash/flash_lite` 粗档位，无法做到 §1.5 的 T1–T5 精确分档。只在“粗档位够用”的批量同类任务里用它；需要精确分档时用 §1 的子 Agent 通道。
- **路径约定**：planner 产出的 `owned_paths` 须为相对工作区的精确文件/目录路径，不用通配符；脚本会把工作区内绝对路径折算成相对路径再做重叠检测，含通配符的轨道一律按冲突处理（改串行）。
- 计划审计与验收质检是两个独立 agent：计划审计员不参与后续验收；验收质检在多轮复验中保留自己的上下文（便于核对上一轮缺陷是否修好）。

---

## 4. 阶段交接文件模板（`.agent/handoff.md`）

跨大阶段迭代（如调研 → 编码、Phase 1 → Phase 2）时，写一份 ≤25 行的交接文件并建议用户**开新会话接着干**（并行支线用 **Fork**），不要在超长会话中途强行 `/compact`：

```markdown
# Handoff: <阶段名> -> <下一阶段名>
- **当前总目标**：<一句话>
- **已拍板决定**：<关键架构/风格/范围决定，3~5 条>
- **已完成产物（绝对路径）**：<路径 + 简要状态>
- **未解决缺口 / 下一步起点**：<下一会话第一件事>
- **关键约束**：<不可触碰的文件、测试命令、特殊环境约定>
```
