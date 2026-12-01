# agent-use 使用指南

先看 [README](../README.zh-CN.md) 了解它解决什么问题；本文讲运行产物、注册表、接入细节、适配器和安全模型。

## 几个名词

- **provider（提供方）**：一个有名字的执行目标。
- **adapter（适配器）**：把目标接入 agent-use 的程序。
- **registry（注册表）**：列出提供方及其运行方式的 JSON 配置。
- **profile（配置组合）**：一组按尝试顺序排列的提供方。

## 内置接入件

在当前仓库运行 `bash scripts/install.sh`，再运行 `python3 -B scripts/agent_use.py list` 查看可选路由。已有注册表会保留，仍可通过 `--config config/dispatcher.json` 显式使用内置注册表。各 CLI 的安装和登录方式见 [README](../README.zh-CN.md#内置接入件)。

Pi 与 OMP 支持 `none`、`ro`、`rw`，并允许覆盖 `effort`，任务通过 stdin 传入。WorkBuddy 和 Qoder 仅支持 `none`，使用空临时目录、关闭工具和 hooks、空 MCP 和无会话持久化。隔离策略由 CLI 实施。WorkBuddy 国内版仅接受 `hy4-preview` 和 `hy3`，且 `effort` 必须为 `high`。其中 `hy4-preview` 要求整个剩余超时预算加 60 秒都落在 `free_timezone`（默认 `Asia/Shanghai`）的 `free_windows`（默认 `23:00-08:00`，支持逗号分隔）。可用带时区的 ISO 时间设置 `free_until`；空字符串表示不设截止日。窗口外可以跳到配置的 `hy3`。各版本的 `fallback_models` 限于各自模型池，仅在明确额度耗尽时按序轮换，单纯的 HTTP 429 限流会结束该路由。免费资格和当前模型可用性未核实，费用由用户账号承担。

接入件会将国际版的 `CODEBUDDY_INTERNET_ENVIRONMENT` 设为 `public`，国内版设为 `internal`。覆盖 HOME 时，`WORKBUDDY_HOME` 和 `WORKBUDDY_CN_HOME` 必须填写绝对路径。

国际版使用真实 HOME。用 `CODEBUDDY_INTERNET_ENVIRONMENT=public codebuddy` 启动，然后输入 `/login`。如果设置了 `WORKBUDDY_HOME`，登录时也要将 `HOME` 指向该目录。

国内版使用独立 HOME。运行以下命令，然后输入 `/login`。如果设置了 `WORKBUDDY_CN_HOME`，请创建该目录并在登录时使用相同的 `HOME`。

```bash
mkdir -p ~/.local/share/agent-use/workbuddy-cn-home && HOME=~/.local/share/agent-use/workbuddy-cn-home CODEBUDDY_INTERNET_ENVIRONMENT=internal codebuddy
```

### 允许收费模型

内置供应商的 `options.allow_paid` 默认是 `false`，保留既有的免费模型限制。原本跟随
CLI 账号设置的接入件继续按该设置调用。模型权限和计费由上游账号决定，打开开关后产生
的费用由用户账号承担。

要长期启用，在注册表对应供应商现有的 `options` 对象中加入 `"allow_paid": true`。
要单次覆盖，在请求中使用供应商路由对象。

```json
{"version": 1, "task": "起草摘要", "providers": [{"provider": "opencode", "model": "example/paid-model", "options": {"allow_paid": true}}]}
```

示例中的模型名仅用于说明格式。实际填写 CLI 和账号支持的模型。注册表设为
`true` 时，本次请求可设为 `false`。

使用 OpenCode 收费模型前，请运行 `opencode auth login`，或在 OpenCode 中配置好提供商。收费路由使用你的 OpenCode 数据目录，免费路由继续使用独立数据目录。

打开开关后，OpenCode CLI 接受不带 `-free` 后缀的模型名。WorkBuddy 接受本地候选池之外的模型，国内版仍校验免费时段配置的格式，但跳过时段和到期判断。ACP 仍以引擎公布的模型列表为准。上游付费错误仍会作为失败报告。

国内版免费账号实测在白天只能用 `hy4-preview`，`hy3` 可能返回 `model_not_allowed`。内置路由另外用上海时间 23:00–08:00 的默认窗口限制 `hy4-preview`。服务端实际时段边界未核实。

### ACP 工作区

显式选择 `opencode-acp-only`。只读模式只批准 `allow_once`，同时核验 `locations` 和 `rawInput` 中的路径。读写模式可以以当前用户身份执行任意命令。外部插件隔离未核实。RPC 错误例如 `-32000` 和 `-32602` 会按适配器协议归类。

### 接入件原因码

| 原因 | 含义 |
| --- | --- |
| `adapter_io_failed` | 适配器 I/O 或进程清理失败。 |
| `cli_not_found` | 配置的 CLI 可执行文件缺失。 |
| `cli_unavailable` | CLI 因其他系统原因无法启动。 |
| `credential_missing` | CLI 需要登录或其他凭证。 |
| `empty_response` | CLI 未返回可用文本。 |
| `free_tier_rejected` | OpenCode 上游拒绝免费层访问。 |
| `free_window_invalid` | WorkBuddy 免费时段配置无效。 |
| `input_limit` | 输入或待发送的客户端消息超过大小上限。 |
| `interrupted` | 执行已取消或中断，调度器停止整条回退链。 |
| `invalid_access` | 适配器不支持请求的访问模式。 |
| `invalid_effort` | 适配器不支持请求的推理力度。 |
| `invalid_fallback_models` | 备选模型列表格式错误或包含不允许的模型。 |
| `invalid_model` | 请求的模型标识无效。 |
| `invalid_protocol` | 适配器回复封装、ACP 版本或 RPC 消息无效。 |
| `invalid_request` | 适配器拒绝了协议、任务或请求字段。 |
| `model_not_allowed` | 请求的模型不在允许列表中。 |
| `network_failed` | CLI 报告网络或上游连接错误。 |
| `output_limit` | 标准输出与标准错误合计超过 4 MiB，或 Codex 回复文件超过 4 MiB。 |
| `output_too_large` | 通用 CLI 包装器的标准输出或 ACP 输出超限。 |
| `outside_free_window` | WorkBuddy 剩余预算无法落在免费时段内。 |
| `payment_required` | 服务需要付款授权。 |
| `promotion_expired` | 配置的 WorkBuddy 优惠期已结束。 |
| `quota_exhausted` | 账号或服务额度已用完。 |
| `model_not_allowed` | 服务拒绝该账号类型使用所选模型时为非致命失败。 |
| `rate_limited` | 请求超过服务速率限制。 |
| `timeout` | 执行超时。 |
| `tool_use_rejected` | 拒绝工具调用后没有可用的最终回复。 |
| `unsupported_options` | 适配器收到不支持的选项。 |
| `upstream_failed` | CLI 或服务失败，无法进一步归类。 |

## 运行产物

当请求未指定模型、CLI 使用默认模型且未报告模型名时，`actual_model` 为 `null`，`metadata.model_source` 为 `cli_default`。

命令退出码为 0 时，进度写到 stderr，JSON 结果写到 stdout。下面是结果中的部分字段：

```json
{
  "state": "staged_for_review",
  "accepted": false,
  "selected_provider": "echo",
  "response": "echo: hello"
}
```

结果还包含 `run_directory`。查看保存的产物：

```bash
ls runs/hello
cat runs/hello/response.txt
cat runs/hello/status.json
```

| 产物 | 内容 |
| --- | --- |
| `task.txt` | 提交的任务 |
| `status.json` | 状态、选中的提供方、尝试记录和校验哈希 |
| `response.txt` | 成功时写入的回复草稿，本例为 `echo: hello` |
| `attempts/` | 各次尝试的工作目录，适配器可以在这里写文件 |

相同的成功请求在请求指纹和回复哈希仍匹配时可以复用目录。运行失败，或请求、产物、依赖、运行环境变化后，请使用新的输出目录。省略 `output` 时，会创建新的系统临时目录。

`fallback-demo` 配置组合中，`fail-demo` 会故意失败，随后 `echo` 成功；`attempts` 数组记录两次尝试。中断会停止整条链，详见[失败与回退语义](DISPATCHER.md#failure-and-fallback-semantics)。

## Workspace 工具访问

默认 `access: "none"` 表示调用方未提供工作区，workspace 适配器必须硬禁工具。Codex 属于 `guarded`，只读沙箱仍允许读取文件。需要保证工具禁用时，启用 `require_no_tools` 并选择兼容的配置组合。`tool_policy` 可取 `disabled`、`guarded`、`unknown`、`workspace`。只有声明为 `workspace` 的提供方可处理 `ro`/`rw`，其他路由被过滤，全部过滤后报错。

使用支持 workspace 的注册表时，可向 JSON 入口提交 `{"version":1,"task":"评审仓库","workdir":"./repo","access":"ro"}`，或执行 `python3 -B scripts/run_agent.py task.txt runs/review --workdir ./repo --access ro`。`workdir` 必须是已存在目录，并解析为绝对路径；`ro`/`rw` 时必填，`none` 时禁止传入。workspace 访问与 `require_no_tools` / `--require-no-tools` 冲突；`none` 时该约束接受 `disabled` 和 `workspace`。

`ro` 只允许读文件、搜索和列目录，禁止编辑和跑命令；`rw` 开放全部内置工具（含写文件、编辑和 Bash），跳过确认。适配器将 cwd 设为 `workdir`，一律不加载 MCP（严格 MCP 配置、空 setting sources），不套 `sandbox-exec`。结果仍为 `staged_for_review`，`response` 在 `ro` 时是评审结论，在 `rw` 时是改动说明。文件改动直接落在 `workdir`，由调用方 diff 验收。`status.json` 记录 `workdir`/`access`，两者也纳入请求指纹。详见[适配器要求](ADAPTERS.md#workspace-tool-modes)。

## 接入命令行工具的细节

README 中的 `tr` 示例，`list`、`validate`、`run` 三个命令的退出码都为 0：`list` 列出 `my-cli`，`validate` 返回 `"state": "valid"`，`run` 返回 `"response": "HELLO"` 和 `accepted: false`。校验只检查注册表和请求，不启动命令，也不检查程序是否可用、认证是否成功或实际运行行为。

接入模型时，把 `tr`、`a-z`、`A-Z` 换成已安装 CLI 的可执行程序和真实参数，把 `default_model` 换成模型标识。`--` 后的所有参数都属于目标 CLI。包装器把任务文本送入 stdin，把非空白的 UTF-8 stdout 作为回复，丢弃 stderr。每个参数中出现的 `{model}` 和 `{task_file}` 都会被替换，且只替换一遍（替换进去的内容不会再展开），因此接受文件输入的 CLI 可以拿到任务文件路径。不进行 shell 展开，也不会把 `options` 自动转成 CLI 参数。认证使用 CLI 自己的机制；需要额外环境变量时，在注册表的 `env_names` 或 `env_prefixes` 中声明。详见[CLI 接入指南](ADAPTERS.md#quick-integration-with-a-local-cli)。

`{python}` 是当前 Python 解释器，`{repo}` 是 agent-use 仓库根目录。

## 注册表放在哪

注册表可放在任意位置并通过 `--config` 指定，也可放到下面的用户配置路径。两个入口都按以下顺序选取一份注册表：

1. 显式 `--config PATH`。
2. 非空 `AGENT_USE_CONFIG`（展开 `~`）。
3. `${XDG_CONFIG_HOME:-~/.config}/agent-use/dispatcher.json`。
4. 仓库自带的 `config/dispatcher.json`。

仅采用非空且为绝对路径的 `XDG_CONFIG_HOME`，否则以 `~/.config` 为基目录。用户注册表不存在时使用仓库默认。选中的注册表缺失、不可读或无效就报错，不回退；用户位置的软链断开时也报错。`XDG_CONFIG_HOME` 仅控制配置查找，不加入子进程环境白名单。

`list` 输出的 `config_path` 是解析后的注册表路径。README 示例显式指定 `--config`，可以避免本机已有的注册表影响练习。

## 编写自己的适配器

包装 CLI 不够用时，从 [echo_adapter.py](../examples/echo_adapter.py) 开始。从 stdin 读取一个 JSON 请求，通过 `task_file` 读取 UTF-8 任务，向 stdout 只输出一个 JSON 对象。成功时退出码必须为 0，并返回 `protocol_version: 1`、`state: "staged_for_review"`、`accepted: false` 和非空白 `response`。失败时返回 `state: "failed"` 和机器可读的 `reason`。

在注册表中声明 argv 形式的 `command` 和 `default_model`，再把提供方加入配置组合。可覆盖的键在 `options` 中声明，额外环境变量权限在 `env_names` 或 `env_prefixes` 中声明。除了成功路径，还要测试失败、超时、中断和子进程清理。详见[编写适配器](ADAPTERS.md)、[调度器协议](DISPATCHER.md)及 [Reason codes](DISPATCHER.md#reason-codes)。

## 私有适配器

自定义适配器和注册表放在独立目录或私有仓库，例如 `~/my-adapters/`。这个私有 overlay 是单独选中的注册表，不会自动与内置注册表合并。通过 `--config`、`AGENT_USE_CONFIG` 或前述用户注册表路径选择它；用户位置也可以放软链。

在命令数组中，用 `["{python}", "-B", "{config_dir}/adapter.py"]` 引用私有适配器。`{config_dir}` 是注册表解析软链后的真实所在目录，`{python}` 和 `{repo}` 仍然可用。详见[协议中的私有适配器说明](DISPATCHER.md#private-adapters)。

## 安全模型

调度器不获取、保存或管理凭据，认证由适配器负责。任务、注册表选项、回复和诊断中不要放秘密。命令通过 argv 执行，不经过 shell。子进程环境使用白名单，额外权限由可信注册表声明。

把注册表和适配器当作本地可执行代码：能修改注册表，就能让它执行任意命令。适配器以当前用户的系统权限运行。这不是沙箱，运行前请审查代码和命令。`tool_policy` 是声明，不是系统级强制限制。

`accepted: false` 只标记草稿待审，不能阻止适配器产生副作用。任务和回复产物以本地明文保存。所有输出都需要人工或调用方复核。详见[信任边界](DISPATCHER.md#trust-boundaries)。

## 运行环境

- Python 3.11+；核心和内置适配器只用标准库。
- Linux、macOS 等 POSIX 系统。代码和测试依赖 POSIX 进程组及 `fcntl` 文件锁，不支持原生 Windows。
- 克隆仓库需要 Git；README 中的命令和测试使用 Bash，CLI 示例还需要标准工具 `tr`。
- 示例可以离线运行，无需模型账户。首次下载仓库需要网络；已有本地副本时跳过克隆步骤。

在仓库根目录运行 `bash scripts/test.sh` 执行离线测试和 shell 检查；加 `--durations` 显示最慢的 10 个用例。默认模块并发为 `max(1, CPU 核数 // 4)`，`-j N` 上限为 `max(1, CPU 核数 // 2)`。入口自动尝试降到 nice 10，并为每个模块隔离临时 HOME。没有重用例，也没有重用例开关。
