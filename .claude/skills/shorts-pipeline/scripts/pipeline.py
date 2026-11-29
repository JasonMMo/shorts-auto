"""shorts-pipeline 도우미: 프로젝트가 몇 단계에 있는지와 다음 할 일, 그리고 Claude 없이 TTS 실행.

실행 (저장소 루트에서):
  python .claude/skills/shorts-pipeline/scripts/pipeline.py status [<id>]   # id를 빼면 서버 상태 + 프로젝트 목록
  python .claude/skills/shorts-pipeline/scripts/pipeline.py tts <id>        # TTS + 자막 정렬 (Claude 교정 생략)

status는 파일만 보고 판단한다(무료, 아무것도 바꾸지 않음).
tts는 앱의 /production/tts 경로를 그대로 부르되 Claude·OpenAI 키를 비워서 실행한다.
앱 버튼으로 TTS를 누르면 자막 정렬 단계가 종량제 Claude API를 부르기 때문이다.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
OUTPUTS = REPO / "outputs"
SKILLS = ".claude/skills"
H = f"python {SKILLS}/shorts-handoff/scripts/handoff.py"
D = f"python {SKILLS}/shorts-video-dispatch/scripts/dispatch.py"
Q = f"python {SKILLS}/shorts-video-qc/scripts/qc.py"
P = f"python {SKILLS}/shorts-pipeline/scripts/pipeline.py"

for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]


def _fail(msg: str, code: int = 1) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def _up(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=3) as r:
            return r.status < 500
    except Exception:  # noqa: BLE001
        return False


def servers() -> None:
    api = _up("http://127.0.0.1:8000/api/health")
    web = _up("http://127.0.0.1:5173/")
    print(f"API :8000 {'켜짐' if api else '꺼짐 (pnpm dev:api)'}   웹 :5173 {'켜짐' if web else '꺼짐 (pnpm dev:web)'}")


# ---- 단계 판단 -------------------------------------------------------------
def _scenes(path: Path) -> list[dict]:
    f = path / "video_scenes.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []


def _count(path: Path, ids: list[int], suffix: str) -> int:
    return sum((path / "scenes" / f"scene_{i:02d}_{suffix}").exists() for i in ids)


def _qc_module():
    """워터마크 판정은 shorts-video-qc의 함수를 그대로 쓴다."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("shorts_qc", REPO / SKILLS / "shorts-video-qc" / "scripts" / "qc.py")
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def stages(pid: str) -> list[tuple[str, bool, str, str]]:
    """(단계, 완료 여부, 현황, 다음 할 일) 목록. 순서가 곧 작업 순서다."""
    path = OUTPUTS / pid
    has = lambda name: (path / name).exists()  # noqa: E731
    scenes = _scenes(path)
    ids = [s["scene_id"] for s in scenes]
    n = len(ids)
    imgs, vids = _count(path, ids, "start.png"), _count(path, ids, "video.mp4")
    qc_file = path / "media_qc.json"
    qc = json.loads(qc_file.read_text(encoding="utf-8")) if qc_file.exists() else {"images": {}, "videos": {}}
    verdicts = [qc["videos"].get(str(i), {}).get("qc", {}).get("verdict") for i in ids]
    ok, bad = verdicts.count("ok"), [i for i, v in zip(ids, verdicts) if v == "bad"]
    flow_imgs_dirty = 0
    if n:
        try:
            qcm = _qc_module()
            for i in ids:
                f = path / "scenes" / f"scene_{i:02d}_start.png"
                if f.exists() and not qcm.image_cleaned(path, i, qc):
                    flow_imgs_dirty += qcm._image_size(f) == qcm.FLOW_IMAGE_SIZE
        except ImportError:  # PIL이 없으면 반짝이 여부는 건너뛴다
            pass

    return [
        ("1 레퍼런스", has("selected_reference.json"), "", "웹 UI에서 레퍼런스 검색 후 선택"),
        ("2 오디오 추출", has("reference_audio.wav"), "", "웹 UI Extract Audio 버튼"),
        ("3 STT", has("reference_raw_stt.json"), "", "웹 UI STT 버튼 (외국어가 섞였으면 rea-video 화면 자막 확인)"),
        ("4 분석", has("reference_analysis.json"), "", f"shorts-handoff: {H} request {pid} analysis ..."),
        ("5 대본 후보", has("candidates.json"), "", f"shorts-handoff: {H} request {pid} candidates ..."),
        ("5 후보 선택", has("selected_script_candidate.json"), "", f"사용자에게 후보를 고르게 한 뒤 {H} select {pid} <draft_a|draft_b>"),
        ("6 최종 대본", has("final_script.md"), "", f"shorts-handoff: {H} request {pid} final ..."),
        ("7-1 TTS", has("output_1.2x.wav") and has("scene_data.json"), "",
         f"{P} tts {pid}  (웹 UI TTS 버튼은 Claude를 부르므로 누르지 않음)"),
        ("6+ 컨셉 키트·씬", has("concept_kit.json") and n > 0, f"{n}씬" if n else "",
         f"shorts-handoff: {H} request {pid} scenes ... (TTS 뒤에 하면 씬 길이가 STT에 맞춰짐)"),
        ("7-2 에셋 시트", (path / "assets" / "asset_sheet_manifest.json").exists(), "",
         "웹 UI 에셋 시트 생성. 모델을 Flow로 고른다(기본 nano_banana_pro는 Higgsfield 2cr)"),
        ("7-3 씬 이미지", n > 0 and imgs == n and flow_imgs_dirty == 0,
         f"{imgs}/{n}장" + (f", 반짝이 남음 {flow_imgs_dirty}" if flow_imgs_dirty else ""),
         "웹 UI 씬 이미지 생성(Flow) 뒤 " f"shorts-video-qc: {Q} clean-images {pid}"),
        ("7-4 씬 영상", n > 0 and vids == n, f"{vids}/{n}개",
         f"shorts-video-dispatch: {D} plan {pid} → 사용자 승인 → run --yes"),
        ("QC", n > 0 and ok == n, f"ok {ok}/{n}" + (f", bad {bad}" if bad else ""),
         f"shorts-video-qc: {Q} status {pid} → checklist → z.ai analyze_video → mark"
         + (f"  / bad 씬은 {D} run {pid} --scenes {','.join(map(str, bad))} --no-continuity" if bad else "")),
        ("8 렌더", has("final.mp4"), "", "웹 UI Render 버튼 (Remotion)"),
        ("9 업로드 정보", has("upload_meta.json"), "", "웹 UI 업로드 정보 생성 후 세션에서 SEO 체크리스트로 다듬기"),
    ]


