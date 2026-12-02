# agent-use

[English](README.md) | [中文](README.zh-CN.md)

用一条命令把任务交给任何能在终端里跑的 AI 模型：某家不可用时按你排好的顺序换下一家，每次的回答和过程都留档待审。装上就能用，不用起服务、不装依赖。

## 解决什么问题

- **每家用法都不一样。** 调用方式、输出格式、出错方式各不相同，脚本里每接一家就得单独写一套。
- **一家挂了活就停。** 限流、额度用完、登录过期，脚本跟着卡住。
- **结果说不清来路。** 拿到一段回答，不知道是哪家、哪个模型给的；失败了也不知道卡在哪一步。

## 装上之后有什么不同

- **一种调用方式接所有家。** 任务用同一个 JSON 请求提交，换模型只改配置，不改脚本。现成的命令行工具加几行配置就能接进来，不用写代码。
- **某家不可用时自动换下一家，活不会卡住。** 顺序由你排；你主动中断时整条停下，不会接着乱试。
- **每次都留底。** 任务原文、回答、每次尝试的记录和校验哈希存在同一个目录里，事后能查清是谁、用什么模型、怎么失败的。
- **结果一律当待审稿。** 每个结果都标着 `accepted: false`：生成出来不等于通过，由你或调用方核对后才算数。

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

## 相关项目

