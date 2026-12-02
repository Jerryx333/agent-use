# Dispatcher protocol

## Interfaces

Python 3.11+ and POSIX process groups and advisory locks are required.
`agent_use.py list` prints the provider catalog. `validate` reads and validates a
request without launching adapters. `run` executes it. Use `--config PATH` to
select a registry and `--request PATH` to read a request file (default: stdin).
Input is limited to 4 MiB. Stdout contains JSON; progress goes to stderr.
Successful listing, validation, or staging exits 0; failure exits 1.

A request is an object with:

| Field | Meaning |
| --- | --- |
| `version` | Required integer `1` |
| `task` | Required nonblank string |
| `output` | Optional output directory; otherwise a fresh temporary location |
| `profile` | Registered profile; mutually exclusive with `providers` |
| `providers` | Ordered, nonempty list of names or route objects, without duplicates |
| `models` | Map of selected provider names to model overrides |
| `timeout` | Override each route's timeout, in seconds |
| `expect_exact` | Optional exact response string, checked by the dispatcher |
| `require_no_tools` | Boolean; require `disabled` or `workspace` with `access=none` |
| `workdir` | Existing directory, resolved to an absolute path; required for `ro`/`rw`, forbidden for `none` |
| `access` | `none` (default), `ro`, or `rw`; `ro`/`rw` conflict with `require_no_tools` |

Route objects accept `provider`, `model`, `timeout`, and `options`. Unknown fields
are rejected. Models are nonblank single-line strings of at most 256 characters.
Timeouts are finite numbers in `(0, 86400]`; booleans are not timeouts.

The file interface is `run_agent.py TASK_FILE OUTPUT`, with optional `--config`,
`--profile`, `--order name,name`, repeated `--model provider=model`, repeated
`--option PROVIDER.KEY=VALUE`, `--timeout`, `--expect-exact`, and
`--require-no-tools`, `--workdir DIR`, and `--access none|ro|rw`.

| Workspace parameter | Meaning |
| --- | --- |
| `--workdir DIR` | Existing directory resolved to an absolute path; required with `ro`/`rw`, forbidden with `none` |
| `--access none` | Default mode with no workspace supplied. Workspace adapters must hard-disable tools |
| `--access ro` | Read files, search, and list directories; no editing or commands |
| `--access rw` | All built-in tools, including editing, writing, and Bash, with confirmations bypassed |

Codex is a `guarded` provider. With `access=none`, its read-only sandbox
still permits file reads. For routes that guarantee tools are disabled,
set `require_no_tools` and select a compatible profile.

Workspace access conflicts with `--require-no-tools`. Option overrides must target selected providers and keys
already declared in their registry `options`. Duplicate targets are rejected.
Values are strings, including empty strings; adapters validate their own value
semantics. JSON route options also require declared keys, but retain scalar types.

## Registry

The registry has integer `version: 1`, `providers` and `profiles` objects, and a
registered `default_profile`. Names match `[a-z][a-z0-9_-]{0,63}`.
A profile is an ordered list of provider names or route objects.

Provider fields:

| Field | Meaning |
| --- | --- |
| `command` | Required nonempty argv array; no shell evaluation |
| `default_model` | Required model string or `null` to let a compatible adapter use its CLI default |
| `enabled` | Boolean, default `true` |
| `models` | Optional descriptive model list, not an exhaustive restriction |
| `timeout` | Default route timeout, default 60 seconds |
| `options` | Non-sensitive scalar defaults and declared override keys |
| `tool_policy` | `disabled`, `guarded`, `unknown` (default), or `workspace` |
| `env_prefixes` | Optional array of additional allowed environment prefixes |
| `env_names` | Optional array of additional allowed exact environment names |

| `tool_policy` value | Declaration |
| --- | --- |
| `disabled` | Tools hard-disabled |
| `guarded` | Tools guarded by the adapter; does not satisfy `require_no_tools` |
| `unknown` | Tool policy unspecified |
| `workspace` | Supports `ro`/`rw`; hard-disables tools for `none`, satisfying `require_no_tools` |

