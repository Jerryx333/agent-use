# Writing adapters

Adapters are trusted local programs. Start with
[echo_adapter.py](../examples/echo_adapter.py) for a protocol implementation or
[cli_adapter.py](../examples/cli_adapter.py) to wrap an existing command.
See [the protocol reference](DISPATCHER.md) for complete registry, metadata,
environment, and artifact rules.

## Bundled adapters

The bundled registry points to scripts in [adapters/](../adapters/). Use the
[CLI setup and sign-in table](../README.md#bundled-adapters) and select a
`*-only` profile. The installer links the bundled registry only when the
user registry is absent or already points to the same file.

## Input and output

Read one JSON object from stdin. The dispatcher supplies these fields:

| Field | Meaning |
| --- | --- |
| `protocol_version` | Integer `1` |
| `task_file` | Absolute path to an existing UTF-8 task file |
| `output` | Absolute path to the attempt output directory; create it if needed |
| `model` | Resolved model string or `null` for the CLI default |
| `timeout` | Timeout budget in seconds |
| `options` | Object containing declared defaults and permitted overrides |
| `expect_exact` | Expected response string, or `null` |
| `workdir` | Resolved absolute workspace directory, or `null` for `access=none` |
| `access` | `none` (default), `ro`, or `rw` |

Emit exactly one JSON object on stdout. Put safe diagnostics on stderr, never
progress messages on stdout. Adapter stdin has a 4 MiB limit; combined stdout
and stderr also have a 4 MiB limit.

A successful adapter exits zero and returns:

```json
{"protocol_version":1,"state":"staged_for_review","accepted":false,"response":"draft text"}
```

`response` must be a nonblank string. The dispatcher checks `expect_exact`, so
the adapter need not duplicate that check. Optional `metadata` must be an object;
only recognized fields described in the protocol reference are retained.

A failure returns:

```json
{"protocol_version":1,"state":"failed","accepted":false,"reason":"example_failure","fatal":false}
```

`protocol_version` must be integer `1`, and `accepted` must be exactly `false`
on either response. A failure object can accompany a nonzero process exit.
`reason` must match `[a-z][a-z0-9_]{0,63}`. Optional `fatal` must be boolean.
Optional `detail` is made printable and truncated to 240 characters, which is
not credential redaction. For `credential_missing`, `missing_credential` can
identify what is missing with a safe label, never its value.

Ordinary failures, invalid responses, and timeouts advance to the next route.
`credential_missing` and `keychain_authorization_pending` are fatal categories;
an adapter can also set `fatal: true`. Fatal failures preserve their reason in
a single-route run but still allow fallback in a configured multi-route chain.
`interrupted` always stops the entire chain. Exhaustion reports
`all_providers_failed`. `staged_for_review` means a draft is available, not that
its contents or the adapter's actions have been approved.

## Workspace tool modes

Read `workdir` and `access` from the request; for older callers, missing fields
mean `null` and `none`. Register `tool_policy: "workspace"` only when your adapter
implements all three modes. Default `none` must hard-disable tools, exactly like
`disabled`; a prompt instruction alone is insufficient. Unsupported workspace
modes must fail before starting the agent.

For `ro`, set the agent subprocess cwd to `workdir` and allow only read-file,
search, and directory-listing tools. Disable editing, writes, Bash, and other
command execution. For `rw`, set cwd to `workdir`, enable all built-in tools
(including editing, writing files, and Bash), and bypass confirmation
(equivalent to `bypassPermissions`). Do not wrap execution in `sandbox-exec`.
In every mode, do not load MCP: retain strict MCP configuration and empty
setting sources. The core does not configure provider-specific tool flags.

Return `staged_for_review` and a text `response` as usual: a review conclusion
for `ro`, a change description for `rw`. Writes land directly in `workdir`; the
caller reviews the diff. Artifacts in `output` do not isolate those changes, and
a failed route may already have changed files before fallback.

## Process and credential safety

Launch child commands as argv arrays without shell evaluation. Do not interpolate
task text into shell commands. Respect `timeout` and begin cleanup early enough
to terminate and reap your children before the budget expires. Handle interruption
and clean up in a `finally` block on success and failure as well as timeout.
If children start separate sessions or process groups, explicitly clean those up:
the dispatcher's process-group cleanup cannot reach detached descendants.
The dispatcher enforces an outer deadline of the supplied budget plus 8 seconds;
that grace period is for cleanup, not additional task execution.

The registry and adapters have the authority of local executable code. A writable
registry can select arbitrary commands. `accepted: false` cannot prevent side
effects. `tool_policy` is a declaration, not a sandbox or enforcement mechanism.

The subprocess environment uses a default allowlist. Registry `env_names` adds
exact names and `env_prefixes` adds case-sensitive prefixes for that provider.
Prefer narrowly scoped permissions; see the protocol reference for allowed names
and prefix syntax. Adapters own authentication. Never return credentials in
responses, metadata, failure details, or diagnostics, and never put them in tasks
or registry options. Task and response artifacts are local plaintext.

## Quick integration with a local CLI

The shipped `upper` registration uses this command and belongs to `cli-demo`:

```json
["{python}", "-B", "{repo}/examples/cli_adapter.py", "--", "tr", "a-z", "A-Z"]
```

The registry expands `{python}` and `{repo}`. Arguments after `--` belong to the
target command. The wrapper replaces every occurrence of `{model}` and `{task_file}` in each argument
literally, in a single pass, without shell evaluation. For example, a local executable
that accepts these flags could use:

```json
["{python}", "-B", "{repo}/examples/cli_adapter.py", "--", "local-cli", "--model", "{model}", "--input", "{task_file}"]
```

Replace the executable and flags with those of your own CLI. The wrapper also
sends task bytes to stdin, uses UTF-8 stdout as the response, and discards stderr.
It does not translate `options` into command arguments. It cleans up its owned
target process group when execution ends.

| CLI outcome | Failure `reason` |
| --- | --- |
| Missing executable | `cli_not_found` (`fatal: true`) |
| Other launch error | `cli_unavailable` |
| Nonzero exit | `cli_exit_nonzero` |
| Empty or whitespace-only stdout | `empty_output` |
| Deadline exceeded | `timeout` |
| Stdout over 4 MiB | `output_too_large` |
| Invalid UTF-8 | `invalid_utf8` |

Other wrapper failures include `invalid_command`, `input_limit`,
`cli_adapter_failed`, and `interrupted` (`fatal: true`). The dispatcher separately
limits the complete adapter protocol output, including JSON overhead.

Register your adapter with a nonempty argv `command`, a `default_model`, and
optional `timeout`, `options`, `tool_policy`, `env_names`, and `env_prefixes`.
Add it to a profile. Option overrides must use keys declared in `options`.
Relative command paths resolve against the caller's working directory.

## Validate and test

From the repository root, validate the shipped CLI route without launching it:

```bash
printf '%s' '{"version":1,"task":"hello","profile":"cli-demo"}' | python3 -B scripts/agent_use.py validate
```

Successful validation exits zero and returns `state: "valid"` with resolved
routes. It checks the registry and request, not executable availability, adapter
responses, authentication, or side effects. For a separate registry, add
`--config registry.json`; `--request request.json` reads a request from a file.

Then run the offline example and check its response:

```bash
printf '%s' '{"version":1,"task":"hello","profile":"cli-demo","expect_exact":"HELLO"}' | python3 -B scripts/agent_use.py run
bash scripts/test.sh
```

For a new adapter, also exercise failure responses, malformed output, timeouts,
interruption, and child cleanup. Use fresh output directories after changing
dependencies or runtime environment; validation alone is not an execution test.

For registries outside this repository, see [Private adapters](DISPATCHER.md#private-adapters).

Registry precedence is `--config` > nonempty `AGENT_USE_CONFIG` >
`${XDG_CONFIG_HOME:-~/.config}/agent-use/dispatcher.json` > bundled registry.
Only a nonempty, absolute `XDG_CONFIG_HOME` is used; otherwise use `~/.config`.
A missing explicit or environment-selected registry, or a broken user-registry
symlink, is an error without fallback. An absent user registry uses the bundled
registry. `XDG_CONFIG_HOME` is only for discovery, not the subprocess allowlist.

## 可选工具轨迹

适配器可在 `metadata.trajectory` 返回工具输入列表，成功或失败尝试均可提供。
示例：`{"ts": "2026-11-20T00:00:00.123+00:00", "tool": "read", "input": "工具输入", "rejected": true}`。
时间使用带时区且完整到秒的 ISO 格式，核心统一成 UTC 毫秒格式；兼容数字 Unix 秒（不是相对秒）。无时区、不完整或越界时间会丢弃该项。
`tool` 为 1–128 字符无空白短字符串；`input` 截至 2000 字符。可选布尔 `edit` 仅表示确认已修改文件；`rejected` 表示调用被拒绝。OpenCode 无工具模式仍记录被拒绝的调用并标记 `rejected: true`。
每个适配器及核心分别限制最多 2000 项、JSON 编码后最多 1 MiB（使用 ASCII 转义后的 UTF-8 字节数保守计量），超过预算丢弃后续项，并在 metadata / attempt 中标记 `trajectory_truncated: true`。
换模型、重试时已采集的轨迹按顺序合并在同一文件。`trajectory.jsonl` 使用独占临时文件、0600 权限和原子替换；拒绝符号链接尝试目录，目标链接仅替换链接本身。status.json 不重复保存轨迹正文。
调度 attempt 的 `transcript_path` 为绝对路径，失败尝试也可能包含该路径。无有效项或写入失败省略路径，不改变正文、状态或 usage。轨迹只含工具输入，不保留 CLI 会话；调用方应避免在输入中包含凭据。
