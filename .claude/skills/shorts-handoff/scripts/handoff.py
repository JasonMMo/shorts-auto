"""shorts-handoff 도우미: 앱의 LLM 단계를 Claude Code 세션이 대신 처리한다.

앱 코드의 요청문 생성 함수와 응답 검증·저장 로직을 그대로 쓰고, LLM 호출 자리에만
세션이 쓴 답(JSON 파일)을 끼워 넣는다. 종량제 API(Anthropic·OpenAI)는 이 프로세스에서
생성 자체가 막혀 있다.

실행 (저장소 루트에서):
  python .claude/skills/shorts-handoff/scripts/handoff.py <명령> ...
  (필요한 패키지는 uv로 자동 준비된다)

명령:
  projects                                  프로젝트 목록과 단계 상태
  status   <id>                             한 프로젝트의 단계 상태와 handoff 결과 파일 유무
  request  <id> <kind> <out.md> [--feedback T] [--style S]
                                            요청문을 파일로 저장 (프로젝트 상태는 바꾸지 않음)
  respond  <id> <kind> <answer.json> [--feedback T] [--style S]
                                            답을 앱 로직으로 검증·저장. 검증 실패면 종료 코드 2
  select   <id> <candidate_id>              후보 선택 (최종 대본 전 필수, 무료)

kind: analysis | candidates | final | scenes
"""
from __future__ import annotations

import argparse
import warnings
import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
API_DIR = REPO / "apps" / "api"
KINDS = ("analysis", "candidates", "final", "scenes")
RESULT_FILES = {
    "analysis": ["reference_analysis.json", "reference_analysis.md"],
    "candidates": ["candidates.json"],
    "final": ["final_script.md", "final_script_state.json"],
    "scenes": ["concept_kit.json", "video_scenes.json"],
}


def _bootstrap() -> None:
    """API 서버(`pnpm dev:api`)와 같은 uv 환경에서 다시 실행한다.

    전역 파이썬의 fastapi·starlette 버전은 앱과 맞지 않을 수 있어서 항상 고정 버전을 쓴다.
    """
    if os.environ.get("SHORTS_HANDOFF_UV"):
        return
    env = dict(os.environ, SHORTS_HANDOFF_UV="1", PYTHONIOENCODING="utf-8")
    cmd = ["uv", "run", "--quiet", "--with-requirements", str(API_DIR / "requirements.txt"),
           "python", str(Path(__file__).resolve()), *sys.argv[1:]]
    sys.exit(subprocess.run(cmd, cwd=API_DIR, env=env).returncode)


warnings.filterwarnings("ignore", category=DeprecationWarning)
_bootstrap()
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(API_DIR))


# ---- 종량제 API 차단 -------------------------------------------------------
class PaidApiBlocked(RuntimeError):
    pass


def _block(*_a, **_k):
    raise PaidApiBlocked("shorts-handoff: 종량제 API 호출은 막혀 있습니다.")


def _install_paid_api_guard() -> None:
    try:
        import anthropic
        anthropic.Anthropic = _block  # type: ignore[assignment]
        anthropic.AsyncAnthropic = _block  # type: ignore[assignment]
    except ImportError:
        pass
    try:
        import openai
        openai.OpenAI = _block  # type: ignore[assignment]
        openai.AsyncOpenAI = _block  # type: ignore[assignment]
    except ImportError:
        pass
    import app.core.llm as llm
    llm.create_claude_client = _block  # type: ignore[assignment]
    llm.create_llm_client = _block  # type: ignore[assignment]


_install_paid_api_guard()

from fastapi.testclient import TestClient  # noqa: E402

import app.production.service as prod  # noqa: E402
import app.scripts.router as scripts_router  # noqa: E402
from app.core.paths import find_repo_root  # noqa: E402
from app.core.settings import load_settings  # noqa: E402
from app.projects.service import read_project, save_project  # noqa: E402


class Captured(Exception):
    def __init__(self, prompt: str):
        super().__init__("prompt captured")
        self.prompt = prompt


def _answer_client_factory(answer: dict):
    """앱의 analysis_client_factory 자리에 들어가는 클라이언트. 세션이 쓴 답을 돌려준다."""

    class AnswerClient:
        def __init__(self, *_a, **_k):
            pass

        def analyze(self, prompt: str) -> dict:
            return answer

    return AnswerClient


def _settings():
    return load_settings(find_repo_root())


def _outputs() -> Path:
    root = find_repo_root()
    return root / _settings().output_dir


