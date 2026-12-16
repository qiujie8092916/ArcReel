import { useLocation } from "wouter";
import { useTranslation } from "react-i18next";
import { useTaskRefresh } from "@/hooks/useTaskRefresh";
import { useProjectEventsSSE } from "@/hooks/useProjectEventsSSE";
import { useProjectsStore } from "@/stores/projects-store";
import { StudioCanvasRouter } from "@/components/canvas/StudioCanvasRouter";
import { AgentCopilot } from "@/components/copilot/AgentCopilot";
import { UsageRecordsSection } from "@/components/usage/UsageRecordsSection";
import { TaskFailureListener } from "./TaskFailureListener";

export function ShortTools({ projectName }: { projectName: string }) {
  const { t } = useTranslation("dashboard");
  const [path] = useLocation();
  const data = useProjectsStore((s) =>
    s.currentProjectName === projectName ? s.currentProjectData : null,
  );
  useProjectEventsSSE(projectName);
  useTaskRefresh(projectName, path !== "/usage");
  const timeline = /^\/episodes\/[1-9]\d*$/.test(path);
  const asset = ["/characters", "/products", "/scenes", "/props"].includes(path);
  const home = "/shorts/index.html?project=" + encodeURIComponent(projectName);
  return (
    <div className="flex h-dvh flex-col overflow-hidden bg-background text-foreground">
      <TaskFailureListener projectName={projectName} />
      <header className="flex h-14 shrink-0 items-center gap-4 border-b border-border px-5">
        <a href={home} className="font-medium text-primary hover:underline">
          ← {t("short_video_studio")}
        </a>
        <span className="min-w-0 truncate text-sm text-muted-foreground">{data?.title}</span>
      </header>
      {path === "/assistant" ? (
        <main className="@container/agent mx-auto min-h-0 w-full max-w-5xl flex-1">
          {data && <AgentCopilot standalone />}
        </main>
      ) : path === "/usage" ? (
        <main className="min-h-0 flex-1 overflow-auto p-5">
          <UsageRecordsSection />
        </main>
      ) : timeline || asset ? (
        <main className="flex min-h-0 flex-1 flex-col overflow-hidden">
          <StudioCanvasRouter />
        </main>
      ) : (
        <a className="p-6 text-primary" href={home}>
          {t("short_video_studio")}
        </a>
      )}
      <footer className="border-t border-border px-5 py-2 text-xs text-muted-foreground">
        <a href="https://github.com/ArcReel/ArcReel" rel="noreferrer">
          Powered by ArcReel — https://github.com/ArcReel/ArcReel
        </a>
      </footer>
    </div>
  );
}
