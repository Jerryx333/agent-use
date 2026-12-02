# agent-use

[English](README.md) | [中文](README.zh-CN.md)

Hand a task to any AI model you can run in a terminal, with one command. If one is unavailable, it tries the next in the order you chose, and every answer and attempt is saved for review. Install it and start using it, with no service to run or dependencies to install.

## What problems does it solve?

- **Every model works differently.** Invocation, output format and failure modes all differ, so each new model means another custom integration in your scripts.
- **One outage stops the work.** A rate limit, an exhausted quota or an expired login, and your script stalls.
- **You can't tell where a result came from.** You get an answer but not which service or model produced it, and when something fails you can't tell where.

## What changes after installation?

- **One way to call every model.** Submit tasks as the same JSON request; switching models means changing configuration, not scripts. An existing command-line tool connects with a few lines of configuration and no code.
- **If one is unavailable, it tries the next, so work continues.** You choose the order; when you interrupt a run, the whole chain stops instead of trying more.
- **Every run leaves a record.** The task, the answer, each attempt and checksums are saved in one directory, so you can later tell who answered, with which model, and how anything failed.
- **Every result is a draft.** Each result carries `accepted: false`: producing an answer does not approve it. You or the caller check it first.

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

## Related projects

- [aiw](https://github.com/Jerryx333/aiw): lets an AI coding assistant's main session hand off routine work such as reading code, running commands and drafting to other models; it uses agent-use to connect more models.

## Questions you may have

**Is it safe?** agent-use never reads or stores account credentials; each CLI handles its own login. But a registry is local executable code: anyone who can change it can make it run any command, and it is not a sandbox. Review adapters and commands before connecting them. See the [trust model](docs/guide.md#trust-model).

**Does it cost money?** Calls use the account and quota of the CLI you connect. agent-use itself is free and does not look up prices.

**Do I need to write code?** Wrapping an existing command-line tool takes a few lines of configuration. You only [write an adapter](docs/guide.md#write-your-own-adapter) for special needs.

**Where are tasks and answers stored?** As plain text in the output directory on your machine. Keep passwords and keys out of tasks.

**Windows?** Native Windows is not supported. You need a POSIX system such as Linux or macOS, and Python 3.11+.

## Five-minute start

You need Python 3.11+, Git and Bash. These examples run offline without a model account.

```bash
git clone https://github.com/Jerryx333/agent-use.git
cd agent-use
python3 -B scripts/agent_use.py list --config config/dispatcher.json
```

`list` shows the built-in demo providers `echo`, `fail-demo` and `upper`. Run a task through `echo`, which returns the task with an `echo: ` prefix rather than calling a model:

```bash
printf '%s' '{"version":1,"task":"hello","providers":["echo"],"output":"runs/hello","expect_exact":"echo: hello"}' | python3 -B scripts/agent_use.py run --config config/dispatcher.json
cat runs/hello/response.txt
```

The result includes `"state": "staged_for_review"` and `"accepted": false`. Now try automatic fallback: `fail-demo` fails on purpose, then `echo` takes over.

```bash
printf '%s' '{"version":1,"task":"hello","profile":"fallback-demo","expect_exact":"echo: hello"}' | python3 -B scripts/agent_use.py run --config config/dispatcher.json
```

## Bundled adapters

Run `bash scripts/install.sh` in this checkout to install the skill and link the bundled registry. The installer preserves existing registries. Install and authenticate the CLI you want to use. Calls use your account and its quota, and you pay any charges.

| Provider | CLI to install | Sign in |
| --- | --- | --- |
| `codex` | [Codex CLI](https://developers.openai.com/codex/cli) | `codex login` |
| `claude` | [Claude Code](https://code.claude.com/docs/en/setup) | Start `claude`, then `/login` |
| `opencode` | [OpenCode](https://opencode.ai/docs/) | Free Zen models can run without login |
| `opencode-acp` | [OpenCode](https://opencode.ai/docs/acp/) | Bundled free Zen route can run without login |
| `pi` | [Pi coding agent](https://github.com/badlogic/pi-mono/tree/main/packages/coding-agent) | Start `pi`, then `/login` for your provider |
| `omp` | [Oh My Pi](https://github.com/can1357/oh-my-pi) | Start `omp`, then `/login` for your provider |
| `workbuddy` | [CodeBuddy Code](https://www.workbuddy.ai/docs/cli/installation) (`@tencent-ai/codebuddy-code`) | See the login steps below, or set the edition’s `CODEBUDDY_API_KEY` |
| `workbuddy-cn` | [CodeBuddy Code](https://www.workbuddy.cn/docs/cli/installation) (`@tencent-ai/codebuddy-code`) | See the login steps below, or set the edition’s `CODEBUDDY_API_KEY` |
| `qoder` | [Qoder CLI](https://docs.qoder.com/cli/authentication) (`qodercli`) | Start `qodercli`, then `/login`, or set `QODER_PERSONAL_ACCESS_TOKEN` |

The adapter sets `CODEBUDDY_INTERNET_ENVIRONMENT` to `public` for the international edition and `internal` for the China edition. Set `WORKBUDDY_HOME` and `WORKBUDDY_CN_HOME` to absolute paths when overriding HOME.

The international edition uses your normal HOME. Start `CODEBUDDY_INTERNET_ENVIRONMENT=public codebuddy`, then enter `/login`. If you set `WORKBUDDY_HOME`, use that directory as `HOME` when signing in.

The China edition uses a separate HOME. Run the following command, then enter `/login`. If you set `WORKBUDDY_CN_HOME`, create that directory and use the same `HOME` when signing in.

```bash
mkdir -p ~/.local/share/agent-use/workbuddy-cn-home && HOME=~/.local/share/agent-use/workbuddy-cn-home CODEBUDDY_INTERNET_ENVIRONMENT=internal codebuddy
```

Daytime testing of a free China account found only `hy4-preview` available, and the service may reject `hy3` with `model_not_allowed`. The bundled route separately gates `hy4-preview` to 23:00–08:00 Shanghai time by default. The service's exact eligibility hours are unverified.

The default order is Codex → Claude → OpenCode. Select an individual route with its `*-only` profile. Pi, OMP and Qoder use their CLI model defaults when omitted. See [the usage guide](docs/guide.md#bundled-adapters) for options, including the China WorkBuddy time gate.

```bash
printf '%s' '{"version":1,"task":"Summarize the benefits of offline tests","profile":"codex-only"}' |
  python3 -B scripts/agent_use.py run --config config/dispatcher.json
```

### Antigravity

Install the official Antigravity CLI (`agy`), launch it and sign in, then select `antigravity-only`. If `agy` is outside your PATH, set `ANTIGRAVITY_CLI_PATH` to the executable.

The default model is `gemini-4-hydrogen-low` with a 300-second attempt timeout.

Use this adapter for text generation only. agy's built-in tools cannot be fully disabled. If the adapter detects a tool or subagent event, it immediately stops the process and discards the output. Keep sensitive tasks away from this adapter.

## Connect your own command-line tool

Any command-line tool that reads a task from standard input and writes the answer to standard output can connect through [cli_adapter.py](examples/cli_adapter.py). This registry treats `tr a-z A-Z` as a "model" that turns `hello` into `HELLO`:

```bash
mkdir -p runs
cat > runs/dispatcher.json <<'JSON'
{
  "version": 1,
  "default_profile": "local",
  "providers": {
    "my-cli": {
      "command": [
        "{python}", "-B", "{repo}/examples/cli_adapter.py",
        "--", "tr", "a-z", "A-Z"
      ],
      "default_model": "local-demo",
      "timeout": 60,
      "tool_policy": "unknown"
    }
  },
  "profiles": {
    "local": ["my-cli"]
  }
}
JSON
printf '%s' '{"version":1,"task":"hello","profile":"local","expect_exact":"HELLO"}' | python3 -B scripts/agent_use.py run --config runs/dispatcher.json
```

`tool_policy` accepts `disabled`, `guarded`, `unknown`, or `workspace`. Workspace adapters hard-disable tools by default (`access=none`). Opt in with `workdir` + `access=ro` (read tools only) or `access=rw` (all built-in tools, confirmations bypassed); only `workspace` routes qualify. See [workspace access](docs/guide.md#workspace-access).

For your own tool, replace `tr`, `a-z` and `A-Z` with its program and arguments, and `default_model` with the model name. Where registries live and how the wrapper passes arguments: see the [guide](docs/guide.md#cli-integration-details).

## Common commands

Run them from the repository root. Without `--config`, the registry is chosen by the [lookup order](docs/guide.md#where-registries-live).

| Command | Purpose and example |
| --- | --- |
| `list` | List providers and profiles: `python3 -B scripts/agent_use.py list` |
| `validate` | Check the registry and request without starting commands: `printf '%s' '{"version":1,"task":"hello","profile":"local"}' \| python3 -B scripts/agent_use.py validate --config runs/dispatcher.json` |
| `run` | Run a task, falling back in order: `printf '%s' '{"version":1,"task":"hello","profile":"local"}' \| python3 -B scripts/agent_use.py run --config runs/dispatcher.json` |

## More documentation

- [Usage guide](docs/guide.md): run artifacts, where registries live, integration details, writing adapters, private adapters, trust model.
- [Dispatcher protocol](docs/DISPATCHER.md): request and result fields, failure and fallback, reason codes.
- [Adapter guide](docs/ADAPTERS.md): adapter input and output, process and credential safety, testing.

## Contributing

Run the offline tests and shell checks from the repository root: `bash scripts/test.sh`. Modules run in parallel with `max(1, CPUs // 4)` workers by default; `-j N` is capped at `max(1, CPUs // 2)`. The runner attempts to lower priority to nice 10; `--durations` shows the slowest 10 cases. All cases are lightweight and offline; there is no heavy-test switch. Submit changes through PRs. Provider-specific code lives in the bundled adapter directory. See [CONTRIBUTING.md](CONTRIBUTING.md). License: [Apache-2.0](LICENSE).
