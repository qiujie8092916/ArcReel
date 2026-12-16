"""Short-form editor for existing reference-video projects."""

import asyncio
import math
import time
import uuid
from array import array
from pathlib import Path

from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import FileResponse

from lib.generation.generation_queue import get_generation_queue
from lib.infra.ffmpeg import local_file_input
from lib.infra.media_probe import probe_media
from lib.project.project_manager import get_project_manager, is_reference_video_project
from server.http.auth import CurrentUser
from server.http.i18n import Translator
from server.routers.generation import reference_videos as units
from server.services import shorts as svc

router = APIRouter(prefix="/shorts", tags=["Short video"])


@router.get("")
def overview():
    pm = get_project_manager()
    entries = []
    for name in pm.list_projects():
        project = pm.load_project(name)
        if is_reference_video_project(project):
            entries.append({"name": name, "title": project.get("title", name)})
    return {"projects": entries, "engines": {k: v["label"] for k, v in svc.engines().items()}}


@router.get("/engine/{key}/status")
async def health(key: str):
    return await svc.engine_status(key)


@router.get("/{project_name}")
def desk(project_name: str):
    pm = get_project_manager()
    project = pm.load_project(project_name)
    path = svc.root(project_name)
    shots = []
    ready = []
    for episode in project["episodes"]:
        if episode.get("script_file"):
            try:
                script = pm.load_script_readonly(project_name, episode["script_file"])
            except FileNotFoundError:
                # A new single-video project reserves its script path before the first edit.
                continue
            ready.append(episode["episode"])
            shots.extend({**unit, "episode": episode["episode"]} for unit in script.get("video_units", []))
    files = []
    for base in ("characters", "source", "reference_videos", "products", "props", "scenes"):
        files.extend(
            file.relative_to(path).as_posix()
            for file in (path / base).rglob("*")
            if file.suffix.lower() in svc.MEDIA and file.is_file() and not file.is_symlink()
        )
    return {
        "shots": shots,
        "drafts": {file.stem: svc.read(file) for file in svc.folder(path).glob("E*U*.draft")},
        "media": sorted(files),
        "actors": project["characters"],
        "episodes": ready,
        "single": project.get("content_mode") == "ad",
        "aspect": project.get("aspect_ratio", "9:16"),
    }


@router.get("/{project_name}/media")
def asset(project_name: str, path: str):
    return FileResponse(svc.media(svc.root(project_name), path), headers={"X-Content-Type-Options": "nosniff"})


@router.get("/{project_name}/versions")
async def versions(project_name: str):
    directory = await asyncio.to_thread(lambda: svc.folder(svc.root(project_name)))
    results = []
    for path in await asyncio.to_thread(lambda: list(directory.glob("?" * 32 + ".json"))):
        data = await asyncio.to_thread(svc.read, path)
        if await asyncio.to_thread(path.with_suffix(".task").exists):
            data.update(await asyncio.to_thread(svc.read, path.with_suffix(".task")))
        if data.get("task") and not data.get("finished"):
            task = await get_generation_queue().get_task(data["task"])
            if task:
                data["status"] = task["status"]
                if task["status"] in ("failed", "cancelled", "succeeded"):
                    data.update(phase=task["status"], error=str(task.get("error") or "")[:400])
        results.append(data)
    return sorted(results, key=lambda item: item["created"], reverse=True)


@router.post("/{project_name}/import")
async def attach(project_name: str, file: UploadFile):
    ext = Path(file.filename or "").suffix.lower()
    if ext not in svc.MEDIA or not file.size or file.size > 128 * 1024 * 1024:
        raise HTTPException(400, "请选择 128 MB 内的图片、音频或视频")
    project = await asyncio.to_thread(svc.root, project_name)
    dest = (await asyncio.to_thread(svc.folder, project)) / (uuid.uuid4().hex + ext)
    with await asyncio.to_thread(dest.open, "xb") as out:
        while chunk := await file.read(1024 * 1024):
            await asyncio.to_thread(out.write, chunk)
    try:
        await probe_media(dest)
    except Exception as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(400, "媒体无法读取") from exc
    return {"path": dest.relative_to(project).as_posix()}