def _make_app(answer: dict | None = None):
    from app.main import create_app

    # 최종 대본 적용 때 앱이 자동으로 부르는 씬 생성(LLM)은 건너뛴다. scenes kind로 따로 처리한다.
    def _skip_scenes(*_a, **_k):
        raise PaidApiBlocked("scenes는 handoff의 scenes kind로 따로 적용합니다.")

    scripts_router.generate_concept_kit_and_video_scenes = _skip_scenes
    factory = _answer_client_factory(answer or {}) if answer is not None else _block
    return TestClient(create_app(analysis_client_factory=factory))


def _fail(msg: str, code: int = 1) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def _post(client: TestClient, url: str, body: dict) -> dict:
    r = client.post(url, json=body)
    if r.status_code >= 400:
        detail = r.json().get("detail", r.text) if r.headers.get("content-type", "").startswith("application/json") else r.text
        _fail(f"HTTP {r.status_code}: {detail}", 2 if r.status_code == 400 else 1)
    return r.json()


# ---- 요청문 만들기 ----------------------------------------------------------
def _scenes_prompt(project_path: Path, style: str) -> str:
    def capture_client(_settings):
        return object()

    def capture_json(_client, prompt, **_k):
        raise Captured(prompt)

    prod.create_llm_client = capture_client
    prod.claude_json = capture_json
    try:
        prod.generate_concept_kit_and_video_scenes(project_path, _settings(), visual_style_id=style)
    except Captured as c:
        return c.prompt
    _fail("요청문을 잡지 못했습니다.")
    return ""


def build_request(pid: str, kind: str, feedback: str, style: str) -> str:
    from app.references.analysis import build_analysis_prompt
    from app.scripts.files import read_script_state
    from app.scripts.generation import build_candidate_generation_prompt, build_final_script_prompt

    path = _outputs() / pid
    read_project(_outputs(), pid)
    ref_script = path / "reference_script.md"
    if kind == "analysis":
        if not ref_script.exists():
            _fail("reference_script.md가 없습니다. 먼저 STT를 끝내세요.", 3)
        return build_analysis_prompt(ref_script.read_text(encoding="utf-8"))
    if kind == "candidates":
        analysis = path / "reference_analysis.json"
        if not ref_script.exists() or not analysis.exists():
            _fail("레퍼런스 대본과 분석이 필요합니다. analysis를 먼저 적용하세요.", 3)
        return build_candidate_generation_prompt(
            ref_script.read_text(encoding="utf-8"), json.loads(analysis.read_text(encoding="utf-8")), feedback)
    if kind == "final":
        state = read_script_state(path)
        if state.selected_candidate is None:
            _fail("선택한 후보가 없습니다. select로 후보를 먼저 고르세요.", 3)
        return build_final_script_prompt(state.selected_candidate, feedback, current_final_script=state.final_script)
    if kind == "scenes":
        if not (path / "final_script.md").exists():
            _fail("final_script.md가 없습니다. final을 먼저 적용하세요.", 3)
        return _scenes_prompt(path, style)
    _fail(f"알 수 없는 kind: {kind}")
    return ""


# ---- 답 적용 -----------------------------------------------------------------
def apply_answer(pid: str, kind: str, answer: dict, feedback: str, style: str) -> None:
    base = f"/api/projects/{pid}"
    if kind == "scenes":
        _apply_scenes(pid, answer, style)
        return
    # 앱 엔드포인트는 분석 적용 전에 기존 분석 상태를 지운다. 검증 실패로 기존 결과를 잃지 않도록 먼저 확인한다.
    try:
        if kind == "analysis":
            from app.references.analysis import validate_reference_analysis
            validate_reference_analysis(answer)
        elif kind == "candidates":
            from app.scripts.generation import validate_candidate_payload
            validate_candidate_payload(answer)
    except Exception as exc:
        _fail(f"검증 실패 (프로젝트는 바뀌지 않음): {exc}", 2)
    client = _make_app(answer)
    if kind == "analysis":
        out = _post(client, f"{base}/reference/analyze", {})
        topics = out["analysis"].get("recommended_topics", [])
        print(f"분석 적용 완료. 추천 주제 {len(topics)}개")
    elif kind == "candidates":
        out = _post(client, f"{base}/scripts/candidates", {"feedback": feedback})
        for c in out["candidates"]:
            print(f"- {c['candidate_id']}: {c.get('title', '')} ({len(c.get('draft_script', ''))}자)")
    elif kind == "final":
        out = _post(client, f"{base}/scripts/finalize", {"feedback": feedback})
        v = out.get("tts_validation") or {}
        lv = out.get("loop_validation") or {}
        print(f"최종 대본 적용 완료. {len(out.get('final_script', ''))}자, TTS 검증 {v.get('is_valid')} {v.get('issues', [])}, 루프 {lv.get('score', '-')}")
        print("다음: 같은 skill의 scenes kind로 컨셉 키트와 씬 프롬프트를 만드세요.")


