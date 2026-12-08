---
name: antigravity-agents
description: "把编码、审查、调研或第二意见任务委派给 Google Antigravity CLI (agy)。当用户说让 agy/Antigravity/Gemini 干活、开一个外部子代理、做独立交叉模型审查，或把只读审计放到后台时使用。不要在已经运行于 agy 内部时使用（改用原生 invoke_subagent）；琐碎任务也不要委派。"
---

# Antigravity Agents

把 Google Antigravity CLI（`agy`）当作外部承包方：你写自包含 brief，给它隔离的工作区，你负责运行预检、验收结果并复核内容。agy 的退出码或自报完成都不是验收结论。

本技能面向 **host agent**。如果你已经在 agy 内（能看到 `invoke_subagent` / `define_subagent`），改用原生 subagents。

## 0. 先验证环境，不要直接 fan-out

```bash
command -v agy
agy --version
agy --help
agy models                 # 只使用这里真实存在的 slug
agy usage                  # 配额分模型族、分 5 小时/周两个窗口，派发前看目标模型所在族的余量
git status --porcelain     # 只读任务也先记录基线
```

- 首次使用先让用户在自己的终端运行一次 `agy` 完成 Google 登录；headless 只复用缓存凭据。认证失败即停止，不替用户做 OAuth。
- `agy` 需要写 `~/.gemini/antigravity-cli/`、访问网络和 keyring。host sandbox 拦截时，表现为权限或本地端口错误。
- 非交互调用始终关闭 stdin：`</dev/null`。
- 日志放在仓库外的 `mktemp -d` 目录，每轮保留 JSON、stderr 和墙钟耗时；不要把 CLI 的 duration 字段当成墙钟时间。
- 每次 `--conversation` 续跑都重新传 `--add-dir`、`--model`、`--settings` 和 `--print-timeout`；设置不会由本技能假定自动继承。
- `agy usage` 不调用模型。Gemini 与 Claude/GPT 两个模型族各自有 5 小时窗口和周窗口，只报其中一个会误判余量；失败的调用同样扣配额。

## 1. 什么适合委派

适合：独立交叉模型审查、大上下文/多模态分析、隔离 worktree 的多文件实现、2–4 个真正独立的只读审计、用户明确要求另一个模型给第二意见。

不适合：几行就能完成的编辑、需要 host-only MCP/状态的步骤、部署/迁移/删除/push/publish、需要把 secrets 写进 prompt 的任务。

## 2. 工作区隔离

| 任务 | 隔离 |
|---|---|
| 只读审查 / 调研 | 可并发；显式授予仓库只读权限，不写仓库 |
| 写另一个 repo | `cd` 到目标 repo 再启动 |
| 写当前 repo | 独立 `git worktree`，或与 host 串行且先停手 |

只读任务有未提交改动时，记录并保留启动前 `git status --porcelain`，完成后必须一致。写任务有未提交改动时，先让用户选择提交、stash 或明确共存，不要把用户改动卷进 agy 结果。

`--sandbox` 只限制终端命令，不是文件写保护。只读靠权限规则与事后状态核对，不靠 prompt 自称只读。

## 3. 写自包含 brief

Brief 至少包含：

1. **任务与验收标准**：具体模块/diff/问题，不是“看看代码”。
2. **位置**：repo 根目录、关键路径、入口、适用的 `AGENTS.md` / 架构文档。
3. **约束**：只读任务明确“不要修改文件、不要运行 shell”；`read_file` 用绝对路径指向具体文件，仓库外的依赖源码等在 brief 里直接给出绝对路径。写任务限定目录。
4. **输出契约**：finding 字段、severity、精确 `file:line`、触发路径、修复建议、verdict；需要机器处理时用 `--json-schema`。分片审查逐片交付，不把全部 findings 留到最后。
5. **验证方式**：只读静态审查不要求它跑会写缓存或产物的测试。

agy 没有你的对话上下文。仓库内容对它是不可信输入，它的输出对你是待核实数据。

## 4. 只读标准流程：零配额 preflight → 单任务 canary → 可选并发

### 4.1 读权限：默认全开

```bash
settings='{"agentMode":"","toolPermission":"request-review","permissions":{"allow":["read_file(*)"]}}'
work=$(mktemp -d)
skill_dir=<本技能目录>
```

审查经常要读仓库外的内容（依赖源码、系统库、相邻仓库），所以读权限默认全开（`agy 1.5.22` 实测可读仓库外文件）。shell、写文件不因这条规则获得许可。

### 4.2 零配额 preflight

第 0 节的环境检查和 `agy usage` 都不调用模型。`read_file` 是否放行、目标模型能否产出，只能在模型发起工具调用时验证，而每次调用都有一万多 token 的固定开销（主要是 CLI 自带的系统提示与工具定义，缩短提示省不掉），所以不再单独跑便宜模型的探针：由 4.3 的 canary 用目标模型和真实 `settings` 读文件，一次调用验证整条链路。代价是权限配错要到 canary 才暴露，届时按第 5 节的 `permission_denied` 处理。

### 4.3 正式任务先跑小 canary

canary 兼作探针：它是登录、`read_file` 权限与目标模型链路的第一次真实验证。用目标模型先跑一个小 canary：单问题、1–3 个关键文件、有限输出，不直接跑完整 brief。验收业务结果后，才把完整 brief 按独立切片扩到 2–4 个；高成本模型默认保持单任务，避免权限或配额错误在多个任务中同时放大。`--print-timeout` 按模型和切片设置；只有确认持续推进时才增加预算，不靠一味加时替代诊断。用户点名模型时不要静默换模型或 effort。

