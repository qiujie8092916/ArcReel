"""短视频提示词编写工具。"""

from typing import Any

from lib.generation.generation_batch import GenerationBatchReadModel
from server.agent_toolset.declaration import BLOCKED, TEXT_OUTPUT_TRUNCATED_NOTE, ToolDeclaration
from server.agent_toolset.envelope import json_value
from server.services.episodes.script_authoring import (
    GenerateEpisodeScriptRequest,
    generate_episode_script,
)

_TEXT_GENERATION = "text_generation"
_GENERATION_BATCH = "generation_batch"


def _text_generation_structured(value: Any) -> dict[str, Any]:
    """批次句柄放在 ``generation_batch`` 下，生成结果与 dry_run 的 prompt 放在 ``text_generation`` 下。"""
    if isinstance(value, GenerationBatchReadModel):
        return {_GENERATION_BATCH: json_value(value)}
    return {_TEXT_GENERATION: json_value(value)}


GENERATE_EPISODE_SCRIPT = ToolDeclaration(
    name="generate_episode_script",
    description=(
        "为正式脚本待编写条目补出视觉层提示词（短视频项目尚无正式脚本时整份生成）；默认只补缺失侧，保留已有内容。"
        "rewrite=true 或短视频 regenerate=true 覆盖已有内容前会先返回 *_overwrite_required 与 revision，用户确认后带 overwrite_revision 重调；"
        "dry_run=true 仅返回 prompt 不入队。" + TEXT_OUTPUT_TRUNCATED_NOTE
    ),
    request_model=GenerateEpisodeScriptRequest,
    migration=BLOCKED,
    domain_key=_TEXT_GENERATION,
    handler=generate_episode_script,
    long_task=True,
    projection=_text_generation_structured,
)

SCRIPT_AUTHORING_TOOLS = (GENERATE_EPISODE_SCRIPT,)