def status(pid: str | None) -> None:
    servers()
    if not pid:
        for p in sorted(OUTPUTS.iterdir()):
            pj = p / "project.json"
            if pj.exists():
                title = json.loads(pj.read_text(encoding="utf-8")).get("project_title", "")
                nxt = next((s[0] for s in stages(p.name) if not s[1]), "완료")
                print(f"{p.name}  다음: {nxt:14s} {title}")
        return
    if not (OUTPUTS / pid / "project.json").exists():
        _fail(f"프로젝트가 없습니다: {pid}")
    rows = stages(pid)
    for name, done, info, _ in rows:
        print(f"  {'O' if done else '-'} {name:14s} {info}")
    nxt = next((r for r in rows if not r[1]), None)
    print(f"다음: {nxt[0]} → {nxt[3]}" if nxt else "모든 단계 완료")


# ---- TTS -------------------------------------------------------------------
def _bootstrap() -> None:
    """앱과 같은 uv 환경으로 다시 실행한다(handoff와 같은 방식)."""
    if os.environ.get("SHORTS_PIPELINE_UV"):
        return
    env = dict(os.environ, SHORTS_PIPELINE_UV="1", PYTHONIOENCODING="utf-8")
    cmd = ["uv", "run", "--quiet", "--with-requirements", str(REPO / "apps/api/requirements.txt"),
           "python", str(Path(__file__).resolve()), *sys.argv[1:]]
    sys.exit(subprocess.call(cmd, cwd=REPO / "apps/api", env=env))


def tts(pid: str) -> None:
    _bootstrap()
    path = OUTPUTS / pid
    if not (path / "final_script.md").exists():
        _fail("final_script.md가 없습니다. 최종 대본(shorts-handoff final)이 먼저입니다.", 3)

    sys.path.insert(0, str(REPO / "apps/api"))
    sys.path.insert(0, str(REPO / "tools"))
    import app.core.llm as llm

    def _blocked(*_a, **_k):
        raise RuntimeError("종량제 LLM 호출이 막혀 있습니다(shorts-pipeline).")

    llm.create_llm_client = _blocked  # type: ignore[assignment]
    llm.create_claude_client = _blocked  # type: ignore[attr-defined]
    import app.production.service as prod  # 이름으로 가져간 참조도 막는다
    prod.create_llm_client = _blocked  # type: ignore[assignment]

    import app.main as main_mod
    from app.core.settings import load_settings

    def _no_key_settings(root):
        return load_settings(root).model_copy(update={"claude_api_key": "", "openai_api_key": ""})

    main_mod.load_settings = _no_key_settings  # type: ignore[assignment]

    # 모델 없이 생성하면 이 PC(CPU)에서 TTS 서버가 죽은 적이 있다. 앱이 쓰는 Base 1.7B를 먼저 올린다.
    import qwen3_tts
    try:
        qwen3_tts.ensure_loaded("Base", "1.7B")
    except Exception as exc:  # noqa: BLE001
        _fail(f"Qwen3-TTS 서버에 연결하지 못했습니다. Pinokio에서 Qwen3-TTS를 켜 주세요. ({str(exc)[:200]})", 3)

    from fastapi.testclient import TestClient
    client = TestClient(main_mod.create_app())
    print("TTS 생성 중 (CPU라 몇 분 걸립니다) ...", flush=True)
    r = client.post(f"/api/projects/{pid}/production/tts")
    if r.status_code >= 400:
        _fail(f"TTS 실패: {r.text[:400]}")
    segs = json.loads((path / "raw_stt.json").read_text(encoding="utf-8"))
    dur = segs[-1]["end"] if segs else 0
    print(f"완료: output_1.2x.wav, 자막 구간 {len(segs)}개, 약 {dur:.1f}초")
    print("STT 원문을 그대로 썼다(Claude 교정 생략). final_script.md와 raw_stt.json을 비교해 틀린 글자는 직접 고친다.")


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] not in ("status", "tts"):
        print(__doc__)
        sys.exit(2)
    cmd, arg = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else None)
    if cmd == "status":
        status(arg)
    else:
        if not arg:
            _fail("프로젝트 id가 필요합니다.", 2)
        tts(str(arg))


if __name__ == "__main__":
    main()