def _apply_scenes(pid: str, answer: dict, style: str) -> None:
    from app.production.service import CONCEPT_KIT_FILENAME, VIDEO_SCENES_FILENAME

    if not isinstance(answer, dict) or "concept_kit" not in answer or "video_scenes" not in answer:
        _fail("답에 concept_kit과 video_scenes가 모두 있어야 합니다.", 2)
    prod.create_llm_client = lambda _s: object()
    prod.claude_json = lambda _c, _p, **_k: answer
    path = _outputs() / pid
    try:
        kit, scenes = prod.generate_concept_kit_and_video_scenes(path, _settings(), visual_style_id=style)
    except PaidApiBlocked:
        raise
    except Exception as exc:  # pydantic 검증 실패 등
        _fail(f"검증 실패: {exc}", 2)
    project = read_project(_outputs(), pid)
    project.generated_files["concept_kit"] = CONCEPT_KIT_FILENAME
    project.generated_files["video_scenes"] = VIDEO_SCENES_FILENAME
    save_project(_outputs(), project)
    print(f"씬 적용 완료. 스타일 {kit.visual_style_id}, 씬 {len(scenes)}개, 총 {scenes[-1].end if scenes else 0}초")


# ---- 조회 --------------------------------------------------------------------
def show_projects() -> None:
    client = _make_app()
    r = client.get("/api/projects")
    r.raise_for_status()
    items = r.json()
    items = items.get("projects", items) if isinstance(items, dict) else items
    for p in items:
        print(f"{p.get('project_id')}  {p.get('project_title', '')}  [현재 {p.get('current_step', '')}]")


def show_status(pid: str) -> None:
    path = _outputs() / pid
    project = read_project(_outputs(), pid)
    print(f"{pid}  {project.project_title}  [현재 {project.current_step}]")
    for s in project.step_statuses:
        print(f"  {s.name:<12} {s.state:<10} {s.message}")
    for kind, files in RESULT_FILES.items():
        have = [f for f in files if (path / f).exists()]
        print(f"  handoff {kind:<10} {'있음: ' + ', '.join(have) if have else '없음'}")


def main() -> None:
    ap = argparse.ArgumentParser(description="shorts-handoff")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("projects")
    st = sub.add_parser("status")
    st.add_argument("pid")
    for name in ("request", "respond"):
        p = sub.add_parser(name)
        p.add_argument("pid")
        p.add_argument("kind", choices=KINDS)
        p.add_argument("file")
        p.add_argument("--feedback", default="")
        p.add_argument("--style", default="claymation")
    se = sub.add_parser("select")
    se.add_argument("pid")
    se.add_argument("candidate_id")
    a = ap.parse_args()

    try:
        if a.cmd == "projects":
            show_projects()
        elif a.cmd == "status":
            show_status(a.pid)
        elif a.cmd == "request":
            prompt = build_request(a.pid, a.kind, a.feedback, a.style)
            out = Path(a.file)
            out.write_text(prompt, encoding="utf-8")
            print(f"요청문 저장: {out} ({len(prompt)}자)")
        elif a.cmd == "respond":
            text = Path(a.file).read_text(encoding="utf-8")
            from app.core.llm import parse_json_text
            try:
                answer = parse_json_text(text)
            except Exception as exc:
                _fail(f"JSON 파싱 실패: {exc}", 2)
            apply_answer(a.pid, a.kind, answer, a.feedback, a.style)
        elif a.cmd == "select":
            out = _post(_make_app(), f"/api/projects/{a.pid}/scripts/select", {"candidate_id": a.candidate_id})
            print(f"선택 완료: {out['selected_candidate']['candidate_id']}")
    except FileNotFoundError as exc:
        _fail(f"프로젝트나 파일을 찾지 못했습니다: {exc}")
    except ValueError as exc:
        _fail(str(exc))
    except PaidApiBlocked as exc:
        _fail(str(exc))


if __name__ == "__main__":
    main()
