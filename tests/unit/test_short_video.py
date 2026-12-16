"""Short video adapter contract. Fixtures contain no real media."""

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from lib.db.repositories.usage_repo import _duration_seconds
from lib.generation.generation_queue import reference_video_enqueue_payload
from lib.generation.generation_worker import CapacityTable
from server.routers.generation import shorts as routes
from server.services import shorts


def draft(**kwargs):
    return shorts.Plan(episode=1, unit="E1U1", prompt="Street scene", size="512x896", frames=97, seed=10, **kwargs)


def test_empty_work_is_visible_before_first_edit(tmp_path, monkeypatch):
    class Projects:
        def load_project(self, name):
            return {
                "content_mode": "ad",
                "aspect_ratio": "16:9",
                "characters": {},
                "episodes": [{"episode": 1, "script_file": "scripts/episode_1.json"}],
            }

        def load_script_readonly(self, name, filename):
            raise FileNotFoundError(filename)

    monkeypatch.setattr(routes, "get_project_manager", Projects)
    monkeypatch.setattr(shorts, "root", lambda name: tmp_path)
    desk = routes.desk("new-work")
    assert desk["single"]
    assert desk["aspect"] == "16:9"
    assert desk["episodes"] == desk["shots"] == []


@pytest.mark.parametrize(("value", "want"), [(None, None), (8.58, 9), (0.2, 1), (0, 0), (float("nan"), None)])
def test_duration_compatibility(value, want):
    assert _duration_seconds(value) == want


def test_queue_keeps_only_reference_to_version():
    ticket = "c" * 32
    payload = reference_video_enqueue_payload(
        {"short_render": ticket, "prompt": "old", "references": ["old"]}, script_file="episode.json"
    )
    assert payload == {"short_render": ticket, "script_file": "episode.json"}
    assert CapacityTable({}, {}).get(shorts.PROVIDER, "video") == 1
    assert CapacityTable({}, {}).get(shorts.PROVIDER, "image") == 0


@pytest.mark.parametrize("url", ["https://example.org", "http://127.0.0.1@example.com", "http://192.0.2.1:8765"])
def test_local_only(url):
    with pytest.raises(ValueError, match="本机"):
        shorts.endpoint({"url": url})


def test_project_boundaries(tmp_path):
    with pytest.raises(ValueError, match="版本"):
        shorts.ticket_path(tmp_path, "../state")
    with pytest.raises((ValueError, HTTPException)):
        shorts.media(tmp_path, "source/../../secret.wav")
    with pytest.raises(ValidationError):
        draft(audio="forced", injected_url="http://example.org")


async def test_no_reference_needed(tmp_path):
    result = await shorts.prepare(draft(audio="none"), tmp_path, "a" * 32)
    assert result["frames"] == 97
    assert not (result.keys() & {"videos", "audios", "refs"})


async def test_requires_audio_source(tmp_path):
    with pytest.raises(ValueError, match="原声"):
        await shorts.prepare(draft(audio="forced"), tmp_path, "b" * 32)


async def test_forced_audio_from_same_clip(tmp_path, monkeypatch):
    async def decode(*args):
        assert "motion.mp4" in str(args)
        return b"tone"

    monkeypatch.setattr(shorts, "ffmpeg", decode)
    directory = tmp_path / "source"
    directory.mkdir()
    for filename in ["motion.mp4", "first.png", "second.png"]:
        (directory / filename).write_bytes(filename.encode())
    result = await shorts.prepare(
        draft(audio="forced", motion="source/motion.mp4", images=["source/first.png", "source/second.png"]),
        tmp_path,
        "a" * 32,
    )
    assert result["videos"][0]["data"].startswith("data:video/mp4;")
    assert result["audios"][0].endswith("dG9uZQ==")
    assert result["refs"][0]["data"] == shorts.data_uri(directory / "first.png")
    assert result["refs"][1]["data"] == shorts.data_uri(directory / "second.png")


def test_version_roundtrip(tmp_path):
    file = shorts.ticket_path(tmp_path, "f" * 32)
    record = {"plan": draft(audio="generate").model_dump()}
    shorts.store(file, record)
    assert shorts.read(file) == record


async def test_alternative_engine_rejects_unsupported_references(tmp_path):
    config = {"adapter": "text-video-json", "model": "example"}
    payload = await shorts.prepare(draft(audio="none"), tmp_path, "d" * 32)
    request = shorts.video_request(config, payload)
    assert request == {"model": "example", "prompt": "Street scene", "size": "512x896", "seconds": 4.042, "seed": 10}
    with pytest.raises(ValueError, match="参考素材"):
        shorts.video_request(config, {**payload, "videos": [{}]})