@router.post("/{project_name}/motion")
async def motion(project_name: str, path: str):
    project = await asyncio.to_thread(svc.root, project_name)
    src = await asyncio.to_thread(svc.media, project, path)
    info = await probe_media(src)
    video = info.first_stream("video")
    if not video or not video.duration_seconds or video.duration_seconds > 30:
        raise HTTPException(400, "请先在时间线中截取不超过 30 秒的视频")
    target = (await asyncio.to_thread(svc.folder, project)) / (
        "motion-" + await asyncio.to_thread(svc.digest, src) + ".mp4"
    )
    if not await asyncio.to_thread(target.exists):
        tmp = target.with_name(uuid.uuid4().hex + ".mp4")
        await svc.ffmpeg(
            *local_file_input(src),
            "-vf",
            "fps=24,scale=trunc(iw/2)*2:trunc(ih/2)*2",
            "-c:v",
            "libx264",
            "-crf",
            "16",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(tmp),
        )
        tmp.replace(target)
    beats = []
    if info.first_stream("audio"):
        raw = await svc.ffmpeg(
            *local_file_input(src), "-vn", "-af", "lowpass=f=135", "-ar", "1000", "-ac", "1", "-f", "s16le", "pipe:1"
        )
        samples = array("h", raw)
        power = [sum(x * x for x in samples[i : i + 40]) for i in range(0, len(samples), 40)]
        for i in sorted(range(len(power)), key=power.__getitem__, reverse=True):
            t = round(i * 0.04, 2)
            if power[i] > max(power) * 0.18 and all(abs(t - x) >= 0.29 for x in beats):
                beats.append(t)
    return {
        "motion": target.relative_to(project).as_posix(),
        "beats": sorted(beats),
        "audio": bool(info.first_stream("audio")),
        "seconds": video.duration_seconds,
        "frames": math.ceil((video.duration_seconds * 24 - 1) / 8) * 8 + 1,
    }


@router.post("/{project_name}/draft")
async def save_draft(project_name: str, plan: svc.Plan, _t: Translator):
    _, script, _ = await units._read_episode_script(project_name, plan.episode, _t)
    unit = units._find_unit(script, plan.unit, _t)
    record = {"plan": plan.model_dump(), "text": unit["text"]}
    await asyncio.to_thread(lambda: svc.store(svc.folder(svc.root(project_name)) / (plan.unit + ".draft"), record))
    return record


@router.post("/{project_name}/render")
async def generate(project_name: str, plan: svc.Plan, user: CurrentUser, _t: Translator):
    project = await asyncio.to_thread(svc.root, project_name)
    _, script, script_file = await units._read_episode_script(project_name, plan.episode, _t)
    unit = units._find_unit(script, plan.unit, _t)
    engine = svc.engines().get(plan.engine)
    if not engine:
        raise HTTPException(400, "本机视频引擎未配置")
    svc.endpoint(engine)
    if engine.get("adapter") == "text-video-json" and (
        plan.images or plan.motion or plan.voice or plan.audio != "none"
    ):
        raise HTTPException(400, "纯文生视频引擎需要关闭参考素材并选择静音")
    if plan.frames % 8 != 1 or max(map(int, plan.size.split("x"))) > 4096:
        raise HTTPException(400, "检查画幅和帧数，帧数须为 8n + 1")
    hashes = {}
    for rel in [*plan.images, plan.motion, plan.voice]:
        if rel:
            hashes[rel] = await asyncio.to_thread(svc.digest, await asyncio.to_thread(svc.media, project, rel))
    if plan.audio == "forced" and (
        not plan.motion
        or plan.voice
        or not (await probe_media(await asyncio.to_thread(svc.media, project, plan.motion))).first_stream("audio")
    ):
        raise HTTPException(400, "请选带原声的动作片并关闭独立声线")
    ticket = uuid.uuid4().hex
    path = await asyncio.to_thread(svc.ticket_path, project, ticket)
    data = {
        "id": ticket,
        "plan": plan.model_dump(),
        "text": unit["text"],
        "hashes": hashes,
        "created": time.time(),
        "phase": "排队",
        "engine_hash": svc.fingerprint(engine),
    }
    await asyncio.to_thread(svc.store, path, data)
    try:
        result = await get_generation_queue().enqueue_task(
            project_name=project_name,
            task_type="reference_video",
            media_type="video",
            resource_id=plan.unit,
            payload={"short_render": ticket},
            script_file=script_file,
            provider_id=svc.PROVIDER,
            user_id=user.id,
        )
    except Exception:
        path.unlink(missing_ok=True)
        raise
    if result.get("deduped"):
        path.unlink(missing_ok=True)
        raise HTTPException(409, "该镜头已有任务，请等待完成")
    # Keep the task link separate to avoid overwriting worker progress on fast claims.
    await asyncio.to_thread(svc.store, path.with_suffix(".task"), {"task": result["task_id"]})
    return {"id": ticket, "task": result["task_id"]}


