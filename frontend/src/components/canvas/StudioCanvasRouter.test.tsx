import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Router } from "wouter";
import { memoryLocation } from "wouter/memory-location";
import { useProjectsStore } from "@/stores/projects-store";
import { StudioCanvasRouter } from "./StudioCanvasRouter";

vi.mock("./lorebook/CharactersPage", () => ({ CharactersPage: () => <p>Characters</p> }));
vi.mock("./lorebook/ProductsPage", () => ({ ProductsPage: () => <p>Products</p> }));
vi.mock("./lorebook/ScenesPage", () => ({ ScenesPage: () => <p>Scenes</p> }));
vi.mock("./lorebook/PropsPage", () => ({ PropsPage: () => <p>Props</p> }));
vi.mock("./edit/EditTimelineView", () => ({
  EditTimelineView: ({ episode }: { episode: number }) => <p>Timeline {episode}</p>,
}));

function show(path: string) {
  const { hook } = memoryLocation({ path });
  useProjectsStore.setState({
    currentProjectName: "sample",
    currentProjectData: {
      title: "Sample", content_mode: "ad", style: "", characters: {}, scenes: {}, props: {},
      episodes: [{ episode: 1, title: "Sample", script_file: "scripts/episode_1.json" }],
    },
    currentScripts: { "episode_1.json": { episode: 1, title: "Sample", content_mode: "ad", novel: { title: "", chapter: "" }, shots: [] } },
  });
  return render(<Router hook={hook}><StudioCanvasRouter /></Router>);
}

describe("short video tools", () => {
  it.each(["Characters", "Products", "Scenes", "Props"])("opens %s directly", (label) => {
    show("/" + label.toLowerCase());
    expect(screen.getByText(label)).toBeInTheDocument();
  });

  it("opens the editor without a script planning screen", () => {
    show("/episodes/1");
    expect(screen.getByText("Timeline 1")).toBeInTheDocument();
  });

  it.each(["/episodes", "/overview", "/grid"])("does not mount a series workspace at %s", (path) => {
    expect(show(path).container).toBeEmptyDOMElement();
  });
});