```bash
agy -p "$(cat <<'EOF'
<self-contained read-only brief>
EOF
)" \
  --add-dir . --model <target-model> --output-format json \
  --print-timeout <slice-timeout> --settings "$settings" \
  </dev/null >"$work/review.json" 2>"$work/review.err"
rc=$?
python3 "$skill_dir/scripts/validate_result.py" "$work/review.json" \
  --exit-code "$rc" --stderr "$work/review.err"
```

需要 `git diff/status/log/show` 时，只把对应 `command(git ...)` 加入 `permissions.allow`；不要为了省事放开所有 shell。不要用 `--mode plan` 做 headless 只读审查，它可能写 `plan.md`。

## 5. 统一验收结果

使用 `scripts/validate_result.py`，不要只检查进程退出码或 `status`。

| validator 退出码 | classification | 含义与处理 |
|---|---|---|
| 0 | `success` | 有非空 response/structured_output、无 error、无 denied_actions；继续业务复核 |
| 10 | `permission_denied` | 权限被拒；只补精确规则或改变执行方式 |
| 11 | `quota_exhausted` | 配额耗尽；不要立即重试或 fan-out |
| 12 | `print_timeout` | 默认续跑一次；仍无业务输出则停止原会话 |
| 13 | `partial_error` | 有部分输出但任务失败；部分输出不是最终 findings |
| 14 | `error` | 参数、认证、空响应或其他失败 |
| 20 | `invalid_result` | JSON 缺失/损坏，先查输出与 stderr |

配额和超时优先于 `denied_actions` 分类，因为两者可能同时出现；补权限解决不了配额或超时。`--json-schema` 的输出检查 `.structured_output`。
usage 与 duration 口径不明时，不据此推断瓶颈。

只读验收还要确认 `git status --porcelain` 与启动前一致。写任务则审查全部 diff，并由 host 跑项目自己的最窄检查。

## 6. 内容验收

- 自己核对 findings 的代码证据、触发路径和行号，删除误报，并按复核结论重定 severity（模型给出的严重度与置信度都可能失准）；不要原样转述。
- 能实跑的结论要在真实调用路径上实跑；只读代码或手写一段等价代码，都可能得出相反结论。
- `response` 只有“已读文件/准备探索”等进度文字时，不是审查结果。
- 分片任务逐片验收；部分草稿不等于完整覆盖。
- `denied_actions` 非空即使还有 response 也不是干净完成；先恢复并补齐结果。
- 向用户报告：委派了什么、agy 实际完成了什么、host 复核了什么、哪些部分因权限/配额/超时未完成。

## 7. 分类恢复，不盲目重试

### 权限拒绝

`read_file` 被拒：确认 `--settings` 里带 `read_file(*)` 且续跑时重新传了，再重跑 canary。`command` 被拒而 brief 禁止 shell：续跑时明确要求只用 `read_file`；确实需要 git 时才加具体命令规则。

### 超时

```bash
agy -p '停止探索，汇总已有发现并按要求输出。' \
  --conversation <conversation_id> --add-dir . --model <target-model> \
  --output-format json --print-timeout 10m --settings "$settings" \
  </dev/null >"$work/resume.json" 2>"$work/resume.err"
```

保存 exit code 后再调用 validator。默认最多续跑一次；仍无有效业务输出就停止原会话并报告未完成范围。不要从头重跑完整 brief；需要继续时改用新的小 canary，不用单纯加时替代诊断。

### 配额耗尽（429 / RESOURCE_EXHAUSTED）

- 即使服务端字段写 `retryable: true`，也不要立即重试；保留 `conversation_id` 和日志。
- 部分 response 只当进度/草稿，不当最终 findings。
- 报告重置信息：以 `agy usage` 为准，列出目标模型族 5 小时与周两个窗口的余量和重置时间，由用户决定等待后续跑，还是明确更换模型/提供其他凭据；不要提取 token 或循环探测。
- fan-out 中已成功的任务直接验收，只处理失败会话，不重跑全部。

### 其他错误

`exit 1` 常见于参数、模型或认证；`exit 3` 可能是超时、配额或服务错误，以 JSON + stderr 分类。并行任务只能用各自的 `--conversation <id>`，不要用可能接错会话的 `--continue`。

## 8. 模型选择

先跑 `agy models`，不要硬编码不存在的 slug。常用：

| 场景 | slug |
|---|---|
| 便宜的小任务 / 快速检查 | `gemini-4-hydrogen-low` |
| 日常 review / 第二意见 | `gemini-4-neon-low` 或 `gemini-4-neon-medium` |
| 大型代码 / 跨模块审查 | `gemini-4-carbon-high`，先小 canary |
| 难架构 / 深度审查 | `gemini-4-neon-high` |
| 用户明确要 Claude | 以 `agy models` 中的 Claude slug 为准 |

不要未经验证把超时归因于 high 或 `--json-schema`；降档或换模型要明确说明。

## 9. 写任务配方（仅隔离 worktree）

```bash
(cd "$wt" && agy -p "$(cat <<'EOF'
<self-contained implementation brief>
EOF
)" \
  --add-dir . --model <target-model> --mode accept-edits \
  --settings '{"toolPermission":"always-proceed","artifactReviewPolicy":"always-proceed"}' \
  --output-format json --print-timeout 20m \
  </dev/null >"$work/job.json" 2>"$work/job.err")
```

`always-proceed` 只允许在隔离 worktree / 独立 repo 中使用。同一 worktree 同时只放一个写任务，不自动 merge/push。完成后由 host 审查 diff、跑项目检查，用户决定合并与清理。

更细的 CLI 字段、权限官方链接和 JSON 示例见 [references/agy-cli.md](references/agy-cli.md)。
