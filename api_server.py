"""Small, local-only HTTP wrapper for IndexTTS 2.5.

The module deliberately has no import-time model or command-line side effects so
that it can also be used by tests and embedded launchers.
"""

from __future__ import annotations

import argparse
import asyncio
import hmac
import ipaddress
import logging
import math
import os
import tempfile
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any, Callable, Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field, field_validator
from starlette.exceptions import HTTPException as StarletteHTTPException


LOG = logging.getLogger("indextts.api")
LANGUAGES = ("ZH", "EN", "JA", "AR", "ES")
EMOTION_VECTOR_BIAS = (0.9375, 0.875, 1.0, 1.0, 0.9375, 0.9375, 0.6875, 0.5625)


@dataclass(frozen=True)
class Settings:
    model_dir: Path = Path("./checkpoints")
    reference_dir: Path = Path("./prompts")
    host: str = "127.0.0.1"
    port: int = 8000
    device: str | None = None
    bf16: bool = False
    deepspeed: bool = False
    cuda_kernel: bool = False
    accel: bool = False
    torch_compile: bool = False
    max_text_length: int = 500
    max_pending: int = 4
    queue_wait_timeout: float = 30.0
    interval_silence_ms: int = 200
    max_text_tokens_per_segment: int = 120
    api_key_env: str | None = None
    verbose: bool = False

    @property
    def api_key(self) -> str | None:
        if not self.api_key_env:
            return None
        return os.environ.get(self.api_key_env) or None


class TTSRequest(BaseModel):
    text: str
    speaker_audio: str
    emotion_audio: str | None = None
    emotion_vector: list[float] | None = None
    emotion_weight: float = Field(default=1.0, ge=0.0, le=1.0)
    language: Literal["ZH", "EN", "JA", "AR", "ES"] = "ZH"
    duration_factor: float = Field(default=1.0, ge=0.5, le=2.0)

    @field_validator("text")
    @classmethod
    def non_empty_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("text must not be empty")
        return value

    @field_validator("emotion_vector", mode="before")
    @classmethod
    def valid_emotion_vector(cls, value: Any) -> list[float] | None:
        if value is None:
            return None
        if not isinstance(value, list) or len(value) != 8:
            raise ValueError("emotion_vector must contain exactly 8 numbers")
        normalized = []
        for item in value:
            if isinstance(item, bool) or not isinstance(item, (int, float)):
                raise ValueError("emotion_vector values must be finite numbers from 0 to 1")
            try:
                number = float(item)
            except (OverflowError, ValueError):
                raise ValueError("emotion_vector values must be finite numbers from 0 to 1") from None
            if not math.isfinite(number) or not 0.0 <= number <= 1.0:
                raise ValueError("emotion_vector values must be finite numbers from 0 to 1")
            normalized.append(number)
        return normalized


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        self.status_code = status_code
        self.code = code
        self.message = message


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", uuid.uuid4().hex)


def _error_response(request: Request, status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, "request_id": _request_id(request)}},
        headers={"X-Request-ID": _request_id(request)},
    )


def _resolve_reference(reference_dir: Path, requested: str) -> Path:
    """Resolve a user supplied reference without allowing junction/symlink escape."""
    windows_path = PureWindowsPath(requested)
    if (
        not requested
        or Path(requested).is_absolute()
        or windows_path.is_absolute()
        or bool(windows_path.drive)
        or requested.startswith(("/", "\\"))
        or ".." in requested.replace("\\", "/").split("/")
    ):
        raise ApiError(400, "invalid_reference", "Reference audio path is invalid.")

    if Path(requested).suffix.lower() != ".wav":
        raise ApiError(400, "invalid_reference", "Reference audio must be a WAV file.")
    try:
        root = reference_dir.resolve(strict=True)
        candidate = (root / requested).resolve(strict=True)
    except (OSError, RuntimeError, FileNotFoundError):
        raise ApiError(404, "reference_not_found", "Reference audio does not exist.") from None
    try:
        candidate.relative_to(root)
    except ValueError:
        raise ApiError(400, "invalid_reference", "Reference audio path is invalid.") from None
    if not candidate.is_file():
        raise ApiError(400, "invalid_reference", "Reference audio must be a regular file.")
    return candidate