For `access=ro` or `rw`, resolution retains only `workspace` routes, preserving
their order; no remaining enabled workspace routes is an error. Existing
provider registrations are unchanged. Adapters enforce the requested tool mode
and set their agent subprocess cwd to `workdir`; the dispatcher passes fields
without changing its own cwd. MCP must never load in any mode; use strict MCP
configuration and empty setting sources. No `sandbox-exec` wrapper is used.

Each environment prefix must match `[A-Z][A-Z0-9]{1,62}_`: a trailing
underscore and at least three characters are required. Matching is case-sensitive
`startswith`. Exact names must match `[A-Z_][A-Z0-9_]{0,63}`; names starting
with `LD_` or `DYLD_`, and `PYTHONPATH`, `PYTHONSTARTUP`, `NODE_OPTIONS`,
`BASH_ENV`, and `ENV` are rejected. Omitting either array is equivalent to `[]`.
These permissions apply only to the provider's subprocess. The catalog includes
both declarations.

Option names use the same syntax as provider names; names suggesting secrets
are rejected. Values may be strings, booleans, integers, or finite floats.
Never put credentials in registry options. `{python}`, `{repo}`, and `{config_dir}`
substitutions are supported in command arguments. Relative command paths resolve against the
caller's working directory, not the registry directory.

To wrap a local CLI, register `command` as
`["{python}", "-B", "{repo}/examples/cli_adapter.py", "--", "<prog>", "<arg>"]`.
Arguments after `--` support literal, single-pass `{model}` and `{task_file}`
substitution without shell evaluation. Task text goes to stdin; UTF-8 stdout
becomes the response. The offline `cli-demo` profile runs `tr a-z A-Z`.
Nonzero exit, empty output, missing executable, timeout, and stdout over 4 MiB
report `cli_exit_nonzero`, `empty_output`, `cli_not_found` (fatal), `timeout`,
and `output_too_large`, respectively. Whitespace-only output is empty. Stderr
is discarded. Timeout cleanup terminates the owned target process group.

Model precedence is request `models`, route model, then registry default.
Timeout precedence is request timeout, route timeout, then registry default.
Options merge registry defaults and route overrides, then file-CLI overrides.
Disabled providers are skipped in profiles; explicitly requesting one fails
with `provider_disabled`. No enabled routes also produces that failure.

## Private adapters

Keep your adapters and registry in a separate directory or private repository,
for example `~/my-adapters/`. In that registry, use a command such as
`["{python}", "-B", "{config_dir}/adapter.py"]` to reference your adapter.
`{config_dir}` expands in each command argument to the real directory containing
the registry, after resolving symlinks. `{python}` and `{repo}` remain available.

Select the registry with:

```bash
export AGENT_USE_CONFIG="$HOME/my-adapters/dispatcher.json"
python3 -B scripts/agent_use.py list
```

Only a nonempty, absolute `XDG_CONFIG_HOME` is used; otherwise use `~/.config`.

Alternatively, create a symlink at the default user location:

```bash
case "${XDG_CONFIG_HOME:-}" in /*) config_home="$XDG_CONFIG_HOME" ;; *) config_home="$HOME/.config" ;; esac
mkdir -p "$config_home/agent-use"
ln -sfn "$HOME/my-adapters/dispatcher.json" "$config_home/agent-use/dispatcher.json"
```

Both entry points use this lookup order: explicit `--config PATH`, nonempty
`AGENT_USE_CONFIG` (with `~` expansion), the user registry at
`${XDG_CONFIG_HOME:-~/.config}/agent-use/dispatcher.json`, then the bundled
`config/dispatcher.json`. An empty `AGENT_USE_CONFIG` is ignored.
`XDG_CONFIG_HOME` only selects the registry; it is not added to the subprocess
allowlist. A selected missing or unreadable registry is an error, with no fallback;
a broken symlink at the user location is also an error. `agent_use.py list`
includes `config_path`, the resolved absolute registry path, for troubleshooting.

## Adapter protocol

The adapter receives one JSON object on stdin:

```json
{
  "protocol_version": 1,
  "task_file": "task.txt",
  "output": "attempt-output",
  "model": "echo-1",
  "timeout": 60,
  "options": {"prefix": "echo: "},
  "expect_exact": null,
  "workdir": null,
  "access": "none"
}
```

