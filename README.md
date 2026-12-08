# antigravity-agents

把 Google Antigravity CLI（`agy`）封装为受控的“外部承包方” Agent Skill：让你留在自己顺手的主力 Agent Harness 中，通过清晰的权限边界、隔离工作区和程序化验收脚本来调度 `agy` 完成交叉模型审查、大上下文分析或隔离 `git worktree` 编码。

## 核心特性

- **零配额预检 → 单任务小 Canary → 可选并发 Fan-out**：先用 `agy models` / `agy usage`（兼顾 5 小时与周双窗口）和 `git status` 做零配额预检，再跑小切片 Canary 一次验证登录、权限与目标模型链路。
- **显式权限与工作区隔离**：不依赖随版本漂移的默认权限，只读审查用 `read_file(*)` + 事后比对 `git status --porcelain`，写任务严格隔离在独立 `git worktree` 中。
- **程序化验收与分类恢复**：配套 `scripts/validate_result.py`，把 `agy` 的退出码、JSON 信封与 stderr 统一归类为 7 种退出码（`0/10/11/12/13/14/20`），避免 `exit 0` + `status: "SUCCESS"` + `denied_actions` 假成功。

## 目录结构

```text
.
├── SKILL.md                        # 主技能说明与调度契约
├── references/
│   └── agy-cli.md                  # agy CLI 参数、权限规则与恢复速查（校准至 agy 1.5.22）
└── scripts/
    ├── validate_result.py          # JSON 信封统一验收脚本
    └── test_validate_result.py     # 边界行为单元测试（无需 agy 凭据与网络）
```

## 安装使用

直接通过 Skills CLI 安装到你的 Agent Harness：

```bash
npx skills add huangyangke/antigravity-agents
```

或手动克隆到你的 skills 目录（如 `~/.agents/skills/antigravity-agents`）：

```bash
git clone https://github.com/huangyangke/antigravity-agents.git ~/.agents/skills/antigravity-agents
```

运行内置单元测试：

```bash
python3 -m unittest discover -s scripts -p "test_*.py" -v
```

## 适用边界

- 面向 **host agent**（外部主力 Harness）。如果你已经运行在 `agy` 内部，直接使用原生 `invoke_subagent` 即可。
- 首次使用需先在终端手动运行一次 `agy` 完成 Google 登录，headless 模式仅复用缓存凭据。

## License

MIT