def _default_model_factory(settings: Settings) -> Any:
    # This import is intentionally delayed: importing this module must be cheap.
    from indextts.infer_v2_5 import IndexTTS2

    model_dir = settings.model_dir
    return IndexTTS2(
        cfg_path=str(model_dir / "config.yaml"),
        model_dir=str(model_dir),
        use_bf16=settings.bf16,
        device=settings.device,
        use_deepspeed=settings.deepspeed,
        use_cuda_kernel=settings.cuda_kernel,
        use_accel=settings.accel,
        use_torch_compile=settings.torch_compile,
        use_qwen_emo=False,
    )


def _normalize_emotion_vector(values: list[float]) -> list[float]:
    normalized = [value * bias for value, bias in zip(values, EMOTION_VECTOR_BIAS)]
    total = sum(normalized)
    if total > 0.8:
        scale = 0.8 / total
        normalized = [value * scale for value in normalized]
    return normalized


def _infer_to_wav(model: Any, payload: TTSRequest, speaker: Path, emotion: Path | None, settings: Settings) -> bytes:
    """Blocking worker: create, consume, and remove one Windows-safe output file."""
    fd, output_name = tempfile.mkstemp(prefix="indextts-api-", suffix=".wav")
    os.close(fd)  # IndexTTS needs to reopen this path on Windows.
    output_path = Path(output_name)
    try:
        vector_args = (
            {
                "emo_audio_prompt": None,
                "emo_vector": _normalize_emotion_vector(payload.emotion_vector),
                "use_random": False,
            }
            if payload.emotion_vector is not None
            else {"emo_audio_prompt": str(emotion) if emotion is not None else None}
        )
        model.infer(
            spk_audio_prompt=str(speaker),
            text=payload.text,
            output_path=str(output_path),
            lang=payload.language,
            emo_alpha=payload.emotion_weight,
            interval_silence=settings.interval_silence_ms,
            max_text_tokens_per_segment=settings.max_text_tokens_per_segment,
            duration_factor=payload.duration_factor,
            verbose=settings.verbose,
            **vector_args,
        )
        data = output_path.read_bytes()
        if not data:
            raise RuntimeError("IndexTTS produced an empty WAV output")
        return data
    finally:
        try:
            output_path.unlink(missing_ok=True)
        except OSError:
            LOG.warning("could not remove temporary inference output")


