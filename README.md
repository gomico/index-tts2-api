# IndexTTS 2.5 API

IndexTTS 2.5 的轻量本地 FastAPI 包装层，供 AstrBot 插件或其他客户端调用。服务采用单模型、单线程严格串行推理，直接返回 WAV，不负责安装 IndexTTS、下载模型或修复 CUDA/PyTorch 环境。

## 前置条件

- IndexTTS 2.5 项目已按官方方式安装，WebUI 能正常完成语音合成。
- 模型和参考音频已经放在 IndexTTS 主项目中。
- 已安装 `uv`。

本仓库不是独立的 IndexTTS 运行环境。使用前必须把下列文件复制到已经配置完成、能够正常启动 WebUI 并完成语音合成的 IndexTTS 2.5 项目根目录：

```text
index-tts/
├── api_server.py       # 从本仓库复制
├── run_api.ps1         # Windows，可选
├── run_api.sh          # Linux，可选
├── run_api.bat         # Windows(双击)，可选
├── run.bat             # Windows(双击)，可选
├── install.ps1         # Windows 一键安装，可选
├── install.sh          # Linux 一键安装，可选
├── install.bat         # Windows 一键安装(双击)，可选
└── prompts/            # 示例参考音频，可选
    ├── README.md       # 示例音频的权利说明
    ├── voices/
    │   └── subaru.wav
    └── emotions/
        └── subaru_happy.wav
```

不要在本仓库中另建一套模型环境。API 必须与已验证可用的 IndexTTS WebUI 共用同一个项目目录和 `uv` 环境。

IndexTTS 项目的 `pyproject.toml` 还需要包含 API 可选依赖：

```toml
[project.optional-dependencies]
api = [
  "fastapi>=0.116,<1",
  "uvicorn>=0.35,<1",
]
```

修改 `pyproject.toml` 后，在 IndexTTS 根目录更新锁文件并安装 API 依赖：

```powershell
uv lock
uv sync --extra api
```

`uv lock` 只更新 `uv.lock`，不会把依赖安装到项目环境中；实际安装 FastAPI 和 Uvicorn 必须执行 `uv sync --extra api`。

也可以让 `uv` 自动写入可选依赖并完成安装：

```powershell
uv add --optional api "fastapi>=0.116,<1" "uvicorn>=0.35,<1"
uv sync --extra api
```

### 一键安装脚本

同样在 IndexTTS 项目根目录（已复制本仓库的 `install.*` 之后）运行，脚本会自动检查/安装 `uv`、写入 API 可选依赖、执行 `uv lock` 与 `uv sync --extra api`，然后提示用启动脚本开始：

- Windows 双击：`install.bat`
- Windows PowerShell：`.\install.ps1`
- Linux / POSIX shell：`./install.sh`

`install.ps1` / `install.sh` 会先检查 `pyproject.toml` 是否存在（确保在配置好的 IndexTTS 项目中运行），并拒绝在存在 `uv.toml` 时继续——本地索引配置可能覆盖官方 PyPI 镜像（astral-sh/uv#15741）。若 `uv` 缺失，脚本会从 astral.sh 自动安装。

完成上述配置和安装后，即可在 IndexTTS 项目根目录使用下面的启动脚本。

## 启动

Windows 双击（`run_api.bat` / `run.bat`）或 PowerShell：

```powershell
.\run_api.ps1 --model-dir checkpoints --reference-dir prompts
```

Linux / POSIX shell：

```sh
./run_api.sh --model-dir checkpoints --reference-dir prompts
```

两个启动脚本都会切换到自身所在目录，因此它们必须与 `api_server.py` 一起放在 IndexTTS 项目根目录。默认监听 `127.0.0.1:8000`，相对的模型和参考音频目录以该目录为基准。

`run_api.ps1` 和 `run_api.sh` 不维护自己的参数默认值，会将收到的全部选项原样传递给 `api_server.py`。两者支持相同的选项：

| 选项 | 默认值 | 说明 |
| --- | --- | --- |
| `--model-dir PATH` | `./checkpoints` | IndexTTS 模型和配置目录。 |
| `--reference-dir PATH` | `./prompts` | 音色及情感参考音频的根目录。 |
| `--host HOST` | `127.0.0.1` | 监听地址；局域网访问可使用 `0.0.0.0`。 |
| `--port PORT` | `8000` | 监听端口，范围为 `1-65535`。 |
| `--device DEVICE` | 自动选择 | 传递给 IndexTTS，例如 `cuda:0`、`cpu` 或 `xpu`。 |
| `--bf16` / `--no-bf16` | 关闭 | 启用或关闭 BF16 推理。 |
| `--deepspeed` / `--no-deepspeed` | 关闭 | 启用或关闭 DeepSpeed。 |
| `--cuda-kernel` / `--no-cuda-kernel` | 关闭 | 启用或关闭 CUDA kernel 加速。 |
| `--accel` / `--no-accel` | 关闭 | 启用或关闭 IndexTTS GPT 加速引擎。 |
| `--torch-compile` / `--no-torch-compile` | 关闭 | 启用或关闭 `torch.compile`。 |
| `--max-text-length N` | `500` | 单次请求允许的最大字符数。 |
| `--max-pending N` | `4` | 最大在途请求数，包括正在推理和等待的请求。 |
| `--queue-wait-timeout SECONDS` | `30` | 等待执行槽的最长秒数；超时返回 `429`。 |
| `--interval-silence-ms N` | `200` | 传递给 IndexTTS 的分段静音毫秒数。 |
| `--max-text-tokens-per-segment N` | `120` | 每个文本分段的最大 token 数。 |
| `--api-key-env NAME` | 不启用认证 | 从指定环境变量读取 API 密钥；参数值是变量名，不是密钥。 |
| `--verbose` / `--no-verbose` | 关闭 | 启用或关闭详细日志及 IndexTTS 推理输出。 |
| `-h` / `--help` | — | 显示命令行帮助并退出。 |

