import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { buildWorkflowItems, ProjectWorkflow } from "../src/components/ProjectWorkflow";
import type { StepStatus } from "../src/types";

const stepStatuses: readonly StepStatus[] = [
  { name: "Reference", state: "succeeded", message: "Reference selected" },
  { name: "STT", state: "succeeded", message: "Transcript ready" },
  { name: "Analysis", state: "running", message: "Finding hooks" },
  { name: "Candidates", state: "waiting", message: "" },
  { name: "Script", state: "waiting", message: "" },
  { name: "Production", state: "waiting", message: "" },
  { name: "Render", state: "waiting", message: "" }
];

describe("buildWorkflowItems", () => {
  it("builds nine pipeline steps with YouTube upload last and marks the current step", () => {
    const items = buildWorkflowItems({ currentStep: "Analysis", stepStatuses, hasAudio: true });

    expect(items.map((i) => i.name)).toEqual([
      "Reference",
      "Extract Audio",
      "STT",
      "Analysis",
      "Candidates",
      "Script",
      "Production",
      "Render",
      "YouTube 업로드"
    ]);
    expect(items.filter((i) => i.isActive).map((i) => i.id)).toEqual(["analysis"]);
    expect(items[0]).toMatchObject({ state: "succeeded", message: "Reference selected" });
    expect(items[3]).toMatchObject({ state: "running", message: "Finding hooks" });
  });

  it("marks render and upload steps from final video and saved upload meta", () => {
    const items = buildWorkflowItems({ currentStep: "Render", stepStatuses, hasFinalVideo: true, hasUploadMeta: true });

    expect(items.find((i) => i.id === "render")?.state).toBe("succeeded");
    expect(items.find((i) => i.id === "youtube")?.state).toBe("succeeded");
  });
});

describe("ProjectWorkflow", () => {
  afterEach(() => {
    cleanup();
  });

  it("highlights the selected step and reports clicks", () => {
    const items = buildWorkflowItems({ currentStep: "Analysis", stepStatuses, hasAudio: true });
    const onSelectStep = vi.fn();
    render(<ProjectWorkflow items={items} onSelectStep={onSelectStep} selectedStepId="script" />);

    expect(screen.getByRole("button", { name: /Script/ })).toHaveAttribute("aria-current", "step");
    fireEvent.click(screen.getByRole("button", { name: /Render/ }));
    expect(onSelectStep).toHaveBeenCalledWith("render");
  });
});