def create_app(settings: Settings, model_factory: Callable[[Settings], Any] | None = None) -> FastAPI:
    """Create an API app; the supplied factory is invoked once during lifespan startup."""
    if settings.max_pending < 1:
        raise ValueError("max_pending must be at least 1")
    if settings.max_text_length < 1:
        raise ValueError("max_text_length must be at least 1")
    if settings.queue_wait_timeout < 0:
        raise ValueError("queue_wait_timeout must not be negative")
    factory = model_factory or _default_model_factory

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.accepting = False
        app.state.ready = False
        app.state.model = None
        app.state.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="indextts-inference")
        app.state.capacity = asyncio.BoundedSemaphore(settings.max_pending)
        app.state.inflight = 0
        app.state.futures: set[Future[Any]] = set()
        try:
            # Startup is intentionally synchronous: serving before model readiness is unsafe.
            app.state.model = factory(settings)
            app.state.ready = True
            app.state.accepting = True
            yield
        finally:
            app.state.accepting = False
            pending = tuple(app.state.futures)
            if pending:
                await asyncio.gather(*(asyncio.wrap_future(future) for future in pending), return_exceptions=True)
            app.state.executor.shutdown(wait=True, cancel_futures=False)
            app.state.ready = False
            app.state.model = None

    app = FastAPI(title="IndexTTS API", version="1.1.0", lifespan=lifespan)
    app.state.settings = settings

    @app.middleware("http")
    async def attach_request_id(request: Request, call_next: Callable[..., Any]) -> Response:
        request.state.request_id = uuid.uuid4().hex
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        return response

    @app.exception_handler(ApiError)
    async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
        return _error_response(request, exc.status_code, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        return _error_response(request, 422, "validation_error", "Request body is invalid.")

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return _error_response(request, exc.status_code, "http_error", "Request could not be processed.")

    def require_key(request: Request) -> None:
        expected = settings.api_key
        if not expected:
            return
        provided = request.headers.get("x-api-key")
        authorization = request.headers.get("authorization", "")
        if provided is None and authorization.lower().startswith("bearer "):
            provided = authorization[7:]
        if not provided or not hmac.compare_digest(provided, expected):
            raise ApiError(401, "authentication_failed", "API key is invalid or missing.")

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ready" if app.state.ready and app.state.accepting else "unavailable",
            "engine": "IndexTTS-2.5",
            "api_version": "1.1.0",
            "device": getattr(app.state.model, "device", settings.device or "auto"),
            "precision": "bf16" if settings.bf16 else "fp32",
            "busy": app.state.inflight > 0,
            "queue_depth": max(0, app.state.inflight - 1),
        }

    @app.post("/v1/tts")
    async def tts(request: Request, payload: TTSRequest) -> Response:
        require_key(request)
        if not app.state.ready or not app.state.accepting or app.state.model is None:
            raise ApiError(503, "service_unavailable", "Model is not ready.")
        if len(payload.text) > settings.max_text_length:
            raise ApiError(400, "text_too_long", "Text exceeds the configured maximum length.")
        speaker = _resolve_reference(settings.reference_dir, payload.speaker_audio)
        emotion = (
            _resolve_reference(settings.reference_dir, payload.emotion_audio)
            if payload.emotion_vector is None and payload.emotion_audio
            else None
        )

        try:
            if settings.queue_wait_timeout == 0:
                if app.state.capacity.locked():
                    raise TimeoutError
                await app.state.capacity.acquire()
            else:
                await asyncio.wait_for(app.state.capacity.acquire(), timeout=settings.queue_wait_timeout)
        except TimeoutError:
            raise ApiError(429, "queue_timeout", "Inference queue wait timed out.") from None

        app.state.inflight += 1
        started = time.perf_counter()
        worker_future = app.state.executor.submit(_infer_to_wav, app.state.model, payload, speaker, emotion, settings)
        app.state.futures.add(worker_future)

        def release_capacity(done: Future[Any]) -> None:
            # Executor completion, not request completion, is the serialization boundary.
            app.state.futures.discard(done)
            app.state.inflight -= 1
            app.state.capacity.release()

        worker_future.add_done_callback(lambda done: app.state.loop.call_soon_threadsafe(release_capacity, done))
        try:
            data = await asyncio.shield(asyncio.wrap_future(worker_future))
        except asyncio.CancelledError:
            # Do not cancel the worker: it owns the semaphore until it really exits.
            raise
        except Exception:
            LOG.exception("IndexTTS inference failed (request_id=%s)", _request_id(request))
            raise ApiError(500, "inference_failed", "Speech synthesis failed.") from None
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        return Response(data, media_type="audio/wav", headers={"X-Inference-Time-Ms": str(elapsed_ms)})

    # The done callback is invoked in the executor's thread; retain the ASGI loop.
    # It is set during startup rather than at import time to support test event loops.
    original_lifespan = lifespan

    @asynccontextmanager
    async def loop_aware_lifespan(app_with_loop: FastAPI):
        async with original_lifespan(app_with_loop):
            app_with_loop.state.loop = asyncio.get_running_loop()
            yield

    app.router.lifespan_context = loop_aware_lifespan
    return app


def parse_args(argv: list[str] | None = None) -> Settings:
    parser = argparse.ArgumentParser(description="Run the local IndexTTS 2.5 FastAPI server.")
    parser.add_argument("--model-dir", type=Path, default=Path("./checkpoints"))
    parser.add_argument("--reference-dir", type=Path, default=Path("./prompts"))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--device")
    for name in ("bf16", "deepspeed", "cuda-kernel", "accel", "torch-compile", "verbose"):
        parser.add_argument(f"--{name}", action=argparse.BooleanOptionalAction, default=False)
    parser.add_argument("--max-text-length", type=int, default=500)
    parser.add_argument("--max-pending", type=int, default=4)
    parser.add_argument("--queue-wait-timeout", type=float, default=30.0)
    parser.add_argument("--interval-silence-ms", type=int, default=200)
    parser.add_argument("--max-text-tokens-per-segment", type=int, default=120)
    parser.add_argument("--api-key-env")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if args.max_text_length < 1 or args.max_pending < 1 or args.queue_wait_timeout < 0:
        parser.error("text and queue limits must be positive (timeout may be zero)")
    return Settings(**vars(args))


def _is_loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host.lower() == "localhost"


def main(argv: list[str] | None = None) -> None:
    settings = parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if settings.verbose else logging.INFO)
    if not _is_loopback(settings.host) and not settings.api_key:
        LOG.warning("listening on a non-loopback address without an API key")
    import uvicorn

    uvicorn.run(create_app(settings), host=settings.host, port=settings.port, workers=1, log_level="debug" if settings.verbose else "info")


if __name__ == "__main__":
    main()
