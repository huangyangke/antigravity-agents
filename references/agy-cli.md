# agy 委派契约（实测 + 官方权限规则）

校准日期：2026-12-03。验证环境：`agy 1.5.22`（权限规则、配额与启动顺序在 1.5.22 复核，其余沿用 1.5.21 的记录）。

权威规则以官方文档为准：

- [Agent permissions](https://antigravity.google/docs/permissions/)
- [CLI settings and tips](https://antigravity.google/docs/cli/using/)
- [/permissions command](https://antigravity.google/docs/cli/commands/permissions/)

版本迭代较快。升级后重跑 `agy --help`、`agy models`、`agy usage` 和一个最小 canary，再更新本文。

## 1. 二进制、认证与运行环境

```bash
command -v agy
agy --version
agy --help
agy models
agy usage
```

- 未认证的 headless 会报 `authentication required`；让用户在自己的终端运行一次 `agy` 登录，不替用户做 OAuth。
- `agy` 需要写 `~/.gemini/antigravity-cli/`、访问网络与 keyring，可能打开本地端口。
- 非交互调用始终 `</dev/null`。日志空白且进程空闲时先检查 stdin 和权限。
- 输出 JSON/stderr 放到仓库外的临时目录，避免只读任务自身改变 git 状态。
- `agy usage` 不调用模型，按「Gemini Models」与「Claude and GPT models」两个模型族分别显示 5 小时窗口与周窗口的剩余额和重置时间；失败的调用同样扣配额。

## 2. 参数速查

| 参数 | 含义 |
|---|---|
| `-p`, `--print`, `--prompt` | 单次 headless prompt |
| `--output-format text｜json｜stream-json` | 输出格式；自动化默认 json |
| `--input-format text｜stream-json` | stream-json 必须配 stream-json 输出 |
| `--json-schema <json｜path>` | 结构化结果写入 `.structured_output` |
| `--print-timeout <dur>` | 默认 `0s` 无限等；自动化显式设置 |
| `--settings <json｜path>` | 仅本次会话覆盖，不写回配置文件 |
| `--mode accept-edits｜auto｜plan` | 执行模式；只读 headless 不用 plan |
| `--model <slug>` | 从 `agy models` 选择 |
| `--effort low｜medium｜high｜xhigh｜max` | 仅在模型支持时使用 |
| `--add-dir <path>` | 加入工作区，可重复 |
| `-c`, `--continue` | 续最近会话；fan-out 后不要用 |
| `--conversation <id>` | 续指定会话 |
| `--sandbox` | 限制终端，不等于文件只读 |
| `--dangerously-skip-permissions` | 自动批准所有工具；只读任务禁用 |
| `--log-file <path>` | 覆盖 CLI 日志路径 |

## 3. 权限：显式、每次会话重传

### 3.1 官方匹配规则

权限资源格式为 `action(target)`，优先级是 **Deny > Ask > Allow**。`read_file(*)` 是整台机器的全局通配，`read_file(/absolute/repo)` 只授予该目录的递归读权限。

读权限默认全开：审查经常要读仓库外的依赖源码或系统文件，`agy 1.5.22` 实测 `read_file(*)` 可读仓库外文件：

```bash
settings='{"agentMode":"","toolPermission":"request-review","permissions":{"allow":["read_file(*)"]}}'
```

shell、写文件、web、MCP 不因这条规则获得许可。空 settings 的隐式许可随版本变化（`1.5.21` 拒绝、`1.5.22` 放行），不要依赖。

### 3.2 只读 + 精确 Git 命令

确有需要时增加：

```json
{
  "agentMode": "",
  "toolPermission": "request-review",
  "permissions": {
    "allow": [
      "read_file(*)",
      "command(git status)",
      "command(git diff)",
      "command(git log)",
      "command(git show)"
    ]
  }
}
```

`command(prefix)` 默认按 token 前缀匹配。命令替换、进程替换、某些重定向或开发者参数会触发精确匹配要求；不要因此改成 `command(*)`，应给完整安全命令或改用 `read_file`。

### 3.3 隔离 worktree 写任务

```bash
--mode accept-edits \
--settings '{"toolPermission":"always-proceed","artifactReviewPolicy":"always-proceed"}'
```

只用于隔离 worktree / 独立 repo。`always-proceed` 不能限制写路径，brief 仍需限定目录，完成后必须审查 diff。

### 3.4 每次续跑重新传设置

`--settings` 是每次 CLI 调用的覆盖。续跑时重新传 `--add-dir`、`--model`、`--settings`、`--print-timeout`，不根据上一次成功推断这一次权限仍正确。

## 4. 启动顺序：preflight → canary → fan-out

### 4.1 零配额 preflight

```bash
work=$(mktemp -d)
skill_dir=<本技能目录>
```

CLI、登录与配额由第 1 节的命令验证，这些都不消耗配额。`read_file` 放行与目标模型产出只能在模型调用中验证，每次调用有一万多 token 的固定开销，所以不单独跑便宜模型探针，由 4.2 的 canary 一次验证；权限配错会在 canary 上表现为 `permission_denied`。

### 4.2 正式只读审查

```bash
agy -p "$(cat <<'EOF'
Review the named module for correctness, races, and security issues.
Read-only: do not edit files or run shell commands.
Return findings with severity, exact file:line, trigger, impact, and suggested fix.
EOF
)" \
  --add-dir . --model gemini-4-neon-medium --output-format json \
  --print-timeout 10m --settings "$settings" \
  </dev/null >"$work/review.json" 2>"$work/review.err"
rc=$?
python3 "$skill_dir/scripts/validate_result.py" "$work/review.json" \
  --exit-code "$rc" --stderr "$work/review.err"
```

canary 成功后才并行剩余独立切片。高成本模型默认单任务；并行时每个任务独立 JSON/stderr 和 conversation id。

## 5. JSON 信封与统一验收

成功示例：

```json
{
  "conversation_id": "…",
  "response": "OK\n",
  "status": "SUCCESS"
}
```

权限拒绝可能长这样，**进程退出码仍是 0**：

```json
{
  "conversation_id": "…",
  "denied_actions": [{"action": "read_file", "display_name": "ReadFile"}],
  "response": "",
  "status": "SUCCESS"
}
```

超时常见 `exit 3`：

```json
{
  "conversation_id": "…",
  "error": "print timeout …",
  "finished_reason": "print_timeout",
  "response": "partial",
  "status": "ERROR"
}
```

配额错误可能同时带 `denied_actions` 或非空部分 response。只补权限无法恢复配额，部分进度文字也不是 findings。

`scripts/validate_result.py` 统一处理这些组合：

| validator 退出码 | classification | 处理 |
|---|---|---|
| 0 | `success` | 业务复核；只读任务再比对 git 状态 |
| 10 | `permission_denied` | 只补精确权限或避免该工具 |
| 11 | `quota_exhausted` | 不立即重试；保留会话，等待用户选择 |
| 12 | `print_timeout` | 同一会话续跑并汇总 |
| 13 | `partial_error` | 保留部分输出，恢复后重新验收 |
| 14 | `error` | 查 error/stderr；包括 SUCCESS 但空输出 |
| 20 | `invalid_result` | JSON 缺失、损坏或不是对象 |

脚本不会打印 response 正文，只输出分类、是否有输出、conversation id、denied actions 和恢复建议。

## 6. 结构化审查

```bash
agy -p "Review the diff and return a verdict with up to 3 findings." \
  --model gemini-4-neon-medium --output-format json \
  --json-schema '{
    "type": "object",
    "properties": {
      "verdict": {"type": "string", "enum": ["approve", "comment", "request_changes"]},
      "findings": {
        "type": "array",
        "items": {
          "type": "object",
          "properties": {
            "file": {"type": "string"},
            "line": {"type": "integer"},
            "severity": {"type": "string"},
            "issue": {"type": "string"}
          },
          "required": ["file", "line", "severity", "issue"]
        }
      }
    },
    "required": ["verdict", "findings"]
  }' \
  --print-timeout 10m --settings "$settings" \
  </dev/null >"$work/structured.json" 2>"$work/structured.err"
```

检查 `.structured_output`，仍运行 validator；schema 不能保证任务已完成，只能约束最终输出形状。

## 7. 恢复策略

### 权限拒绝

- `read_file`：检查 `--settings` 是否带 `read_file(*)` 且续跑时重新传了，重跑 canary。
- `command`：若 brief 禁止 shell，续跑要求只用 `read_file`；确需 git 才加具体规则。
- 不用 `--dangerously-skip-permissions` 或 `always-proceed` 掩盖只读配置错误。

### print timeout

```bash
agy -p "Stop exploring. Summarize the findings you already have." \
  --conversation <conversation_id> --add-dir . --model <same-model> \
  --output-format json --print-timeout 10m --settings "$settings" \
  </dev/null >"$work/resume.json" 2>"$work/resume.err"
```

保存进程 exit code 后运行 validator。不要从头重跑。

### 配额耗尽

`RESOURCE_EXHAUSTED` / HTTP 429 时：

1. 不立即重试，不扩大并发，即使 error 字段声称 retryable。
2. 保存 conversation id；部分 response 只作草稿。
3. 以 `agy usage` 为准，报告目标模型族两个窗口的余量与重置时间，由用户决定等待或更换模型/凭据。
4. fan-out 中已成功的结果保留，只恢复失败会话。

### 参数与认证

- `exit 1`：常见于无效 flag/settings/model/effort、认证或 host sandbox。
- `exit 2`：flag 冲突或输入参数错误。
- `exit 3`：超时、配额或服务错误，必须看 JSON/stderr 细分。

## 8. 模型（以本机 `agy models` 为准）

| 场景 | slug |
|---|---|
| 便宜的小任务 | `gemini-4-hydrogen-low` |
| 日常 review | `gemini-4-neon-low` / `gemini-4-neon-medium` |
| 大型代码 review | `gemini-4-carbon-high`，先单任务 canary |
| 难架构 / 深度审查 | `gemini-4-neon-high` |

用户指定模型时不要静默换模型。`--effort` 不受支持时 exit 1 并列出可用值。

## 9. stream-json 与单进程多轮

实时进度可用 `--output-format stream-json`；最终仍需检查最后 result 的 status、response、denied_actions 和 error。它不是跳过验收的理由。

```bash
printf '%s\n' \
  '{"event":"user","message":{"content":"Reply with exactly: apple."}}' \
  '{"event":"user","message":{"content":"What word did you just read?"}}' \
  | agy --input-format stream-json --output-format stream-json </dev/stdin
```

## 10. 最终 host 验收

只读：

1. validator 返回 `success`。
2. response/structured_output 是最终答案，不是探索进度。
3. findings 的文件、行号、触发路径经 host 复核，severity 按复核结论重定；能实跑的在真实调用路径上实跑。
4. `git status --porcelain` 与启动前一致。

写任务：

1. validator 返回 `success`。
2. host 审查完整 diff。
3. host 跑项目最窄测试/typecheck/build。
4. 用户决定 merge/squash/清理；不自动 merge/push。
