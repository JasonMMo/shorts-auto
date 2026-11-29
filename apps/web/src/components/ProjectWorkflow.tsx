import type { StepName, StepStatus } from "../types";

export type WorkflowStepId =
  | "reference"
  | "extract-audio"
  | "stt"
  | "analysis"
  | "candidates"
  | "script"
  | "production"
  | "render"
  | "youtube";

export type WorkflowState = "waiting" | "running" | "succeeded" | "failed";

export interface WorkflowItem {
  readonly id: WorkflowStepId;
  readonly name: string;
  readonly state: WorkflowState;
  readonly message: string;
  readonly isActive: boolean;
}

export interface WorkflowInput {
  readonly currentStep: StepName;
  readonly stepStatuses: readonly StepStatus[];
  readonly hasAudio?: boolean;
  readonly isAudioBusy?: boolean;
  readonly isSttBusy?: boolean;
  readonly isAnalysisBusy?: boolean;
  readonly hasAnalysis?: boolean;
  readonly hasSelectedReference?: boolean;
  readonly hasFinalVideo?: boolean;
  readonly hasUploadMeta?: boolean;
}

export const STATE_LABEL: Record<WorkflowState, string> = {
  waiting: "대기",
  running: "진행 중",
  succeeded: "완료",
  failed: "실패"
};

export const STATE_ICON: Record<WorkflowState, string> = {
  waiting: "○",
  running: "◐",
  succeeded: "✓",
  failed: "!"
};

/** 프로젝트의 현재 단계(StepName)를 9단계 파이프라인 id로 변환한다. */
export function stepIdForCurrentStep(currentStep: StepName, hasAudio: boolean): WorkflowStepId {
  switch (currentStep) {
    case "Reference":
      return "reference";
    case "STT":
      return hasAudio ? "stt" : "extract-audio";
    case "Analysis":
      return "analysis";
    case "Candidates":
      return "candidates";
    case "Script":
      return "script";
    case "Production":
      return "production";
    default:
      return "render";
  }
}

export function buildWorkflowItems({
  currentStep,
  stepStatuses,
  hasAudio = false,
  isAudioBusy = false,
  isSttBusy = false,
  isAnalysisBusy = false,
  hasAnalysis = false,
  hasSelectedReference = false,
  hasFinalVideo = false,
  hasUploadMeta = false
}: WorkflowInput): WorkflowItem[] {
  const statusesByName = new Map(stepStatuses.map((status) => [status.name, status]));
  const referenceStatus = statusesByName.get("Reference");
  const sttStatus = statusesByName.get("STT");
  const analysisStatus = statusesByName.get("Analysis");
  const activeId = stepIdForCurrentStep(currentStep, hasAudio);

  const later = (["Candidates", "Script", "Production", "Render"] as const).map((step): WorkflowItem => {
    const status = statusesByName.get(step);
    let state = (status?.state ?? "waiting") as WorkflowState;
    if (step === "Candidates" && status?.message?.startsWith("Ready to generate")) {
      state = "waiting";
    }
    if (step === "Render" && hasFinalVideo && state !== "running") {
      state = "succeeded";
    }
    const id = step.toLowerCase() as WorkflowStepId;
    return { id, name: step, state, message: status?.message || "", isActive: activeId === id };
  });

  return [
    {
      id: "reference",
      name: "Reference",
      state: referenceStatus?.state ?? "waiting",
      message:
        referenceStatus?.message || (referenceStatus?.state === "succeeded" ? "Reference selected." : "Select a reference."),
      isActive: activeId === "reference"
    },
    {
      id: "extract-audio",
      name: "Extract Audio",
      state: isAudioBusy ? "running" : hasAudio ? "succeeded" : "waiting",
      message: isAudioBusy
        ? "Extracting reference audio..."
        : hasAudio
        ? "Reference audio extracted."
        : hasSelectedReference
        ? "Ready to extract audio."
        : "Waiting for reference selection.",
      isActive: activeId === "extract-audio"
    },
    {
      id: "stt",
      name: "STT",
      state:
        isSttBusy || sttStatus?.state === "running" ? "running" : sttStatus?.state === "succeeded" ? "succeeded" : "waiting",
      message: isSttBusy
        ? "Running local Whisper STT..."
        : sttStatus?.message ||
          (sttStatus?.state === "succeeded"
            ? "Reference STT complete."
            : hasAudio
            ? "Ready for STT."
            : "Waiting for audio extraction."),
      isActive: activeId === "stt"
    },
    {
      id: "analysis",
      name: "Analysis",
      state: isAnalysisBusy
        ? "running"
        : hasAnalysis || analysisStatus?.state === "succeeded"
        ? "succeeded"
        : analysisStatus?.state === "running" && analysisStatus?.message !== "Reference script is ready for analysis."
        ? "running"
        : "waiting",
      message: isAnalysisBusy
        ? "Analyzing reference script..."
        : hasAnalysis || analysisStatus?.state === "succeeded"
        ? analysisStatus?.message || "Reference analysis complete."
        : analysisStatus?.message || "Reference script is ready for analysis.",
      isActive: activeId === "analysis"
    },
    ...later,
    {
      id: "youtube",
      name: "YouTube 업로드",
      state: hasUploadMeta ? "succeeded" : "waiting",
      message: hasUploadMeta
        ? "업로드 정보 저장됨."
        : hasFinalVideo
        ? "제목·설명·태그를 확인하세요."
        : "렌더 완료 후 작성합니다.",
      isActive: false
    }
  ];
}

interface ProjectWorkflowProps {
  readonly items: readonly WorkflowItem[];
  readonly selectedStepId: WorkflowStepId;
  readonly onSelectStep: (id: WorkflowStepId) => void;
}

/** 메인 영역 상단의 가로 진행 상태 바. 각 단계를 눌러 이동할 수 있다. */
export function ProjectWorkflow({ items, selectedStepId, onSelectStep }: ProjectWorkflowProps) {
  const done = items.filter((i) => i.state === "succeeded").length;
  const current = items.find((i) => i.isActive);

  return (
    <nav className="workflow-bar" aria-label="Production pipeline 진행 상태">
      <div className="workflow-bar__summary">
        <strong>Workflow</strong>
        <span>
          {done}/{items.length} 완료{current ? ` · 프로젝트 현재 단계: ${current.name}` : ""}
        </span>
      </div>
      <ol className="workflow-bar__list">
        {items.map((item, index) => (
          <li key={item.id}>
            <button
              type="button"
              className={[
                "workflow-chip",
                `workflow-chip--${item.state}`,
                item.id === selectedStepId ? "workflow-chip--selected" : "",
                item.isActive ? "workflow-chip--current" : ""
              ]
                .filter(Boolean)
                .join(" ")}
              aria-current={item.id === selectedStepId ? "step" : undefined}
              title={`${index + 1}. ${item.name} — ${STATE_LABEL[item.state]}${item.message ? `\n${item.message}` : ""}`}
              onClick={() => onSelectStep(item.id)}
            >
              <span className="workflow-chip__icon" aria-hidden="true">
                {item.state === "succeeded" ? STATE_ICON.succeeded : index + 1}
              </span>
              <span className="workflow-chip__name">{item.name}</span>
              <span className="visually-hidden">{STATE_LABEL[item.state]}</span>
            </button>
          </li>
        ))}
      </ol>
    </nav>
  );
}
