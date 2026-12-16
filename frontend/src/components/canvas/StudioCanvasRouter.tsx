import { useCallback } from "react";
import { Route, Switch } from "wouter";
import { useTranslation } from "react-i18next";
import { useProjectsStore } from "@/stores/projects-store";
import { useActiveResourceIds } from "@/stores/tasks-store";
import { useAppStore } from "@/stores/app-store";
import { errMsg } from "@/utils/async";
import { stripScriptsPrefix } from "@/utils/tasks/task-target";
import { previewAspect } from "@/utils/preview-aspect";
import { enqueueCharacter, enqueueScene, enqueueProduct, enqueueProp } from "@/actions/generation";
import { refreshAfterWrite } from "./shared/refreshAfterWrite";
import { CharactersPage } from "./lorebook/CharactersPage";
import { ScenesPage } from "./lorebook/ScenesPage";
import { PropsPage } from "./lorebook/PropsPage";
import { ProductsPage } from "./lorebook/ProductsPage";
import { EditTimelineView } from "./edit/EditTimelineView";
import { EditTimelineEmptyState } from "./edit-render/EditTimelineEmptyState";
import { RenderButton } from "./edit-render/RenderButton";
import {
  WORKSPACE_ROUTE_CHARACTERS, WORKSPACE_ROUTE_SCENES, WORKSPACE_ROUTE_PROPS, WORKSPACE_ROUTE_PRODUCTS,
} from "@/app-routes";

export function StudioCanvasRouter() {
  const { t } = useTranslation("dashboard");
  const { currentProjectData, currentProjectName, currentScripts } = useProjectsStore();
  const generatingCharacterNames = useActiveResourceIds("character", currentProjectName);
  const generatingSceneNames = useActiveResourceIds("scene", currentProjectName);
  const generatingPropNames = useActiveResourceIds("prop", currentProjectName);
  const generatingProductNames = useActiveResourceIds("product", currentProjectName);

  const refreshAfterAction = useCallback(
    async (): Promise<boolean> =>
      currentProjectName ? (await refreshAfterWrite(currentProjectName, t)) === "success" : false,
    [currentProjectName, t],
  );

  const handleGenerateCharacter = useCallback(async (name: string) => {
    if (!currentProjectName) return;
    try {
      await enqueueCharacter(currentProjectName, name);
    } catch (err) {
      useAppStore.getState().pushToast(t("submit_failed", { message: errMsg(err) }), "error");
    }
  }, [currentProjectName, t]);

  const handleGenerateScene = useCallback(async (name: string) => {
    if (!currentProjectName) return;
    try {
      await enqueueScene(currentProjectName, name);
    } catch (err) {
      useAppStore.getState().pushToast(t("submit_failed", { message: errMsg(err) }), "error");
    }
  }, [currentProjectName, t]);

  const handleGenerateProp = useCallback(async (name: string) => {
    if (!currentProjectName) return;
    try {
      await enqueueProp(currentProjectName, name);
    } catch (err) {
      useAppStore.getState().pushToast(t("submit_failed", { message: errMsg(err) }), "error");
    }
  }, [currentProjectName, t]);

  const handleGenerateProduct = useCallback(async (name: string) => {
    if (!currentProjectName) return;
    try {
      await enqueueProduct(currentProjectName, name);
    } catch (err) {
      useAppStore.getState().pushToast(t("submit_failed", { message: errMsg(err) }), "error");
    }
  }, [currentProjectName, t]);

  const handleRestoreAsset = refreshAfterAction;

  const handleGenerateCharacterVoid = useCallback((...args: Parameters<typeof handleGenerateCharacter>) => {
    void handleGenerateCharacter(...args).catch(console.error);
  }, [handleGenerateCharacter]);
  const handleGenerateSceneVoid = useCallback((...args: Parameters<typeof handleGenerateScene>) => {
    void handleGenerateScene(...args).catch(console.error);
  }, [handleGenerateScene]);
  const handleGeneratePropVoid = useCallback((...args: Parameters<typeof handleGenerateProp>) => {
    void handleGenerateProp(...args).catch(console.error);
  }, [handleGenerateProp]);
  const handleGenerateProductVoid = useCallback((...args: Parameters<typeof handleGenerateProduct>) => {
    void handleGenerateProduct(...args).catch(console.error);
  }, [handleGenerateProduct]);

  if (!currentProjectData || !currentProjectName) return null;
  return (
    <Switch>
      <Route path={`/${WORKSPACE_ROUTE_CHARACTERS}`}>
        <CharactersPage
          key={currentProjectName}
          projectName={currentProjectName}
          characters={currentProjectData?.characters ?? {}}
          readOnly={false}
          onGenerateCharacter={handleGenerateCharacterVoid}
          onRestoreCharacterVersion={handleRestoreAsset}
          onRefreshProject={refreshAfterAction}
          generatingCharacterNames={generatingCharacterNames}
        />
      </Route>

      <Route path={`/${WORKSPACE_ROUTE_SCENES}`}>
        <ScenesPage
          key={currentProjectName}
          projectName={currentProjectName}
          scenes={currentProjectData?.scenes ?? {}}
          readOnly={false}
          onGenerateScene={handleGenerateSceneVoid}
          onRestoreSceneVersion={handleRestoreAsset}
          onRefreshProject={refreshAfterAction}
          generatingSceneNames={generatingSceneNames}
        />
      </Route>

      <Route path={`/${WORKSPACE_ROUTE_PROPS}`}>
        <PropsPage
          key={currentProjectName}
          projectName={currentProjectName}
          props={currentProjectData?.props ?? {}}
          readOnly={false}
          onGenerateProp={handleGeneratePropVoid}
          onRestorePropVersion={handleRestoreAsset}
          onRefreshProject={refreshAfterAction}
          generatingPropNames={generatingPropNames}
        />
      </Route>

      <Route path={`/${WORKSPACE_ROUTE_PRODUCTS}`}>
        <ProductsPage
          key={currentProjectName}
          projectName={currentProjectName}
          products={currentProjectData?.products ?? {}}
          readOnly={false}
          onGenerateProduct={handleGenerateProductVoid}
          onRestoreProductVersion={handleRestoreAsset}
          onRefreshProject={refreshAfterAction}
          generatingProductNames={generatingProductNames}
        />
      </Route>

      <Route path="/episodes/:episodeId">
        {(params) => {
          const epNum = parseInt(params.episodeId, 10);
          const episode = currentProjectData?.episodes?.find((e) => e.episode === epNum);
          const scriptFile = episode?.script_file ? stripScriptsPrefix(episode.script_file) : undefined;
          const script = scriptFile ? (currentScripts[scriptFile] ?? null) : null;
          if (!episode || !script) return <p className="p-4">{t("loading_placeholder")}</p>;
          const narration = currentProjectData.narration_delivery === "use_tts";
          return (
            <EditTimelineView
              key={currentProjectName + "-" + epNum}
              projectName={currentProjectName}
              episode={epNum}
              script={script}
              aspect={previewAspect(currentProjectData)}
              ttsNarration={narration}
              renderActions={({ timelineId, timelineName, issues, showIssues }) =>
                issues === null ? null : (
                  <RenderButton
                    projectName={currentProjectName}
                    timelineId={timelineId}
                    timelineName={timelineName}
                    issues={issues}
                    narrationAvailable={narration}
                    onShowIssues={showIssues}
                  />
                )
              }
              renderEmptyState={({ reload }) => (
                <EditTimelineEmptyState projectName={currentProjectName} episode={epNum} onCreated={reload} />
              )}
            />
          );
        }}
      </Route>
    </Switch>
  );
}
