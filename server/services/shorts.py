"""Project-scoped short video renders. No external media URLs or client-defined endpoints."""

import asyncio
import base64
import hashlib
import json
import math
import mimetypes
import os
import re
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import httpx2 as httpx
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from arcreel_market_core.video_backend_contract import VideoGenerationResult
from lib.billing.ledger import Ledger
from lib.infra.ffmpeg import ffmpeg_executable, local_file_input
from lib.infra.media_probe import probe_media
from lib.infra.path_safety import safe_join
from lib.project.project_manager import get_project_manager

PROVIDER = "local-shorts"
MEDIA = {".mp4", ".mov", ".webm", ".m4a", ".mp3", ".wav", ".png", ".jpg", ".jpeg", ".webp"}


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    episode: int = Field(gt=0)
    unit: str = Field(pattern=r"^E\d+U\d+$")
    prompt: str = Field(min_length=1, max_length=8000)
    engine: str = "local"
    size: str = Field(pattern=r"^\d{3,4}x\d{3,4}$")
    frames: int = Field(ge=9, le=721)
    seed: int = Field(ge=0, le=2147483647)
    steps: int = Field(default=0, ge=0, le=100)
    cfg: float = Field(default=1, ge=0, le=30)
    images: list[str] = Field(default_factory=list, max_length=6)
    slots: dict[str, str] = Field(default_factory=dict, max_length=6)
    actor: str = Field(default="", max_length=200)
    motion: str = ""
    voice: str = ""
    audio: str = Field(pattern=r"^(forced|generate|none)$")
    markers: str = Field(default="", max_length=3000)
    source: str = Field(default="", max_length=2000)
    scene: str = Field(default="", max_length=50)


def engines():
    return json.loads(os.environ.get("SHORT_VIDEO_ENGINES", "{}"))


async def engine_status(key):
    config = engines().get(key)
    if not config:
        raise HTTPException(400, "请在服务端配置本机引擎")
    try:
        async with httpx.AsyncClient(timeout=4, trust_env=False) as client:
            result = await client.get(endpoint(config) + "/v1/models")
            return {"ready": result.is_success, "adapter": config.get("adapter", "tela")}
    except httpx.HTTPError:
        return {"ready": False, "adapter": config.get("adapter", "tela")}


def endpoint(config):
    url = config["url"].rstrip("/")
    parts = urlsplit(url)
    if parts.scheme != "http" or parts.hostname not in {"localhost", "127.0.0.1", "::1", "host.docker.internal"}:
        raise ValueError("仅接受管理员配置的本机推理服务")
    return url


def root(name):
    return get_project_manager().get_project_path(name)


def folder(project: Path):
    directory = safe_join(project, "source/shorts")
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def media(project: Path, rel: str):
    path = safe_join(project, rel)
    if (
        not rel.startswith(("characters/", "source/", "reference_videos/", "props/", "products/", "scenes/"))
        or ".." in rel
        or "\\" in rel
        or not path.is_file()
        or path.suffix.lower() not in MEDIA
    ):
        raise HTTPException(400, "请重新选择有效的项目媒体")
    return path


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def store(path, data):
    tmp = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def ticket_path(project, ticket):
    if not re.fullmatch(r"[0-9a-f]{32}", ticket):
        raise ValueError("无效版本")
    return folder(project) / f"{ticket}.json"


async def ffmpeg(*args):
    proc = await asyncio.create_subprocess_exec(
        ffmpeg_executable(),
        "-nostdin",
        "-loglevel",
        "error",
        "-n",
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), 180)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if proc.returncode:
        raise ValueError(err.decode(errors="replace")[-400:])
    return out


def data_uri(path):
    if path.stat().st_size > 128 * 1024 * 1024:
        raise ValueError("单项参考素材超过 128 MB")
    mime = mimetypes.guess_type(path.name)[0]
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode()


async def prepare(plan, project, ticket):
    assets = [await asyncio.to_thread(media, project, p) for p in plan.images]
    payload = {"prompt": plan.prompt, "size": plan.size, "frames": plan.frames, "seed": plan.seed, "audio": plan.audio}
    if plan.cfg:
        payload["cfg"] = plan.cfg
    if plan.steps:
        payload["steps"] = plan.steps
    if assets:
        payload["refs"] = [{"data": await asyncio.to_thread(data_uri, path)} for path in assets]
    video = await asyncio.to_thread(media, project, plan.motion) if plan.motion else None
    if video:
        payload["videos"] = [{"data": await asyncio.to_thread(data_uri, video)}]
    if plan.audio == "forced":
        if not video or plan.voice:
            raise ValueError("锁定原声时需选择带声音的动作片并关闭独立声线")
        wav = await ffmpeg(*local_file_input(video), "-vn", "-c:a", "pcm_s16le", "-f", "wav", "pipe:1")
        payload["audios"] = ["data:audio/wav;base64," + base64.b64encode(wav).decode()]
    elif plan.voice:
        payload["audios"] = [await asyncio.to_thread(data_uri, await asyncio.to_thread(media, project, plan.voice))]
    return payload


