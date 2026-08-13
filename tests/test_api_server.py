import asyncio
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from api_server import Settings, create_app


class FakeModel:
    def __init__(self, *, block=False, fail=False):
        self.calls = []
        self.block = block
        self.fail = fail
        self.started = threading.Event()
        self.release = threading.Event()
        self.active = 0
        self.max_active = 0
        self.lock = threading.Lock()

    def infer(self, **kwargs):
        with self.lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        self.calls.append(kwargs)
        self.started.set()
        try:
            if self.block:
                self.release.wait(timeout=5)
            if self.fail:
                raise RuntimeError("the model failed at " + kwargs["output_path"])
            Path(kwargs["output_path"]).write_bytes(b"RIFFfake-wav")
        finally:
            with self.lock:
                self.active -= 1


@pytest.fixture
def references(tmp_path):
    (tmp_path / "voices").mkdir()
    (tmp_path / "emotions").mkdir()
    (tmp_path / "voices" / "speaker.wav").write_bytes(b"speaker")
    (tmp_path / "emotions" / "happy.wav").write_bytes(b"emotion")
    return tmp_path


def client_for(references, model, **settings):
    app = create_app(Settings(reference_dir=references, **settings), lambda _: model)
    return TestClient(app)


def request_data(**extra):
    return {"text": " hello ", "speaker_audio": "voices/speaker.wav", **extra}


def test_wav_defaults_and_field_mapping(references):
    model = FakeModel()
    with client_for(references, model) as client:
        response = client.post("/v1/tts", json=request_data())
        health = client.get("/health")
        openapi = client.get("/openapi.json")
    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert response.content == b"RIFFfake-wav"
    assert response.headers["x-request-id"]
    call = model.calls[0]
    assert call["text"] == "hello"
    assert call["emo_audio_prompt"] is None
    assert call["emo_alpha"] == 1.0
    assert call["lang"] == "ZH"
    assert call["duration_factor"] == 1.0
    assert health.json()["api_version"] == "1.1.0"
    assert openapi.json()["info"]["version"] == "1.1.0"
    assert health.json()["status"] == "ready"


def test_emotion_vector_mapping_and_audio_priority(references):
    model = FakeModel()
    with client_for(references, model) as client:
        response = client.post(
            "/v1/tts",
            json=request_data(
                emotion_vector=[1.0] * 8,
                emotion_audio="emotions/missing.wav",
                emotion_weight=0.8,
            ),
        )
    assert response.status_code == 200
    call = model.calls[0]
    total = sum((0.9375, 0.875, 1.0, 1.0, 0.9375, 0.9375, 0.6875, 0.5625))
    assert call["emo_vector"] == pytest.approx([value * 0.8 / total for value in (0.9375, 0.875, 1.0, 1.0, 0.9375, 0.9375, 0.6875, 0.5625)])
    assert call["emo_audio_prompt"] is None
    assert call["emo_alpha"] == 0.8
    assert call["use_random"] is False


@pytest.mark.parametrize(
    ("payload", "status"),
    [
        ({"text": " "}, 422),
        ({"text": "x" * 6}, 400),
        ({"language": "zh"}, 422),
        ({"emotion_weight": 1.1}, 422),
        ({"duration_factor": 0.4}, 422),
        ({"emotion_vector": [0.0] * 7}, 422),
        ({"emotion_vector": [-0.1] + [0.0] * 7}, 422),
        ({"emotion_vector": [1.1] + [0.0] * 7}, 422),
        ({"emotion_vector": ["0.1"] + [0.0] * 7}, 422),
        ({"emotion_vector": [float("nan")] + [0.0] * 7}, 422),
        ({"speaker_audio": "../speaker.wav"}, 400),
        ({"speaker_audio": "C:\\\\private.wav"}, 400),
        ({"speaker_audio": "voices/missing.wav"}, 404),
    ],
)
def test_validation_and_errors_do_not_leak_paths(references, payload, status):
    model = FakeModel()
    with client_for(references, model, max_text_length=5) as client:
        response = client.post("/v1/tts", json=request_data(**payload))
    assert response.status_code == status
    body = response.json()
    assert body["error"]["request_id"]
    assert str(references.resolve()) not in response.text


