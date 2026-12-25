# AGENT_INSTALL.md — AI Agent 自动安装与自检手册

> 本文档专门写给 **Antigravity / T3 Code / Claude Code / Codex / Cursor** 等具备文件与终端能力的 AI Agent 阅读执行。
> **交互风格要求**：用户很可能是完全不懂代码的小白，请全程用简短大白话汇报每一步进度，不要抛一堆专业术语；若电脑未装 `git`，自动切换下载 ZIP 方式完成安装，并在装完后清理临时文件。
> 当用户把本仓库交给你安装「总管技能（`chief-of-staff`）」时，请严格按以下步骤操作，不猜测路径、不静默覆盖用户已有规则。

---

## 1. 安装目标与产物

本仓库包含两个组件：

1. **核心技能（必装）**：`skills/chief-of-staff/`
   - 必需文件清单：
     - `SKILL.md`
     - `references/execution-engines.md`
     - `references/role-blueprints.md`
     - `references/review-rubric.md`
     - `scripts/deliver_with_review.py`
2. **自动路由规则（强烈推荐，实现“装好即可自动按任务分量调用，且禁止子 Agent 递归套娃”）**：`rules/chief-of-staff-router.md`

---

## 2. 确定目标安装目录

先判断用户的操作系统与安装范围（默认**全局安装**，除非用户明确指定“仅装到当前项目”）：

### A. Antigravity / T3 Code 全局目录（推荐默认）
- **Windows**：
  - 技能目录：`%USERPROFILE%\.gemini\config\skills\chief-of-staff\`
  - 规则目录：`%USERPROFILE%\.gemini\config\rules\chief-of-staff-router.md`
- **macOS / Linux**：
  - 技能目录：`~/.gemini/config/skills/chief-of-staff/`
  - 规则目录：`~/.gemini/config/rules/chief-of-staff-router.md`

### B. 项目级目录（仅在当前仓库生效，当用户要求时使用）
- 技能目录：`<项目根目录>/.agents/skills/chief-of-staff/`
- 规则目录：`<项目根目录>/.agents/rules/chief-of-staff-router.md`

---

## 3. 执行前检查（冲突与安全保护）

安装前必须先检查目标位置：
1. 检查目标目录是否已存在 `chief-of-staff` 技能或 `chief-of-staff-router.md` 规则；
2. 顺手检查是否存在旧版命名（如 `skills/aaa/` 或 `rules/aaa-router.md`）；
3. **规则冲突处理**：
   - 若目标位置已有同名文件，或同时存在旧版 `aaa` 技能/路由规则，**先询问用户**是要覆盖/停用旧版还是保留并行，再动手；
   - **严禁**修改或删除用户的其他已有规则或技能文件。

---

## 4. 获取并复制文件

### 方式 1：使用 `git clone`（推荐，完整可靠）

**Windows（PowerShell）：**
```powershell
$tmp = Join-Path $env:TEMP "chief-of-staff-skill-install"
if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
git clone --depth 1 https://github.com/xuy031045-maker/chief-of-staff-skill.git $tmp

$cfgRoot = Join-Path $env:USERPROFILE ".gemini\config"
$skillDst = Join-Path $cfgRoot "skills\chief-of-staff"
$ruleDir = Join-Path $cfgRoot "rules"

New-Item -ItemType Directory -Force -Path $skillDst, $ruleDir | Out-Null
Copy-Item -Recurse -Force (Join-Path $tmp "skills\chief-of-staff\*") $skillDst
Copy-Item -Force (Join-Path $tmp "rules\chief-of-staff-router.md") (Join-Path $ruleDir "chief-of-staff-router.md")
Remove-Item -Recurse -Force $tmp
```

**macOS / Linux（bash / zsh）：**
```bash
TMP_DIR="$(mktemp -d)"
git clone --depth 1 https://github.com/xuy031045-maker/chief-of-staff-skill.git "$TMP_DIR"

CFG_ROOT="$HOME/.gemini/config"
mkdir -p "$CFG_ROOT/skills/chief-of-staff" "$CFG_ROOT/rules"
cp -R "$TMP_DIR/skills/chief-of-staff/." "$CFG_ROOT/skills/chief-of-staff/"
cp "$TMP_DIR/rules/chief-of-staff-router.md" "$CFG_ROOT/rules/chief-of-staff-router.md"
rm -rf "$TMP_DIR"
```

### 方式 2：若环境无 `git`，直接通过 HTTPS 下载（如 `curl` / `Invoke-WebRequest`）
下载 ZIP：`https://github.com/xuy031045-maker/chief-of-staff-skill/archive/refs/heads/main.zip`，解压后按第 2 节路径复制 `skills/chief-of-staff/` 与 `rules/chief-of-staff-router.md`。

---

## 5. 安装后强制自检（必须实际执行）

复制完成后，运行核查确认全部 6 个文件真实存在且非空：

- `<技能目录>/SKILL.md`（且顶部包含 `name: chief-of-staff` YAML frontmatter）
- `<技能目录>/references/execution-engines.md`
- `<技能目录>/references/role-blueprints.md`
- `<技能目录>/references/review-rubric.md`
- `<技能目录>/scripts/deliver_with_review.py`
- `<规则目录>/chief-of-staff-router.md`（若用户选择安装了自动路由规则）

---

## 6. 给用户的完工汇报格式

全部核查通过后，向用户简明汇报：
1. 已安装的确切路径（技能路径 + 路由规则路径）；
2. **重要提醒**：请用户**新建一个对话（或重启客户端）**，让新技能和自动路由规则重新加载生效；
3. 附上一句即刻可用的验证口令：
   > `用总管技能帮我规划一个本地待办清单网页，先亮任务书，先别写代码。`
   告知用户：只要新对话里回复了带 S/M/L 分级与 T1–T5 模型配档的任务书，即代表安装成功。