def video_request(config, body):
    """Translate the shared plan to the selected local engine's wire format."""
    adapter = config.get("adapter", "tela")
    payload = dict(body)
    if adapter == "text-video-json":
        if any(key in body for key in ("refs", "videos", "audios")) or body["audio"] != "none":
            raise ValueError("纯文生视频引擎不接受参考素材或声音，请先移除")
        payload = {
            "prompt": body["prompt"],
            "size": body["size"],
            "seconds": round(body["frames"] / 24, 3),
            "seed": body["seed"],
        }
    elif adapter != "tela":
        raise ValueError("未注册的视频协议")
    if config.get("model"):
        payload["model"] = config["model"]
    return payload


async def render(config, payload, target, report, cancelled):
    url = endpoint(config) + "/v1/videos"
    async with httpx.AsyncClient(timeout=120, trust_env=False) as client:
        response = await client.post(url, json=payload)
        if not response.is_success:
            raise ValueError(f"视频服务 {response.status_code} · {response.text[:240]}")
        job = response.json()
        remote = job["id"]
        if not re.fullmatch("[A-Za-z0-9_-]+", remote):
            raise ValueError("服务返回的任务编号无效")
        uri = url + "/" + remote
        deadline = time.monotonic() + 7200
        while job["status"] in ("queued", "in_progress", "running", "processing", "pending"):
            await asyncio.to_thread(report, remote=remote, phase=job["status"], progress=job.get("progress", 0))
            if await asyncio.to_thread(cancelled):
                res = await client.delete(uri)
                if res.is_success:
                    await asyncio.to_thread(report, phase="已请求服务释放任务，算力状态请查看服务端")
                    raise ValueError("已取消接收结果，服务端可能仍在计算")
                await asyncio.to_thread(report, phase="服务暂不支持中断，将丢弃结果")
            if time.monotonic() > deadline:
                raise TimeoutError("本地服务超时")
            await asyncio.sleep(2)
            job = (await client.get(uri)).raise_for_status().json()
        if job["status"] != "completed" or await asyncio.to_thread(cancelled):
            raise ValueError(str(job.get("error") or "已放弃结果")[:500])
        data = (await client.get(uri + "/content")).raise_for_status().content
        await asyncio.to_thread(target.write_bytes, data)
        await asyncio.to_thread(report, phase="正在检查视频", progress=100)
        probe = await probe_media(target)
        stream = probe.first_stream("video")
        if not stream:
            raise ValueError("未找到视频流")
        return stream


async def execute_short(project_name, resource_id, payload, *, task_id, user_id):
    project = await asyncio.to_thread(root, project_name)
    ticket = payload["short_render"]
    path = await asyncio.to_thread(ticket_path, project, ticket)
    state = await asyncio.to_thread(read, path)
    plan = Plan.model_validate(state["plan"])
    config = engines()[plan.engine]
    dest = path.with_suffix(".mp4")
    if resource_id != plan.unit or await asyncio.to_thread(dest.exists) or state.get("remote"):
        raise ValueError("版本已使用或镜头不匹配，请新建版本")
    cancel = path.with_suffix(".cancel")

    def report(**changes):
        state.update(changes)
        store(path, state)

    await asyncio.to_thread(report, task=task_id, started=time.time(), phase="核对素材")
    try:
        script = await asyncio.to_thread(
            get_project_manager().load_script_readonly, project_name, payload["script_file"]
        )
        unit = next(u for u in script["video_units"] if u["unit_id"] == resource_id)
        if unit["text"] != state["text"] or state["engine_hash"] != fingerprint(config):
            raise ValueError("排队期间镜头或引擎已更改，请重新确认")
        for rel, expected in state["hashes"].items():
            if await asyncio.to_thread(digest, await asyncio.to_thread(media, project, rel)) != expected:
                raise ValueError("素材已更改，请重新确认")
        body = video_request(config, await prepare(plan, project, ticket))
        rel = dest.relative_to(project).as_posix()
        model = config["label"]
        await asyncio.to_thread(report, phase="提交本机服务")
        async with Ledger().record(
            project_name=project_name,
            call_type="video",
            provider=PROVIDER,
            model=model,
            prompt=plan.prompt,
            resolution=plan.size,
            duration_seconds=math.ceil(plan.frames / 24),
            generate_audio=plan.audio != "none",
            segment_id=resource_id,
            user_id=user_id,
            task_id=task_id,
            output_path=rel,
        ) as call:
            stream = await render(config, body, dest, report, cancel.exists)
            seconds = stream.duration_seconds or plan.frames / 24
            call.success(
                VideoGenerationResult(
                    video_path=dest,
                    provider=PROVIDER,
                    model=model,
                    duration_seconds=round(seconds),
                    usage_output_seconds=seconds,
                    seed=plan.seed,
                    generate_audio=plan.audio != "none",
                )
            )
        await asyncio.to_thread(
            report, phase="待审片", file=rel, duration=seconds, frames=stream.packet_count, finished=time.time()
        )
        return {"path": rel, "short_render": ticket, "duration": seconds}
    except Exception as exc:
        await asyncio.to_thread(
            report,
            phase="已停止" if await asyncio.to_thread(cancel.exists) else "失败",
            error=str(exc)[:500],
            finished=time.time(),
        )
        raise


def fingerprint(config):
    return hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
