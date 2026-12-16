"""Tests for formal_image_commit."""

import asyncio
import json
import threading
from typing import cast

import pytest

from lib.artifacts.artifact_manifest import (
    ArtifactBasis,
    ArtifactKey,
    ProjectArtifactManifestAdapter,
)
from lib.artifacts.generation_input import FrozenGenerationInput
from lib.project.project_schema import CURRENT_PROJECT_SCHEMA_VERSION
from server.services.tasks import formal_image_commit, generation_tasks
from tests.fakes import stage_and_commit, use_generation_context, use_project_manager
from tests.integration.server.services.tasks.generation_tasks_support import (
    FakeGenerator,
    fake_resolve_ctx,
    mutate_project_json,
    mutate_script_json,
    register_stale_visual_claim,
    seed_real_task_project,
    skip_artifact_registration,
)

pytestmark = pytest.mark.usefixtures("bound_db_factory")


class TestGenerationTasks:
    async def test_schema8_task_rejects_unclaimed_bound_script_before_provider(self, tmp_path, monkeypatch):
        pm, project_path = seed_real_task_project(tmp_path, register_script=False)
        fake_generator = FakeGenerator(project_path)
        use_project_manager(monkeypatch, pm)
        use_generation_context(monkeypatch, fake_resolve_ctx(fake_generator))

        mutate_script_json(
            project_path,
            lambda s: s["segments"][0].__setitem__(
                "generated_assets", {"storyboard_image": "storyboards/scene_E1S01.png"}
            ),
        )
        register_stale_visual_claim(
            project_path, ArtifactKey.episode_storyboard(1, "E1S01"), "storyboards/scene_E1S01.png"
        )
        with pytest.raises(ValueError, match="episode script is not registered"):
            await generation_tasks.execute_video_task(
                "demo",
                "E1S01",
                {
                    "script_file": "episode_1.json",
                    "prompt": {"action": "跑", "camera_motion": "Static", "dialogue": []},
                },
            )
        assert fake_generator.video_calls == []

    def test_grid_completion_serializes_manifest_registration_with_schema_activation(self, tmp_path):
        from lib.artifacts.artifact_activation import activate_artifact_target_state
        from lib.artifacts.formal_write import project_metadata_lock
        from lib.artifacts.version_manager import VersionManager
        from lib.script.grid.grid_manager import GridManager
        from lib.script.grid.models import GridGeneration

        _pm, project_path = seed_real_task_project(
            tmp_path,
            project_overrides={"schema_version": CURRENT_PROJECT_SCHEMA_VERSION - 1},
            register_script=False,
        )
        grid = GridGeneration.create(
            episode=1,
            script_file="episode_1.json",
            scene_ids=["E1S01"],
            rows=1,
            cols=1,
            grid_size="grid_1",
            provider="test",
            model="test",
            video_aspect_ratio="9:16",
        )
        grid.status = "generating"
        manager = GridManager(project_path)
        manager.save(grid)
        staged = project_path / "grids" / f".{grid.id}.staged.png"
        staged.write_bytes(b"paid-grid")
        current = manager.image_path(grid.id)
        basis = ArtifactBasis.build("test/grid", kind_version=1, inputs={"grid": grid.id})
        outcomes = []
        commit = formal_image_commit.grid_formal_image_callback(
            project_path=project_path,
            grid_manager=manager,
            grid=grid,
            resource_id=grid.id,
            prompt="grid",
            versions=VersionManager(project_path),
            task_id=None,
            basis=basis,
            outcome_box=outcomes,
        )

        activation_started = threading.Event()
        activation_done = threading.Event()
        writer_started = threading.Event()
        writer_done = threading.Event()
        failures: list[BaseException] = []

        def _activate() -> None:
            activation_started.set()
            try:
                activate_artifact_target_state(
                    project_path,
                    bump_schema=True,
                    target_schema_version=CURRENT_PROJECT_SCHEMA_VERSION,
                )
            except Exception as exc:
                failures.append(exc)
            finally:
                activation_done.set()

        def _complete_grid() -> None:
            writer_started.set()
            try:
                commit(staged, current, {})
            except Exception as exc:
                failures.append(exc)
            finally:
                writer_done.set()

        activation_thread = threading.Thread(target=_activate)
        with project_metadata_lock(project_path):
            activation_thread.start()
            assert activation_started.wait(timeout=5)
            assert not activation_done.wait(timeout=0.2), "清单激活没有在项目元数据锁上排队"
        activation_thread.join(timeout=5)

        writer_thread = threading.Thread(target=_complete_grid)
        with project_metadata_lock(project_path):
            writer_thread.start()
            assert writer_started.wait(timeout=5)
            assert not writer_done.wait(timeout=0.2), "形式产物提交没有在项目元数据锁上排队"
        writer_thread.join(timeout=5)

        assert not activation_thread.is_alive()
        assert not writer_thread.is_alive()
        assert failures == []
        assert (
            json.loads((project_path / "project.json").read_text(encoding="utf-8"))["schema_version"]
            == CURRENT_PROJECT_SCHEMA_VERSION
        )
        entry = ProjectArtifactManifestAdapter(project_path).get_entry(ArtifactKey.episode_grid(1, grid.id))
        assert entry is not None
        assert entry.basis_digest == basis.digest

    async def test_formal_image_commit_requires_the_exact_selected_version_record(self, tmp_path, monkeypatch):
        pm, project_path = seed_real_task_project(tmp_path)
        current = project_path / "characters" / "Alice.png"
        staged = project_path / "characters" / ".Alice.stage.png"

        class _IncompleteVersions:
            def __init__(self):
                self.versions = self

            async def generate_image_async(self, **kwargs):
                version = await stage_and_commit(kwargs["commit_formal_output"], staged, current, b"generated", {})
                return current, version

            def commit_staged_version(self, **kwargs):
                kwargs["current_file"].write_bytes(kwargs["staged_file"].read_bytes())
                kwargs["on_commit"]()
                return 2

            def get_current_version(self, resource_type, resource_id):
                return 2

            def get_versions(self, resource_type, resource_id):
                return {"versions": [{"version": 1, "created_at": "2026-01-01T00:00:00Z"}]}

        use_project_manager(monkeypatch, pm)
        use_generation_context(monkeypatch, fake_resolve_ctx(_IncompleteVersions()))
        skip_artifact_registration(monkeypatch)

        with pytest.raises(RuntimeError, match="creation timestamp"):
            await generation_tasks.execute_character_task("demo", "Alice", {})

    async def test_asset_sheet_registers_generation_frozen_basis_when_definition_changes_in_flight(
        self, tmp_path, monkeypatch
    ):
        from lib.artifacts.visual_artifact_provenance import VisualReference, build_asset_sheet_visual_basis

        pm, project_path = seed_real_task_project(tmp_path)
        fake_generator = FakeGenerator(project_path)
        captured: list[ArtifactBasis] = []
        original_generate = fake_generator.generate_image_async

        async def _generate(**kwargs):
            # Mutate disk AFTER prompt freeze and BEFORE commit_formal_output runs.
            await asyncio.to_thread(
                mutate_project_json,
                project_path,
                lambda p: p["characters"]["Alice"].__setitem__("description", "latest definition"),
            )
            return await original_generate(**kwargs)

        fake_generator.generate_image_async = _generate
        use_project_manager(monkeypatch, pm)
        use_generation_context(monkeypatch, fake_resolve_ctx(fake_generator))

        def _register(*_args, **kwargs):
            captured.append(kwargs["basis"])
            return True

        monkeypatch.setattr(formal_image_commit, "register_task_current_resource_artifact", _register)

        await generation_tasks.execute_character_task("demo", "Alice", {}, task_id="character-task")

        references = (
            VisualReference(
                path=project_path / "characters" / "refs" / "Alice-ref.png",
                role="source",
                logical_type="character",
                logical_id="Alice",
                kind="original",
            ),
        )
        expected = build_asset_sheet_visual_basis(
            asset_type="character",
            asset_id="Alice",
            description="hero",
            style="Anime",
            style_description="cinematic",
            aspect_ratio="16:9",
            references=references,
        )
        latest = build_asset_sheet_visual_basis(
            asset_type="character",
            asset_id="Alice",
            description="latest definition",
            style="Anime",
            style_description="cinematic",
            aspect_ratio="16:9",
            references=references,
        )
        assert captured == [expected]
        assert captured[0].digest != latest.digest

    async def test_formal_image_version_records_complete_frozen_basis_evidence(self, tmp_path, monkeypatch):
        from lib.artifacts.version_manager import VersionManager
        from lib.artifacts.visual_artifact_provenance import build_asset_sheet_visual_basis
        from lib.generation.media_generator import task_image_staging_path
        from lib.project.project_manager import ProjectManager

        pm = ProjectManager(tmp_path / "projects")
        pm.create_project("demo")
        pm.create_project_metadata("demo", "Demo", "Anime", "narration")
        pm.add_character("demo", "Alice", "queued definition")
        project_path = pm.get_project_path("demo")
        current = project_path / "characters" / "Alice.png"
        current.parent.mkdir(parents=True, exist_ok=True)
        version_manager = VersionManager(project_path)

        class _Generator:
            versions = version_manager

            async def generate_image_async(self, **kwargs):
                staged = task_image_staging_path(current, kwargs["task_id"] or "inline-test")
                version = await stage_and_commit(
                    kwargs["commit_formal_output"], staged, current, b"generated-sheet", {"aspect_ratio": "16:9"}
                )
                return current, version

        use_project_manager(monkeypatch, pm)
        use_generation_context(monkeypatch, fake_resolve_ctx(_Generator()))
        skip_artifact_registration(monkeypatch)

        result = await generation_tasks.execute_character_task("demo", "Alice", {})

        record = next(
            item
            for item in version_manager.get_versions("characters", "Alice")["versions"]
            if item["version"] == result["version"]
        )
        project = pm.load_project("demo")
        expected = build_asset_sheet_visual_basis(
            asset_type="character",
            asset_id="Alice",
            description="queued definition",
            style=str(project.get("style") or ""),
            style_description=str(project.get("style_description") or ""),
            aspect_ratio="16:9",
        )
        assert ArtifactBasis.from_evidence_dict(record["artifact_image_basis"]) == expected

    async def test_asset_generation_registration_failure_never_exposes_uncommitted_image(self, tmp_path, monkeypatch):
        from lib.artifacts.version_manager import VersionManager
        from lib.generation.media_generator import task_image_staging_path
        from lib.project.project_manager import ProjectManager

        pm = ProjectManager(tmp_path / "projects")
        pm.create_project("demo")
        pm.create_project_metadata("demo", "Demo", "Anime", "narration")
        pm.add_character("demo", "Alice", "queued definition")
        project_path = pm.get_project_path("demo")
        current = project_path / "characters" / "Alice.png"
        current.parent.mkdir(parents=True, exist_ok=True)
        current.write_bytes(b"old-sheet")
        versions = VersionManager(project_path)
        old_version = versions.add_version("characters", "Alice", "old", source_file=current)

        class _Generator:
            def __init__(self):
                self.versions = versions

            async def generate_image_async(self, **kwargs):
                assert kwargs["formal_output"] is True
                staged = task_image_staging_path(current, kwargs["task_id"])
                version = await stage_and_commit(
                    kwargs["commit_formal_output"], staged, current, b"new-sheet", {"aspect_ratio": "16:9"}
                )
                return current, version

        use_project_manager(monkeypatch, pm)
        use_generation_context(monkeypatch, fake_resolve_ctx(_Generator()))
        monkeypatch.setattr(
            formal_image_commit,
            "register_task_current_resource_artifact",
            lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("manifest commit failed")),
        )

        with pytest.raises(RuntimeError, match="manifest commit failed"):
            await generation_tasks.execute_character_task("demo", "Alice", {}, task_id="character-task")

        assert current.read_bytes() == b"old-sheet"
        assert versions.get_current_version("characters", "Alice") == old_version
        assert pm.load_project("demo")["characters"]["Alice"].get("character_sheet") == ""


async def test_frozen_generation_input_cleans_snapshots_when_cancelled_during_freeze():
    """取消落在线程里冻结的那一程：冻结完成后照样回收参考图快照，不进入正文。"""
    freezing = threading.Event()
    release = threading.Event()
    cleaned: list[bool] = []
    entered: list[bool] = []

    class _References:
        async def acleanup(self) -> None:
            cleaned.append(True)

    class _Frozen:
        references = _References()

    def _freeze() -> FrozenGenerationInput:
        freezing.set()
        release.wait(5)
        return cast(FrozenGenerationInput, _Frozen())

    async def _use() -> None:
        async with formal_image_commit.frozen_generation_input(_freeze):
            entered.append(True)

    task = asyncio.create_task(_use())
    await asyncio.to_thread(freezing.wait, 5)
    task.cancel()
    await asyncio.sleep(0)
    release.set()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert cleaned == [True]
    assert entered == []
