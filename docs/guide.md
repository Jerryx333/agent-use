# agent-use usage guide

Start with the [README](../README.md) for what problems it solves. This guide covers run artifacts, registries, integration details, adapters and the trust model.

## Terms

- **Provider**: a named execution target.
- **Adapter**: the program that connects that target to agent-use.
- **Registry**: the JSON configuration listing providers and how to run them.
- **Profile**: an ordered list of providers to try.

## Bundled adapters

Run `bash scripts/install.sh` in this checkout and `python3 -B scripts/agent_use.py list` to view routes. The installer preserves existing registries. Pass `--config config/dispatcher.json` to select the bundled registry explicitly. See the [README](../README.md#bundled-adapters) for CLI installation and login.

Pi and OMP support `none`, `ro`, and `rw` and accept an `effort` override. Both receive tasks through stdin. WorkBuddy and Qoder support `none` only. They run in an empty temporary directory with tools and hooks disabled, an empty MCP configuration and no session persistence. The CLI enforces these controls. The China WorkBuddy route accepts `hy4-preview` and `hy3` and requires `effort=high`. For `hy4-preview`, the remaining timeout plus 60 seconds must fit within `free_windows` (default `23:00-08:00`, comma-separated) in `free_timezone` (default `Asia/Shanghai`). Set `free_until` to a timezone-aware ISO timestamp or leave it empty for no expiry setting. If the gate closes, the route can skip to configured `hy3`. Each edition restricts `fallback_models` to its configured model pool and rotates only on explicit quota exhaustion. A plain HTTP 429 rate limit ends the route. Current model availability and free eligibility are unverified. Usage is billed to the user's own account.

The adapter sets `CODEBUDDY_INTERNET_ENVIRONMENT` to `public` for the international edition and `internal` for the China edition. Set `WORKBUDDY_HOME` and `WORKBUDDY_CN_HOME` to absolute paths when overriding HOME.

The international edition uses your normal HOME. Start `CODEBUDDY_INTERNET_ENVIRONMENT=public codebuddy`, then enter `/login`. If you set `WORKBUDDY_HOME`, use that directory as `HOME` when signing in.

The China edition uses a separate HOME. Run the following command, then enter `/login`. If you set `WORKBUDDY_CN_HOME`, create that directory and use the same `HOME` when signing in.

```bash
mkdir -p ~/.local/share/agent-use/workbuddy-cn-home && HOME=~/.local/share/agent-use/workbuddy-cn-home CODEBUDDY_INTERNET_ENVIRONMENT=internal codebuddy
```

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

Before using a paid OpenCode model, run `opencode auth login` or configure the provider in OpenCode. The paid route uses your OpenCode data directory. The free route keeps its data directory isolated.

With the option enabled, OpenCode CLI accepts identifiers without the `-free` suffix. WorkBuddy accepts models outside its local fallback pools and the China route validates free-window settings and skips the time and expiry checks. ACP continues to use the engine’s advertised model list. Upstream payment errors remain failures.

Daytime testing of a free China account found only `hy4-preview` available, and the service may reject `hy3` with `model_not_allowed`. The bundled route separately gates `hy4-preview` to 23:00–08:00 Shanghai time by default. The service's exact eligibility hours are unverified.

### ACP workspaces

Select `opencode-acp-only`. Read-only access approves only `allow_once` and checks paths in `locations` and `rawInput`. ACP rw permits arbitrary commands as the current user. OpenCode starts with isolated temporary configuration and home directories, and external plugin
isolation is **unverified**. RPC errors such as `-32000` and `-32602` are mapped to adapter reasons.

### Adapter reason codes

| Reason | Meaning |
| --- | --- |
| `adapter_io_failed` | Adapter I/O or process cleanup failed. |
| `cli_not_found` | The configured CLI executable is missing. |
| `cli_unavailable` | The CLI could not be launched for another OS reason. |
| `credential_missing` | The CLI requires authentication or another credential. |
| `empty_response` | The CLI returned no usable text. |
| `free_tier_rejected` | OpenCode upstream rejected free-tier access. |
| `free_window_invalid` | WorkBuddy free-window configuration is invalid. |
| `input_limit` | Input or queued client messages exceed the size limit. |
| `interrupted` | Execution was cancelled or interrupted. The dispatcher stops the fallback chain. |
| `invalid_access` | The adapter does not support the requested access mode. |
| `invalid_effort` | The adapter does not support the requested effort. |
| `invalid_fallback_models` | The fallback model list is malformed or contains disallowed models. |
| `invalid_model` | The requested model identifier is invalid. |
| `invalid_protocol` | The adapter envelope, ACP version, or RPC message is invalid. |
| `invalid_request` | The adapter rejected the protocol, task, or request values. |
| `model_not_allowed` | The requested model is outside the allowed set. |
| `network_failed` | The CLI reported a network or upstream connection error. |
| `output_limit` | Combined stdout and stderr or the Codex response file exceed 4 MiB. |
| `output_too_large` | Generic CLI stdout or ACP output exceeds its applicable limit. |
| `outside_free_window` | The remaining WorkBuddy budget does not fit within a free window. |
| `payment_required` | The service requires payment authorization. |
| `promotion_expired` | The configured WorkBuddy promotion has expired. |
| `quota_exhausted` | The account or service usage allowance is exhausted. |
| `model_not_allowed` | The service rejected the selected model for this account type. This failure is nonfatal. |
| `rate_limited` | Requests exceed the service rate limit. |
| `timeout` | The execution budget expired. |
| `tool_use_rejected` | Tool rejection left no usable final response. |
| `unsupported_options` | The adapter received unsupported options. |
| `upstream_failed` | The CLI or service failed without a more specific classification. |

## Run artifacts

When the CLI chooses its own default and reports no model name, `actual_model` is `null` and `metadata.model_source` is `cli_default`.

When a command exits 0, progress goes to stderr and JSON goes to stdout. These are selected fields from that JSON:

```json
{
  "state": "staged_for_review",
  "accepted": false,
  "selected_provider": "echo",
  "response": "echo: hello"
}
```

The response also includes `run_directory`. Inspect the saved artifacts:

```bash
ls runs/hello
cat runs/hello/response.txt
cat runs/hello/status.json
```

| Artifact | Contents |
| --- | --- |
| `task.txt` | The submitted task |
| `status.json` | State, selected provider, attempt records, and verification hashes |
| `response.txt` | The draft response, written on success (`echo: hello` here) |
| `attempts/` | Per-attempt workspace; adapters may write files here |

An identical successful request can reuse its directory if its fingerprint and response hash still match. After a failed run or changes to the request, artifacts, dependencies, or runtime environment, choose a fresh output directory. Omitting `output` creates a new system temporary location.

In the `fallback-demo` profile, `fail-demo` deliberately fails; `echo` then succeeds. The `attempts` array records both. Interruption stops the chain; see [failure semantics](DISPATCHER.md#failure-and-fallback-semantics).

## Workspace access

The default `access: "none"` supplies no workspace. Workspace adapters hard-disable tools in this mode. Codex is `guarded` and can still read files under its read-only sandbox. Set `require_no_tools` and choose a compatible profile to require routes that guarantee tools are disabled. `tool_policy` accepts `disabled`, `guarded`, `unknown`, and `workspace`. Only providers registered as `workspace` can handle `ro`/`rw`; other routes are filtered out, and an empty result is an error.

For a workspace-capable registry, submit `{"version":1,"task":"Review this repository","workdir":"./repo","access":"ro"}` to the JSON entry point, or use `python3 -B scripts/run_agent.py task.txt runs/review --workdir ./repo --access ro`. `workdir` must exist and is resolved to an absolute path. It is required for `ro`/`rw` and forbidden for `none`; workspace access conflicts with `require_no_tools` / `--require-no-tools`. With `none`, `require_no_tools` accepts both `disabled` and `workspace`.

`ro` allows reading files, searching, and listing directories, without editing or running commands. `rw` enables all built-in tools, including writes and Bash, and bypasses confirmations. The adapter sets cwd to `workdir`, never loads MCP (strict MCP configuration and empty setting sources), and uses no `sandbox-exec` wrapper. Results remain `staged_for_review`: `response` is a review conclusion for `ro` or a change description for `rw`. Writes land directly in `workdir`; review the diff. `status.json` records `workdir`/`access`, and both enter the request fingerprint. See [adapter requirements](ADAPTERS.md#workspace-tool-modes).

## CLI integration details

For the `tr` example in the README, `list`, `validate` and `run` all exit 0: `list` shows `my-cli`; `validate` returns `"state": "valid"`; `run` returns `"response": "HELLO"` and `accepted: false`. Validation checks the registry and request without launching the command. It does not test executable availability, authentication, or runtime behavior.

To connect your model, replace `tr`, `a-z`, and `A-Z` with your installed CLI's executable and actual arguments, and set `default_model` to your model identifier. Everything after `--` belongs to that CLI. The wrapper sends task text to stdin and uses nonblank UTF-8 stdout as the response; stderr is discarded. It replaces every occurrence of `{model}` and `{task_file}` in each argument in a single pass (substituted values are not expanded again), so a CLI that takes file input can receive the task file path. No shell expansion occurs, and `options` are not converted into CLI arguments. Configure authentication using the CLI's own mechanism; declare any additional environment access with registry `env_names` or `env_prefixes`. See [the integration guide](ADAPTERS.md#quick-integration-with-a-local-cli).

`{python}` means the current Python interpreter and `{repo}` the agent-use root.

## Where registries live

Keep the registry at any path selected by `--config`, or install it at the user location below. Both entry points select one registry in this order:

1. Explicit `--config PATH`.
2. Nonempty `AGENT_USE_CONFIG` (with `~` expansion).
3. `${XDG_CONFIG_HOME:-~/.config}/agent-use/dispatcher.json`.
4. The bundled `config/dispatcher.json`.

Only a nonempty, absolute `XDG_CONFIG_HOME` is used; otherwise the base is `~/.config`. An absent user registry selects the bundled registry. A selected missing, unreadable, or invalid registry is an error, with no fallback; a broken symlink at the user location is also an error. `XDG_CONFIG_HOME` controls discovery only and is not added to the subprocess environment allowlist.

`list` reports `config_path`, the resolved registry path. The README examples pass `--config` explicitly so that a registry already on your machine does not affect them.

## Write your own adapter

Start with [echo_adapter.py](../examples/echo_adapter.py) when wrapping a CLI is not enough. Read one JSON request from stdin, read the UTF-8 task from `task_file`, and emit exactly one JSON object on stdout. Success requires exit code 0, `protocol_version: 1`, `state: "staged_for_review"`, `accepted: false`, and a nonblank `response`. Failure uses `state: "failed"` and a machine-readable `reason`.

Register an argv `command` and `default_model`, then add the provider to a profile. Declare overridable keys in `options` and additional environment access in `env_names` or `env_prefixes`. Test failure, timeout, interruption, and child-process cleanup as well as success. See [Writing adapters](ADAPTERS.md), [the dispatcher protocol](DISPATCHER.md), and [Reason codes](DISPATCHER.md#reason-codes).

## Private adapters

Put custom adapters and your registry in a separate directory or private repository, such as `~/my-adapters/`. This private overlay is a separately selected registry, not an automatic merge with the bundled one. Select it using `--config`, `AGENT_USE_CONFIG`, or the user registry location described above; a symlink at that location also works.

In its command array, use `["{python}", "-B", "{config_dir}/adapter.py"]` to refer to a private adapter. `{config_dir}` is the registry's real containing directory after resolving symlinks. `{python}` and `{repo}` remain available. See [Private adapters in the protocol](DISPATCHER.md#private-adapters).

## Trust model

The dispatcher does not obtain, store, or manage credentials. Adapters own authentication. Keep secrets out of tasks, registry options, responses, and diagnostics. Commands run as argv without a shell. Subprocess environments use an allowlist; the trusted registry declares additional access.

Treat registries and adapters as local executable code. Anyone who can change a registry can cause arbitrary commands to run. Adapters have the current user's operating-system permissions. This is not a sandbox: review code and commands before running them. `tool_policy` is a declaration, not system-level enforcement.

`accepted: false` marks a draft for review; it cannot prevent adapter side effects. Task and response artifacts are local plaintext. All outputs need human or caller review. See [Trust boundaries](DISPATCHER.md#trust-boundaries) for details.

## Requirements

- Python 3.11+; the core and bundled adapters use only the standard library.
- A POSIX system, such as Linux or macOS. The code and tests require POSIX process groups and `fcntl` file locks; native Windows is not supported.
- Git to clone the repository, Bash for the README commands and tests, and the standard `tr` utility for the CLI example.
- The examples run offline without a model account. Downloading the repository for the first time requires network access; if you already have a local copy, skip the clone step.

Run offline tests and shell checks from the repository root with `bash scripts/test.sh`; add `--durations` for the slowest 10 cases. Default module concurrency is `max(1, CPUs // 4)`; `-j N` is capped at `max(1, CPUs // 2)`. The runner attempts nice 10 automatically and isolates each module with a temporary HOME. There are no heavy cases or heavy-test switches.