Actual `task_file` and `output` values are absolute paths. The task file exists;
the adapter may create its attempt output directory if needed.
`workdir` is an absolute directory for `ro`/`rw`, or `null` for `none`.
The protocol version remains 1; these are additive fields. Default `none`
must hard-disable tools in workspace adapters. For `ro`, return a review
conclusion; for `rw`, return a change description and write directly into
`workdir`, with the caller reviewing the diff. See [workspace tool modes](ADAPTERS.md#workspace-tool-modes).
The dispatcher passes a timeout budget and enforces a process deadline of that budget plus
8 seconds. Adapters should put diagnostics on stderr and emit exactly one JSON
object on stdout. Combined stdout and stderr are limited to 4 MiB; adapter stdin
has a separate 4 MiB limit. Timeout or interruption terminates the process group,
with forced termination after a short grace period.

Successful response:

```json
{"protocol_version":1,"state":"staged_for_review","accepted":false,"response":"echo: hello"}
```

The response must be nonblank and match `expect_exact` if provided. The adapter
need not implement that check. `accepted` must be exactly false, and protocol
version must be integer 1. A nonzero process exit cannot report success.

Failure response (may also accompany a nonzero exit):

```json
{"protocol_version":1,"state":"failed","accepted":false,"reason":"example_failure","fatal":false}
```

Reasons match `[a-z][a-z0-9_]{0,63}`. Optional `fatal` must be boolean.
Optional `detail` is normalized to printable text and truncated to 240 characters;
it is not secret detection. For `credential_missing`, a `missing_credential`
label is accepted only if it matches `[A-Za-z][A-Za-z0-9_. /-]{0,127}`.
The scheduler does not retrieve credentials. Do not emit secret values.

Optional success `metadata` must be an object. Recognized fields are model and
transport identifiers (`actual_model`, `selected_model`, `transport`), nonnegative
finite numbers (`credits`, `switch_count`, `model_switch_count`), nonnegative
integer token counts in `usage`, and at most 12 sanitized `model_attempts`.
Failed attempts also retain sanitized `model_attempts`. Other metadata is discarded. Usage keys are `input_tokens`, `output_tokens`,
`thinking_tokens`, `cache_read_tokens`, `cache_write_tokens`, and `total_tokens`.
Counts cover the whole run (every model turn and every fallback model, not just
the last). `input_tokens` excludes cache reads but includes cache writes;
`cache_read_tokens` is the cached input; `cache_write_tokens` is the part of
`input_tokens` written to cache; `output_tokens` already includes
`thinking_tokens`. Both of the last two are breakdowns only. Report only what the
upstream counted: omit a key rather than estimate it, and omit `usage` entirely
when any turn's input or output count is unknown.

### Allow paid models

Each bundled provider defaults to `options.allow_paid: false`, keeping its
existing free-model restrictions. Providers that already follow the connected
CLI's account settings keep that behavior. Billing and model access are controlled
by the upstream account. Charges incurred after enabling the option are the
user's responsibility.

To enable it persistently, add `"allow_paid": true` to the selected provider's
existing `options` object in the registry. To override that boolean for one
request, pass a provider route object:

```json
{"version": 1, "task": "Draft a summary", "providers": [{"provider": "opencode", "model": "example/paid-model", "options": {"allow_paid": true}}]}
```

The model identifier is illustrative. Use one supported by the connected CLI and
account. Set the request option to `false` to override a registry setting of
`true`.

For the file interface, use `--option opencode.allow_paid=true`. The registry
must declare the option for a request to override it. JSON requires a boolean.
The file interface accepts `true` and `false` for this option.

Each provider attempt records `allow_paid`, `actual_model`, and
`metadata.model_source`. The source is `reported` when the adapter confirms a
model and `requested` when the dispatcher uses the requested model as a fallback.
`cli_default` means the CLI chose its default without reporting a model name.
In that case `actual_model` is null.

## Failure and fallback semantics

Ordinary failures, invalid protocol, empty or mismatched responses, and timeouts
advance to the next route. `credential_missing` and
`keychain_authorization_pending` are fatal categories. An adapter can also
explicitly set `fatal: true`. For a single route, fatal failure preserves its
reason. In a configured multi-route chain, those failures still try the next
route. `interrupted` always stops the entire chain. Exhaustion reports
`all_providers_failed`. Unexpected scheduler failures report `router_failed`.
Raw process exceptions and invalid protocol payloads are not included in status.

## Reason codes

`protocol_version` must be integer `1` (not a boolean). Adapter failure reasons,
including custom reasons, must match `[a-z][a-z0-9_]{0,63}`.
The following vocabulary covers reasons emitted or recognized by the source.
“No” means a route failure allows fallback. “Single route” means fatal only
stops a single-route run and preserves its reason; multi-route fallback continues.
“Whole chain” means no further routes run. Terminal router failures also end the
request. An adapter's explicit `fatal: true` overrides the default “No” to
“Single route”; `interrupted` always stops the whole chain.
Callers should treat unknown reason codes as non-fatal and record them, while
respecting an explicit fatal flag and the router's final state. Do not automatically
resend failed runs; inspect the cause and use a new output directory when retrying.

| reason | Produced by | Meaning | Fatal / stopping scope | Suggested caller action |
| --- | --- | --- | --- | --- |
| `validation_failed` | router | Response is blank or fails the exact-response check | No | Inspect expected response and adapter output |
| `invalid_protocol` | process runner / router | Invalid JSON or response envelope, version, state, reason, or metadata | No | Fix the adapter protocol |
| `timeout` | process runner / adapter | Execution deadline exceeded | No | Inspect runtime and timeout budget |
| `interrupted` | router / adapter | Execution was interrupted | Whole chain | Record cancellation; resume only deliberately |
| `credential_missing` | adapter; recognized by router | Required credential or capability is absent | Single route | Provision the named capability securely |
| `keychain_authorization_pending` | adapter; recognized by router | Secure credential access awaits authorization | Single route | Complete authorization before retrying |
| `provider_failed` | router | Unexpected attempt exception without a valid category | No | Inspect local diagnostics |
| `all_providers_failed` | router | All configured routes failed | Terminal: chain exhausted | Inspect individual attempt reasons |
| `router_failed` | router | Unexpected scheduler failure while recording or routing | Whole chain | Inspect artifacts and local runtime |
| `provider_disabled` | router | Explicit provider is disabled or no enabled routes remain | Terminal: no routes launched; fatal flag false | Update selection or registry |
| `invalid_request_or_run` | router | JSON entry point rejected input, configuration, or run state | Terminal: request rejected | Correct request, registry, or output location |
| `invalid_options` | router / adapter | `options.allow_paid` is not a boolean. | Request rejected or single-route failure | Supply a JSON boolean |
| `invalid_config` | router | Configuration validation exception category; usually wrapped as invalid_request_or_run by the JSON entry point | No when recorded as an attempt | Correct the registry or route settings |
| `input_limit` | process runner / adapter | Input exceeds 4 MiB | No | Reduce request or task size |
| `output_limit` | process runner / bundled CLI adapters | Combined stdout and stderr, or Codex response file, exceed 4 MiB | No | Reduce response or diagnostics |
| `adapter_unavailable` | process runner | Adapter process could not be started | No | Check command, installation, and permissions |
| `adapter_failed` | process runner | Adapter exited nonzero without a failed-state reply | No | Fix exit status and failure envelope |
| `adapter_io_failed` | process runner | Adapter pipe or process I/O failed | No | Inspect process and local I/O |
| `output_too_large` | adapter | Generic CLI stdout exceeds 4 MiB or ACP output exceeds its limits | No | Limit CLI output |
| `empty_output` | adapter | Wrapped CLI output is blank | No | Check CLI invocation and response |
| `cli_exit_nonzero` | adapter | Wrapped CLI exited nonzero | No | Inspect the CLI failure locally |
| `cli_not_found` | adapter | Wrapped executable is missing | Single route | Install it or correct the command |
| `cli_unavailable` | adapter | Wrapped executable could not be started for another OS reason | No | Check permissions and executable format |
| `invalid_command` | adapter | CLI wrapper requires -- followed by a command | No | Correct registry argv |
| `invalid_utf8` | adapter | Task or wrapped CLI output is not valid UTF-8 | No | Use UTF-8 input and output |
| `cli_adapter_failed` | adapter | Unexpected CLI wrapper exception | No | Inspect wrapper inputs and local runtime |
| `empty_response` | adapter | The CLI returned no usable text. | No | Inspect the route and request |
| `free_tier_rejected` | adapter | OpenCode upstream rejected free-tier access. | Single route with paid models disabled | Inspect the route and request |
| `free_window_invalid` | adapter | WorkBuddy free-window configuration is invalid. | Single route | Inspect the route and request |
| `invalid_access` | adapter | The adapter does not support the requested access mode. | Single route | Inspect the route and request |
| `invalid_effort` | adapter | The adapter does not support the requested effort. | Single route | Inspect the route and request |
| `invalid_fallback_models` | adapter | The fallback model list is malformed or contains disallowed models. | Single route | Inspect the route and request |
| `invalid_model` | adapter | The requested model identifier is invalid. | No | Inspect the route and request |
| `invalid_request` | adapter | The adapter rejected the protocol, task, or request values. | Single route | Inspect the route and request |
| `network_failed` | adapter | The CLI reported a network or upstream connection error. | No | Inspect the route and request |
| `outside_free_window` | adapter | The remaining WorkBuddy budget does not fit within a free window. | No | Inspect the route and request |
| `promotion_expired` | adapter | The configured WorkBuddy promotion has expired. | No | Inspect the route and request |
| `tool_use_rejected` | adapter | Tool rejection left no usable final response. | No | Inspect the route and request |
| `unsupported_options` | adapter | The adapter received unsupported options. | No | Inspect the route and request |
| `upstream_failed` | adapter | The CLI or service failed without a more specific classification. | No | Inspect the route and request |
| `example_failure` | adapter | Deliberate offline fallback demonstration | No | Use a working route for real tasks |
| `model_unavailable` | Antigravity adapter | agy rejected the selected model and may report available models in `detail` | No | Select a model reported by agy |
| `unexpected_tool_use` | Antigravity adapter | agy reported a tool or subagent event and its process was stopped | No | Discard the run |
| `invalid_stream` | Antigravity adapter | agy emitted malformed or incomplete stream JSON | No | Check CLI compatibility |
| `lock_unavailable` | Antigravity adapter | Could not open the local serial lock | No | Check permissions for the adapter cache |
| `platform_unsupported` | Antigravity adapter | The native adapter requires POSIX process and lock support | Single route | Use a supported runtime |

### Recommended generic adapter reasons

Core routing recognizes these adapter categories without generating them directly. They have
no built-in fatal classification; an adapter may explicitly set `fatal: true`
with the single-route semantics above.

| reason | Produced by | Meaning | Fatal / stopping scope | Suggested caller action |
| --- | --- | --- | --- | --- |
| `model_not_allowed` | adapter | The service rejected the selected model for this account type | No for upstream rejection | Check model eligibility |
| `quota_exhausted` | adapter (convention) | Available quota exhausted | No by default | Check quota before retrying |
| `rate_limited` | adapter (convention) | Request rate exceeds a limit | No by default | Back off before a deliberate retry |
| `payment_required` | adapter (convention) | Execution requires payment authorization | No by default | Obtain explicit spending authorization |
| `verification_required` | adapter (convention) | Interactive verification is required | No by default | Complete verification manually |
| `model_not_allowed` | adapter (convention) | Requested model is not permitted | No by default | Choose an allowed model |
| `capacity_unavailable` | adapter (convention) | Execution capacity is temporarily unavailable | No by default | Retry later or choose another route |
| `auth_failed` | adapter (convention) | Authentication was rejected | No by default | Repair authentication securely |

## Artifacts and reuse

Run state moves from `running` to `staged_for_review` or `failed`. Every state
keeps `accepted: false`. `status.json` is atomically replaced as attempts advance;
`task.txt`, `response.txt` on success, and an `attempts` directory accompany it.
Attempts record provider, requested model, options, state, elapsed time, and
sanitized failure or metadata fields. JSON `run` adds `run_directory` and the
successful response text. File `run_agent.py` prints status only.

Status fields (optional fields appear only when relevant):

| Field | Meaning |
| --- | --- |
| `protocol_version`, `state`, `accepted` | Version 1, current state, and always false acceptance |
| `workdir`, `access` | Absolute workspace path or `null`, and requested access mode |
| `request_sha256`, `response_sha256` | Request fingerprint and successful response hash |
| `order`, `current_provider`, `selected_provider` | Route order, active route, and successful route |
| `reason`, `fatal` | Terminal failure reason and optional fatal flag |
| `scheduler_versions` | Core source filename → SHA-256, including rejected disabled-provider runs |
| `attempts` | Ordered attempt records with provider, state, requested model, options, elapsed_s, and optional failure or metadata fields |
| `attempts[].adapter_versions` | Existing command file key → SHA-256 for that attempt's provider, on success and failure |

Scheduler keys retain the existing fingerprint's filenames (`run_agent.py`,
`dispatcher_config.py`, `provider_process.py`). Adapter file keys use paths
relative to the core repository root for core files; otherwise paths under the
resolved registry directory use `config:` plus a normalized relative path.
A command spelled beneath `{config_dir}` may traverse parents, so
`{config_dir}/../scripts/x.py` becomes `config:../scripts/x.py` unless it is a
core file. Other files use only their basename. Keys never contain machine-local
absolute paths. Paths resolve symlinks; core paths take precedence over config
paths. Basename collisions share a key (the last entry in sorted command-file
path order wins); these maps are provenance hints, not unique file identifiers.
Only existing command file arguments are hashed, including a file-valued runtime
executable; PATH lookup and imported dependencies are not included.
Existing successful status is returned unchanged on reuse, without backfilling
new fields into older status files.

