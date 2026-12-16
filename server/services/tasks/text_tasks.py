"""后台队列文本任务统一执行入口（由 generation_tasks 调度）。"""

import asyncio
from typing import Any

from lib.generation.generation_result import QueuedGenerationError
from lib.infra.data_root_layout import DataRootLayout
from lib.project.project_manager import ProjectManager
from server.services.episodes.text_task_queue import (
    TEXT_BATCH_SERVICES,
    TEXT_EPISODE_SCRIPT,
    execute_text_handler,
    queued_generation_problem,
)
from server.services.runtime import ProjectScope, Services
from server.text_generation import (
    ReferenceAuthoringResult,
    TextGenerationRequest,
    TextGenerationResult,
)
from server.text_generation import (
    generate_episode_script as generate_episode_script_handler,
)


def _text_result_payload(value: TextGenerationResult) -> dict[str, Any]:
    """任务结果里的文本回执：``warnings``、``new_assets`` 与 ``no_pending_authoring`` 只在非空时写入，读侧按 ``result.warnings`` 渲染。"""
    payload: dict[str, Any] = {"message": value.message}
    if value.warnings:
        payload["warnings"] = list(value.warnings)
    if value.new_assets:
        payload["new_assets"] = list(value.new_assets)
    if isinstance(value, ReferenceAuthoringResult):
        payload.update(outcome=value.outcome, written_ids=value.written_ids, failed_units=value.failed_units)
    if value.blocking_issues:
        payload["blocking_issues"] = value.blocking_issues
    if value.no_pending_authoring:
        payload["no_pending_authoring"] = True
    return payload


async def execute_queued_text_task(
    task: dict[str, Any],
    *,
    services: Services | None = None,
) -> dict[str, Any]:
    """Execute one durable text task through the same host-independent handlers.

    ``services`` 缺省时按当前配置解析（全局生成队列）；嵌入式宿主登记过的任务沿用提交方的协作者。
    """
    payload = task.get("payload") or {}
    batch_id = task.get("batch_id")
    registered = TEXT_BATCH_SERVICES.pop(batch_id, None) if isinstance(batch_id, str) and batch_id else None
    task_type = task["task_type"]
    if task_type != TEXT_EPISODE_SCRIPT:
        raise ValueError(f"unsupported text task_type: {task_type}")
    if registered is not None:
        scope, services = registered
    else:
        layout = await asyncio.to_thread(DataRootLayout.current)
        scope = ProjectScope(project_name=str(task["project_name"]), data_root=layout.root)
        services = services or Services.defaults(await asyncio.to_thread(ProjectManager, scope.data_root))
    request = TextGenerationRequest(
        episode=payload["episode"],
        source=payload.get("source"),
        instructions=payload.get("instructions"),
        dry_run=bool(payload.get("dry_run")),
        entry_ids=tuple(payload.get("entry_ids") or ()),
        rewrite=bool(payload.get("rewrite")),
        overwrite_revision=payload.get("overwrite_revision"),
        regenerate=bool(payload.get("regenerate")),
    )
    outcome = await execute_text_handler(
        "generate_episode_script", generate_episode_script_handler, request, scope, services
    )
    if outcome.problem is not None:
        raise QueuedGenerationError(queued_generation_problem(outcome.problem))
    value = outcome.value
    if isinstance(value, TextGenerationResult):
        return _text_result_payload(value)
    raise RuntimeError("text task returned no result")


__all__ = ["execute_queued_text_task"]
