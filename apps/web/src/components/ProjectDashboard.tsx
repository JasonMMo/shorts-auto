import type { Project } from "../types";
import { STATE_ICON, STATE_LABEL, type WorkflowItem, type WorkflowStepId } from "./ProjectWorkflow";

interface ProjectDashboardProps {
  readonly projects: readonly Project[];
  readonly selectedProjectId: string | null;
  readonly onCreateProject: () => void;
  readonly onSelectProject: (project: Project) => void;
  readonly onDeleteProject?: (projectId: string) => void;
  /** 선택된 프로젝트 아래에 펼쳐지는 Production pipeline 서브메뉴 */
  readonly pipelineItems?: readonly WorkflowItem[];
  readonly selectedStepId?: WorkflowStepId;
  readonly onSelectStep?: (id: WorkflowStepId) => void;
}

export function ProjectDashboard({
  projects,
  selectedProjectId,
  onCreateProject,
  onSelectProject,
  onDeleteProject,
  pipelineItems,
  selectedStepId,
  onSelectStep
}: ProjectDashboardProps) {
  return (
    <section className="dashboard" aria-label="Projects">
      <header className="project-hero project-hero--compact">
        <button className="primary-button" onClick={onCreateProject} type="button">
          + New Project
        </button>
      </header>

      <div className="project-list" role="list">
        {projects.length === 0 ? (
          <p className="empty-state">No projects yet.</p>
        ) : (
          projects.map((project) => {
            const isSelected = project.project_id === selectedProjectId;
            return (
              <div className="project-list-group" key={project.project_id}>
                <div className="project-list-row">
                  <button
                    className="project-list-item"
                    aria-current={isSelected ? "page" : undefined}
                    aria-expanded={isSelected && pipelineItems ? true : undefined}
                    onClick={() => onSelectProject(project)}
                    type="button"
                  >
                    <strong>{project.display_name}</strong>
                    <span>{project.current_step}</span>
                  </button>
                  {onDeleteProject ? (
                    <button
                      className="project-delete-btn"
                      onClick={(e) => {
                        e.stopPropagation();
                        onDeleteProject(project.project_id);
                      }}
                      type="button"
                      title="프로젝트 삭제"
                      aria-label={`${project.display_name} 삭제`}
                    >
                      🗑️
                    </button>
                  ) : null}
                </div>

                {isSelected && pipelineItems && onSelectStep ? (
                  <nav className="pipeline-nav" aria-label={`${project.display_name} Production pipeline`}>
                    <p className="pipeline-nav__title">Production pipeline</p>
                    <ol>
                      {pipelineItems.map((item, index) => (
                        <li key={item.id}>
                          <button
                            type="button"
                            className={[
                              "pipeline-nav__item",
                              `pipeline-nav__item--${item.state}`,
                              item.id === selectedStepId ? "pipeline-nav__item--selected" : ""
                            ]
                              .filter(Boolean)
                              .join(" ")}
                            aria-current={item.id === selectedStepId ? "step" : undefined}
                            onClick={() => onSelectStep(item.id)}
                          >
                            <span className="pipeline-nav__num">{index + 1}</span>
                            <span className="pipeline-nav__name">
                              {item.name}
                              {item.isActive ? <em> · 현재</em> : null}
                            </span>
                            <span className="pipeline-nav__state" title={STATE_LABEL[item.state]}>
                              {STATE_ICON[item.state]}
                              <span className="visually-hidden">{STATE_LABEL[item.state]}</span>
                            </span>
                          </button>
                        </li>
                      ))}
                    </ol>
                  </nav>
                ) : null}
              </div>
            );
          })
        )}
      </div>
    </section>
  );
}