A nonblocking advisory lock protects each output location. Existing successful
runs are reusable only when the request fingerprint and response hash match.
The fingerprint covers task content, resolved routes, expected response,
the invocation working directory (resolved absolute path), workspace `workdir` and `access`,
scheduler sources, and the content of existing files appearing as command
arguments. It does not discover imported modules, resolve executables through
PATH for hashing, or hash environment variable values. After changing adapter
dependencies or runtime environment, use a fresh output directory.
Failed, mismatched, or modified runs are never automatically resent.

## Trust boundaries

Commands are trusted local executables run without a shell. The base environment
allowlist is `PATH`, `HOME`, `USER`, `LOGNAME`, `SHELL`, `TMPDIR`, `LANG`, `TERM`,
`PYTHONIOENCODING`, `PYTHONUTF8`, and prefixes `LC_`, `AGENT_USE_`.
Provider `env_prefixes` and `env_names` extend it. This preserves runtime configuration and is not a sandbox. Prefixes can
expose secrets if configured too broadly; adapters remain responsible for their
own authentication and safe diagnostics. The dispatcher never approves drafts,
installs adapters automatically, or enforces an adapter's tool-policy declaration.

## 可选工具轨迹

适配器可在 `metadata.trajectory` 返回工具输入列表，成功或失败尝试均可提供。
示例：`{"ts": "2026-11-20T00:00:00.123+00:00", "tool": "read", "input": "工具输入", "rejected": true}`。
时间使用带时区且完整到秒的 ISO 格式，核心统一成 UTC 毫秒格式；兼容数字 Unix 秒（不是相对秒）。无时区、不完整或越界时间会丢弃该项。
`tool` 为 1–128 字符无空白短字符串；`input` 截至 2000 字符。可选布尔 `edit` 仅表示确认已修改文件；`rejected` 表示调用被拒绝。OpenCode 无工具模式仍记录被拒绝的调用并标记 `rejected: true`。
每个适配器及核心分别限制最多 2000 项、JSON 编码后最多 1 MiB（使用 ASCII 转义后的 UTF-8 字节数保守计量），超过预算丢弃后续项，并在 metadata / attempt 中标记 `trajectory_truncated: true`。
WorkBuddy 按原始行解析，跳过空行和普通日志；verbose 流使用有界收集，超量轨迹降级截断，继续收取最终 result。单个 result 超过 8 MiB 仍报 output_limit。
换模型、重试时已采集的轨迹按顺序合并在同一文件。`trajectory.jsonl` 使用独占临时文件、0600 权限和原子替换；拒绝符号链接尝试目录，目标链接仅替换链接本身。status.json 不重复保存轨迹正文。
调度 attempt 的 `transcript_path` 为绝对路径，失败尝试也可能包含该路径。无有效项或写入失败省略路径，不改变正文、状态或 usage。轨迹只含工具输入，不保留 CLI 会话；调用方应避免在输入中包含凭据。