def test_zero_emotion_vector_is_valid(references):
    model = FakeModel()
    with client_for(references, model) as client:
        response = client.post("/v1/tts", json=request_data(emotion_vector=[0.0] * 8))
    assert response.status_code == 200
    assert model.calls[0]["emo_vector"] == [0.0] * 8


def test_reference_symlink_escape_is_rejected(references, tmp_path):
    outside = tmp_path.parent / "outside-reference.wav"
    outside.write_bytes(b"outside")
    link = references / "voices" / "escape.wav"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("symbolic links are unavailable in this test environment")
    with client_for(references, FakeModel()) as client:
        response = client.post("/v1/tts", json=request_data(speaker_audio="voices/escape.wav"))
    assert response.status_code == 400


def test_api_key_supports_header_and_bearer(references, monkeypatch):
    monkeypatch.setenv("INDEXTTS_TEST_KEY", "correct horse battery staple")
    with client_for(references, FakeModel(), api_key_env="INDEXTTS_TEST_KEY") as client:
        assert client.post("/v1/tts", json=request_data()).status_code == 401
        assert client.post("/v1/tts", json=request_data(), headers={"X-API-Key": "wrong"}).status_code == 401
        assert client.post("/v1/tts", json=request_data(), headers={"Authorization": "Bearer correct horse battery staple"}).status_code == 200


def test_inference_is_strictly_serial(references):
    model = FakeModel(block=True)
    with client_for(references, model, max_pending=2, queue_wait_timeout=1) as client:
        with ThreadPoolExecutor(max_workers=2) as workers:
            first = workers.submit(client.post, "/v1/tts", json=request_data())
            assert model.started.wait(timeout=1)
            second = workers.submit(client.post, "/v1/tts", json=request_data())
            time.sleep(0.05)
            assert model.max_active == 1
            model.release.set()
            assert first.result(timeout=2).status_code == 200
            assert second.result(timeout=2).status_code == 200
    assert model.max_active == 1


def test_queue_full_returns_429(references):
    model = FakeModel(block=True)
    with client_for(references, model, max_pending=1, queue_wait_timeout=0.05) as client:
        with ThreadPoolExecutor(max_workers=1) as workers:
            first = workers.submit(client.post, "/v1/tts", json=request_data())
            assert model.started.wait(timeout=1)
            response = client.post("/v1/tts", json=request_data())
            model.release.set()
            assert first.result(timeout=2).status_code == 200
    assert response.status_code == 429


def test_failure_cleans_temp_file_and_hides_model_error(references, tmp_path, monkeypatch):
    monkeypatch.setattr("api_server.tempfile.mkstemp", lambda **_: tempfile_file(tmp_path))
    model = FakeModel(fail=True)
    with client_for(references, model) as client:
        response = client.post("/v1/tts", json=request_data())
    assert response.status_code == 500
    assert "the model failed" not in response.text
    assert not list(tmp_path.glob("*.wav"))


def tempfile_file(directory):
    path = directory / "temporary.wav"
    return os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR), str(path)


def test_cancelling_client_keeps_slot_until_worker_finishes(references):
    model = FakeModel(block=True)
    app = create_app(Settings(reference_dir=references, max_pending=1, queue_wait_timeout=0.02), lambda _: model)

    async def scenario():
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                first = asyncio.create_task(client.post("/v1/tts", json=request_data()))
                await asyncio.to_thread(model.started.wait, 1)
                first.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await first
                assert (await client.post("/v1/tts", json=request_data())).status_code == 429
                model.release.set()
                await asyncio.sleep(0.05)
                assert (await client.post("/v1/tts", json=request_data())).status_code == 200

    asyncio.run(scenario())


def test_lifespan_loads_once_and_shutdown_waits(references):
    created = []

    def factory(settings):
        created.append(settings)
        return FakeModel()

    app = create_app(Settings(reference_dir=references), factory)
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
    assert len(created) == 1
