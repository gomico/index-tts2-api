# Repository Guidelines

## Project Structure & Module Organization

`api_server.py` contains the FastAPI application, CLI parsing, model lifecycle, authentication, reference-path validation, and serialized inference queue. `run_api.ps1` and `run_api.sh` are thin launchers that forward arguments unchanged. `tests/test_api_server.py` contains model-free API tests. `prompts/` provides optional Subaru voice and emotion reference WAV examples.

This repository is an overlay, not a standalone IndexTTS installation. Runtime files are copied into an existing IndexTTS 2.5 project whose WebUI and model environment already work. Do not add model weights, CUDA setup, or duplicate IndexTTS dependencies here.

Repository code is MIT-licensed. IndexTTS and example audio have separate terms documented in `NOTICE.md` and `prompts/README.md`; never represent them as MIT-licensed assets.

## Build, Test, and Development Commands

Run commands from the target IndexTTS project after copying the API files and `tests/test_api_server.py`:

- `uv sync --extra api` installs FastAPI and Uvicorn in the existing environment.
- `uv sync --extra api --extra test` also installs the test dependency (`pytest`).
- `uv run --extra api --extra test python -m pytest tests/test_api_server.py -q` runs model-free tests.
- `uv run --extra api --extra test python -m py_compile api_server.py tests/test_api_server.py` checks syntax.
- `.\run_api.ps1 --reference-dir prompts` starts on Windows.
- `./run_api.sh --reference-dir prompts` starts on POSIX systems.

Do not run real inference in automated tests. Use an injected fake via `create_app(settings, model_factory=...)`.

## Coding Style & Naming Conventions

Use Python 3.10+ syntax, four-space indentation, type hints, and `snake_case` names. Keep imports side-effect free: importing `api_server` must not parse arguments or load models. Use `Settings` for server configuration and the unified `ApiError` response shape for handled failures. Shell launchers must remain minimal and preserve argument quoting.

## Testing Guidelines

Use `pytest`; name tests `test_<behavior>`. Cover validation, authentication, path traversal, WAV handling, strict serialization, queue limits, cancellation, cleanup, and lifespan behavior. Tests must not depend on checkpoints, GPUs, network access, or absolute local paths.

## Commit & Pull Request Guidelines

Follow the existing Conventional Commit style, for example `feat: add reference audio` or `docs: clarify installation`. Keep commits focused. PRs should explain behavior changes, list validation commands, and call out any API or launcher compatibility impact.

## Security & Configuration Tips

Never expose absolute server paths, stack traces, or API keys. Keep reference paths relative to `--reference-dir`. LAN binding without `--api-key-env` is allowed but unsafe and must continue to emit a warning.