@router.post("/{project_name}/stop/{ticket}")
async def stop(project_name: str, ticket: str):
    path = await asyncio.to_thread(lambda: svc.ticket_path(svc.root(project_name), ticket))
    queue = get_generation_queue()
    task_id = (await asyncio.to_thread(svc.read, path.with_suffix(".task")))["task"]
    task = await queue.get_task(task_id)
    if not task or task["project_name"] != project_name or task["payload"].get("short_render") != ticket:
        raise HTTPException(409, "任务已变化")
    if task["status"] == "queued":
        return await queue.cancel_task(task_id)
    if task["status"] == "running":
        path.with_suffix(".cancel").touch()
        return {"phase": "已请求停止接收结果"}
    raise HTTPException(409, "任务已结束")


@router.post("/{project_name}/publish/{ticket}")
async def publish(
    project_name: str, ticket: str, _t: Translator, crop: bool = False, original: bool = True, trim: bool = False
):
    project = await asyncio.to_thread(svc.root, project_name)
    path = await asyncio.to_thread(svc.ticket_path, project, ticket)
    state = await asyncio.to_thread(svc.read, path)
    plan = svc.Plan.model_validate(state["plan"])
    _, script, _ = await units._read_episode_script(project_name, plan.episode, _t)
    if units._find_unit(script, plan.unit, _t)["text"] != state["text"]:
        raise HTTPException(409, "镜头正文已变化，请恢复对应正文后再采用")
    candidate = await asyncio.to_thread(svc.media, project, state["file"])
    target = path.with_name("cut-" + uuid.uuid4().hex + ".mp4")
    args = local_file_input(candidate)
    if original and plan.motion:
        if state["hashes"][plan.motion] != await asyncio.to_thread(
            svc.digest, await asyncio.to_thread(svc.media, project, plan.motion)
        ):
            raise HTTPException(409, "原声素材已变更")
        audio = await asyncio.to_thread(svc.media, project, plan.motion)
        info = await probe_media(audio)
        stream = info.first_stream("video")
        if not stream or not stream.duration_seconds or not info.first_stream("audio"):
            raise HTTPException(400, "无法读取原声音轨或视频时长")
        duration = stream.duration_seconds
        args += [*local_file_input(audio), "-map", "0:v:0", "-map", "1:a:0", "-t", str(duration), "-c:a", "copy"]
    else:
        args += ["-map", "0:v:0", "-map", "0:a?", "-c:a", "copy"]
        if trim and not plan.motion:
            args += ["-frames:v", str(plan.frames), "-t", str(plan.frames / 24)]
    if crop:
        args += [
            "-vf",
            r"crop=trunc(min(iw\,ih*9/16)/2)*2:trunc(min(ih\,iw*16/9)/2)*2",
            "-c:v",
            "libx264",
            "-crf",
            "16",
            "-pix_fmt",
            "yuv420p",
        ]
    elif trim or (original and plan.motion):
        args += ["-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p"]
    else:
        args += ["-c:v", "copy"]
    await svc.ffmpeg(*args, "-movflags", "+faststart", str(target))
    with await asyncio.to_thread(target.open, "rb") as stream:
        result = await units.upload_unit_video(
            project_name,
            plan.episode,
            plan.unit,
            _t,
            file=UploadFile(file=stream, filename=target.name, size=(await asyncio.to_thread(target.stat)).st_size),
        )
    export = {
        "file": target.relative_to(project).as_posix(),
        "version": result["version"],
        "at": time.time(),
        "original": original,
        "trim": trim,
        "crop": crop,
    }
    state.setdefault("exports", []).append(export)
    await asyncio.to_thread(svc.store, path, state)
    return export
