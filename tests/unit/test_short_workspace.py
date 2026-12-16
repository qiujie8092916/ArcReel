"""Contract for the short video distribution."""

from pathlib import Path

import pytest
from fastapi.routing import iter_route_contexts
from pydantic import ValidationError

from server.agent_toolset.toolset import ARCREEL_MCP_TOOL_IDS
from server.app import app
from server.routers.projects.schemas import CreateProjectRequest
from server.services.project.entry import CreateProjectToolRequest
from server.services.tasks.generation_tasks import _TASK_EXECUTORS


@pytest.mark.parametrize("schema", [CreateProjectRequest, CreateProjectToolRequest])
def test_short_work_creation_is_consistent_across_entry_points(schema):
    work = schema(name="sample")
    assert work.content_mode == "ad"
    assert work.generation_mode == "reference_video"
    assert not work.grid_storyboard
    for field in [{"content_mode": "drama"}, {"content_mode": "narration"}, {"grid_storyboard": True}]:
        with pytest.raises(ValidationError):
            schema(name="sample", **field)


def test_retired_flows_are_absent_from_the_agent_and_worker():
    tools = set(ARCREEL_MCP_TOOL_IDS)
    assert {"generate_episode_script", "patch_episode_script", "create_project"} <= tools
    assert not tools.intersection(
        {
            "plan_episodes",
            "manage_episode",
            "generate_script_plan",
            "patch_script_plan",
            "generate_grid",
            "generate_storyboards",
            "confirm_script_review",
        }
    )
    assert {"product", "character", "reference_video", "scene", "prop"} <= _TASK_EXECUTORS.keys()
    assert not {"grid", "storyboard"}.intersection(_TASK_EXECUTORS)


def test_routes_keep_video_units_without_series_planning():
    routes = {route.path for route in iter_route_contexts(app.routes) if route.path}
    assert "/api/v1/shorts" in routes
    assert any(path.endswith("/blank-script") for path in routes)
    assert any(path.endswith("/upload-video") for path in routes)
    for path in routes:
        assert not any(
            part in path
            for part in (
                "/episode-planning",
                "/script-review",
                "/script-plan",
                "/generate/storyboard/",
                "/grids/",
            )
        ), path


@pytest.mark.parametrize("task_type", ["text_drama_script_plan", "text_narration_script_plan", "text_episode_plan"])
async def test_retired_text_work_cannot_run_from_an_old_queue(task_type):
    from server.services.tasks.text_tasks import execute_queued_text_task

    with pytest.raises(ValueError, match="unsupported text task_type"):
        await execute_queued_text_task({"task_type": task_type, "project_name": "sample"})


def test_shared_profile_is_present():
    profile = Path(__file__).resolve().parents[2] / "agent_runtime_profile"
    assert (profile / "AGENTS.md").is_file()
    skills = {item.parent.name for item in profile.glob(".agents/skills/*/SKILL.md")}
    assert {"video-workflow", "edit-video", "generate-assets"} <= skills
    assert not skills.intersection({"generate-grid", "generate-script", "generate-storyboard"})