设备和加速选项会直接传给 IndexTTS，不会在不兼容时自动降级。使用前应先确认相同配置能够在当前 WebUI 环境中正常推理。

远程或局域网监听时建议先设置密钥：

```powershell
$env:INDEXTTS_API_KEY = "replace-with-a-strong-secret"
.\run_api.ps1 --host 0.0.0.0 --api-key-env INDEXTTS_API_KEY
```

## API

### `GET /health`

返回模型就绪状态、设备、精度、忙碌状态和排队深度；`api_version` 为 `1.1.0`。

### `POST /v1/tts`

```json
{
  "text": "今天真是太开心了！",
  "speaker_audio": "voices/subaru.wav",
  "emotion_audio": "emotions/subaru_happy.wav",
  "emotion_weight": 0.8,
  "language": "ZH",
  "duration_factor": 1.0
}
```

`speaker_audio` 必须是相对于 `--reference-dir` 的 WAV 路径；提供 `emotion_audio` 时，它也必须是该目录下的 WAV 路径。省略 `emotion_audio` 时，IndexTTS 使用音色参考音频作为默认情感参考。成功响应为 `audio/wav`。

也可以使用 IndexTTS WebUI 兼容的 8 维情感向量控制：

```json
{
  "text": "今天真是太开心了！",
  "speaker_audio": "voices/subaru.wav",
  "emotion_vector": [0.8, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
  "emotion_weight": 1.0,
  "language": "ZH",
  "duration_factor": 1.0
}
```

向量顺序为：喜、怒、哀、惧、厌恶、低落、惊喜、平静；必须恰好包含 8 个有限数字，且每个值在 `0.0–1.0`。API 会先乘以 `[0.9375, 0.875, 1.0, 1.0, 0.9375, 0.9375, 0.6875, 0.5625]`，再将总和限制为 `0.8`，之后传给 IndexTTS；`emotion_weight` 仍控制情感强度。向量与 `emotion_audio` 同时出现时，向量优先，情感音频路径不会被解析。

当前不加载 QwenEmotion，不支持基于情感文本的控制、随机采样开关或其他任意 IndexTTS 推理参数。

配置密钥时可使用：

```http
Authorization: Bearer <key>
```

错误统一返回：

```json
{
  "error": {
    "code": "reference_not_found",
    "message": "Reference audio does not exist.",
    "request_id": "..."
  }
}
```

## 无模型测试

将 `tests/test_api_server.py` 复制到 IndexTTS 项目的 `tests/` 中，然后在 IndexTTS 根目录安装测试 extra 并运行。`test` extra 提供 pytest；API 运行本身只需要 `api` extra。

```sh
uv sync --extra api --extra test
uv run --extra api --extra test python -m pytest tests/test_api_server.py -q
```

测试使用假模型，不会加载权重或占用 GPU。真实冒烟测试应在已经能运行 IndexTTS WebUI 的环境中执行。

## 设计限制

- 单进程、单模型实例、严格串行推理。
- 不支持文件上传、流式返回、模型切换、基于情感文本的控制或分布式推理；API 不加载 QwenEmotion。
- 客户端取消请求后，已经开始的线程推理仍会继续，并在真正结束前占用执行槽。
- API 不会自动降级设备配置，也不会安装或下载模型依赖。

## 许可证与第三方内容

本仓库自行编写的 API 包装层、启动脚本、测试和文档采用 [MIT License](LICENSE)，Copyright (c) 2026 gomico。

MIT 许可证不覆盖 IndexTTS 源码、模型权重、检查点、模型输出或衍生作品。使用 IndexTTS 时还必须单独遵守其 [bilibili Model Use License Agreement](https://github.com/index-tts/index-tts/blob/main/LICENSE)。详细边界见 [NOTICE.md](NOTICE.md)。

`prompts/` 中的 WAV 是可选示例资产，不包含在 MIT 授权范围内，也不随本仓库授予额外的再分发许可。使用或公开分发前请确认自己拥有相应权利；也可替换为自己录制或已获授权的音频。详见 [prompts/README.md](prompts/README.md)。