- [aiw](https://github.com/Jerryx333/aiw)：让 AI 编程助手的主会话把读代码、跑命令、起草这类体力活派给别的模型，它用 agent-use 接入更多模型。

## 你可能会担心的

**安全吗？** agent-use 不读取、不保存账号凭据，登录交给各家 CLI 自己。但注册表等于本机可执行代码：谁能改注册表，谁就能让它执行任意命令；它也不是沙箱。接入前先看一眼适配器和命令。细节见[安全模型](docs/guide.zh-CN.md#安全模型)。

**会不会花钱？** 用的是你接入的那家 CLI 自己的账号和额度；agent-use 本身不收费，也不查价。

**要写代码吗？** 包装现成的命令行工具只要几行配置；有特殊需求时才需要[自己写适配器](docs/guide.zh-CN.md#编写自己的适配器)。

**任务和回答存在哪？** 以明文存在本机的输出目录里。密码、密钥别写进任务。

**支持 Windows 吗？** 不支持原生 Windows。需要 Linux、macOS 等 POSIX 系统和 Python 3.11+。

## 5 分钟上手

需要 Python 3.11+、Git 和 Bash。下面的示例离线运行，不需要模型账号。

```bash
git clone https://github.com/Jerryx333/agent-use.git
cd agent-use
python3 -B scripts/agent_use.py list --config config/dispatcher.json
```

`list` 会列出内置的 `echo`、`fail-demo`、`upper` 三个演示提供方。先用 `echo` 跑一单，它在任务前加 `echo: ` 原样返回，不调用模型：

```bash
printf '%s' '{"version":1,"task":"hello","providers":["echo"],"output":"runs/hello","expect_exact":"echo: hello"}' | python3 -B scripts/agent_use.py run --config config/dispatcher.json
cat runs/hello/response.txt
```

结果里有 `"state": "staged_for_review"` 和 `"accepted": false`。再体验自动换下一家：`fail-demo` 故意失败，随后 `echo` 接手。

```bash
printf '%s' '{"version":1,"task":"hello","profile":"fallback-demo","expect_exact":"echo: hello"}' | python3 -B scripts/agent_use.py run --config config/dispatcher.json
```

## 内置接入件

在本仓库运行 `bash scripts/install.sh` 即可安装 skill 和注册表链接。安装保留已有注册表。按下表自行安装 CLI 并登录。所有调用使用你自己的账号，费用和额度由该账号承担。

| Provider | 安装的 CLI | 登录 |
| --- | --- | --- |
| `codex` | [Codex CLI](https://developers.openai.com/codex/cli) | `codex login` |
| `claude` | [Claude Code](https://code.claude.com/docs/en/setup) | 启动 `claude` 后执行 `/login` |
| `opencode` | [OpenCode](https://opencode.ai/docs/) | Zen 免费模型可免登录 |
| `opencode-acp` | [OpenCode](https://opencode.ai/docs/acp/) | 内置 Zen 免费路由可免登录 |
| `pi` | [Pi coding agent](https://github.com/badlogic/pi-mono/tree/main/packages/coding-agent) | 启动 `pi` 后用 `/login` 登录所选模型服务 |
| `omp` | [Oh My Pi](https://github.com/can1357/oh-my-pi) | 启动 `omp` 后用 `/login` 登录所选模型服务 |
| `workbuddy` | [CodeBuddy Code](https://www.workbuddy.ai/docs/cli/installation) (`@tencent-ai/codebuddy-code`) | 见下方登录步骤，或设置本版本的 `CODEBUDDY_API_KEY` |
| `workbuddy-cn` | [CodeBuddy Code](https://www.workbuddy.cn/docs/cli/installation) (`@tencent-ai/codebuddy-code`) | 见下方登录步骤，或设置本版本的 `CODEBUDDY_API_KEY` |
| `qoder` | [Qoder CLI](https://docs.qoder.com/cli/authentication) (`qodercli`) | 启动 `qodercli` 后执行 `/login`，或设置 `QODER_PERSONAL_ACCESS_TOKEN` |

接入件会将国际版的 `CODEBUDDY_INTERNET_ENVIRONMENT` 设为 `public`，国内版设为 `internal`。覆盖 HOME 时，`WORKBUDDY_HOME` 和 `WORKBUDDY_CN_HOME` 必须填写绝对路径。

国际版使用真实 HOME。用 `CODEBUDDY_INTERNET_ENVIRONMENT=public codebuddy` 启动，然后输入 `/login`。如果设置了 `WORKBUDDY_HOME`，登录时也要将 `HOME` 指向该目录。

国内版使用独立 HOME。运行以下命令，然后输入 `/login`。如果设置了 `WORKBUDDY_CN_HOME`，请创建该目录并在登录时使用相同的 `HOME`。

```bash
mkdir -p ~/.local/share/agent-use/workbuddy-cn-home && HOME=~/.local/share/agent-use/workbuddy-cn-home CODEBUDDY_INTERNET_ENVIRONMENT=internal codebuddy
```

国内版免费账号实测在白天只能用 `hy4-preview`，`hy3` 可能返回 `model_not_allowed`。内置路由另外用上海时间 23:00–08:00 的默认窗口限制 `hy4-preview`。服务端实际时段边界未核实。

默认顺序为 Codex → Claude → OpenCode。用 `*-only` profile 选择单个接入件。Pi、OMP 和 Qoder 省略模型时使用各自 CLI 默认值。国内 WorkBuddy 的时段闸门及其他选项见[使用指南](docs/guide.zh-CN.md#内置接入件)。

```bash
printf '%s' '{"version":1,"task":"Summarize the benefits of offline tests","profile":"codex-only"}' |
  python3 -B scripts/agent_use.py run --config config/dispatcher.json
```

### Antigravity

先安装官方 Antigravity CLI（`agy`），启动并登录，再选择 `antigravity-only`。如果 `agy` 不在 PATH 中，可用 `ANTIGRAVITY_CLI_PATH` 指定可执行文件。

默认模型为 `gemini-4-hydrogen-low`，单次尝试超时为 300 秒。

这个接入件只用于生成文本。agy 的内置工具无法硬关闭。接入件检测到工具或子代理事件时会立即终止进程并作废产物。敏感任务请避免使用此接入件。

## 接入自己的命令行工具

任何「从标准输入读任务、往标准输出写回答」的命令行工具，都能用 [cli_adapter.py](examples/cli_adapter.py) 直接接入。下面这份注册表把 `tr a-z A-Z` 当成一个「模型」，把 `hello` 变成 `HELLO`：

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

`tool_policy` 可取 `disabled`、`guarded`、`unknown`、`workspace`。workspace 适配器默认硬禁工具（`access=none`）；传 `workdir` 和 `access=ro` 可只开读类工具，`access=rw` 开全部内置工具并跳过确认，仅 `workspace` 路由可用。详见 [workspace 访问](docs/guide.zh-CN.md#workspace-工具访问)。

接你自己的工具时，把 `tr`、`a-z`、`A-Z` 换成它的程序名和参数，把 `default_model` 换成模型名。注册表放哪、包装器怎么传参，见[使用指南](docs/guide.zh-CN.md#接入命令行工具的细节)。

## 常用命令

都在仓库根目录运行；`--config` 省略时按[注册表查找顺序](docs/guide.zh-CN.md#注册表放在哪)自动选。

| 命令 | 用途与示例 |
| --- | --- |
| `list` | 列出提供方和配置组合：`python3 -B scripts/agent_use.py list` |
| `validate` | 只检查注册表和请求，不启动命令：`printf '%s' '{"version":1,"task":"hello","profile":"local"}' \| python3 -B scripts/agent_use.py validate --config runs/dispatcher.json` |
| `run` | 执行一单，失败按顺序换下一家：`printf '%s' '{"version":1,"task":"hello","profile":"local"}' \| python3 -B scripts/agent_use.py run --config runs/dispatcher.json` |

## 更多文档

- [使用指南](docs/guide.zh-CN.md)：运行产物、注册表放在哪、接入细节、编写适配器、私有适配器、安全模型。
- [调度协议](docs/DISPATCHER.md)（英文）：请求和结果字段、失败与回退、reason codes。
- [适配器指南](docs/ADAPTERS.md)（英文）：适配器输入输出、进程与凭据安全、测试方法。

## 参与贡献

在仓库根目录运行离线测试和 shell 检查：`bash scripts/test.sh`。默认按测试模块并发，进程数为 `max(1, CPU 核数 // 4)`，`-j N` 可调且上限为 `max(1, CPU 核数 // 2)`；入口自动尝试降到 nice 10，`--durations` 显示最慢的 10 个用例。所有用例均为轻量离线测试，没有重用例开关。改动走 PR；具体接入逻辑放在本仓库的适配器目录，详见 [CONTRIBUTING.md](CONTRIBUTING.md)。许可证：[Apache-2.0](LICENSE)。
