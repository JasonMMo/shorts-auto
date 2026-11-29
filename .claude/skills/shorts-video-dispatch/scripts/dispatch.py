"""shorts-video-dispatch 도우미: 크레딧 잔액을 보고 씬 영상을 Flow와 Higgsfield에 나눠 만든다.

앱의 `generate_scene_video_for_project`를 그대로 쓴다(웹 UI의 씬 영상 버튼과 같은 코드).
잔액과 견적 조회는 무료다. 생성은 `run --yes`일 때만 한다. 충전 결제는 어떤 경우에도 하지 않는다.

실행 (저장소 루트에서):
  python .claude/skills/shorts-video-dispatch/scripts/dispatch.py <명령> ...

명령:
  balance                         Flow·Higgsfield 잔액
  plan <id> [옵션]                씬별 모델·견적·잔액 흐름 (아무것도 만들지 않음)
  run  <id> [옵션] --yes          plan대로 씬 순서대로 생성. 잔액이 모자라거나 실패하면 멈춤

옵션:
  --scenes 5,7,8      대상 씬 (기본: 영상이 없는 씬. 지정한 씬은 기존 영상을 백업하고 다시 만듦)
  --continuity 3,4    Kling 원테이크로 만들 씬 (기본: 앞 씬과 캐릭터·소품이 이어지면 자동)
  --no-continuity     원테이크 자동 판단 끄기
  --no-flow / --no-higgs   한쪽 서비스만 쓰기
  --duration 5        영상 길이(초). 렌더 때 씬 길이에 맞춰 속도가 조정된다

종료 코드: 0 완료, 4 잔액 부족으로 일부 대기, 1 생성 실패
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import warnings
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
API_DIR = REPO / "apps" / "api"

FLOW_MODEL = "flow_veo_lite"
FLOW_COST = 10.0  # Veo Lite 1개 실측값. 생성 뒤 잔액 차이로 다시 확인한다
KLING_MODEL = "kling_o3_flf"
HIGGS_SINGLE_MODEL = "grok_video_v15_lite"  # 단독 씬용 Higgsfield 최저가 모델
MIN_VIDEO_BYTES = 30_000


def _bootstrap() -> None:
    """API 서버와 같은 uv 환경에서 다시 실행한다."""
    if os.environ.get("SHORTS_DISPATCH_UV"):
        return
    env = dict(os.environ, SHORTS_DISPATCH_UV="1", PYTHONIOENCODING="utf-8")
    cmd = ["uv", "run", "--quiet", "--with-requirements", str(API_DIR / "requirements.txt"),
           "python", str(Path(__file__).resolve()), *sys.argv[1:]]
    sys.exit(subprocess.run(cmd, cwd=API_DIR, env=env).returncode)


warnings.filterwarnings("ignore", category=DeprecationWarning)
_bootstrap()
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(API_DIR))


class PaidApiBlocked(RuntimeError):
    pass


def _block(*_a, **_k):
    raise PaidApiBlocked("shorts-video-dispatch: 종량제 API 호출은 막혀 있습니다.")


def _install_paid_api_guard() -> None:
    for mod, names in (("anthropic", ("Anthropic", "AsyncAnthropic")), ("openai", ("OpenAI", "AsyncOpenAI"))):
        try:
            m = __import__(mod)
        except ImportError:
            continue
        for n in names:
            setattr(m, n, _block)
    import app.core.llm as llm
    llm.create_claude_client = _block  # type: ignore[assignment]
    llm.create_llm_client = _block  # type: ignore[assignment]


_install_paid_api_guard()

import app.production.service as prod  # noqa: E402
from app.core.settings import load_settings  # noqa: E402

# 워터마크 정리는 shorts-video-qc의 함수를 그대로 쓴다(좌표와 기록 파일을 한곳에서 관리)
import importlib.util as _ilu  # noqa: E402

_qc_spec = _ilu.spec_from_file_location(
    "shorts_qc", REPO / ".claude" / "skills" / "shorts-video-qc" / "scripts" / "qc.py")
qc = _ilu.module_from_spec(_qc_spec)  # type: ignore[arg-type]
sys.modules["shorts_qc"] = qc
_qc_spec.loader.exec_module(qc)  # type: ignore[union-attr]


def _fail(msg: str, code: int = 1) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def _env() -> dict[str, str]:
    return dict(os.environ, PYTHONIOENCODING="utf-8", GFLOW_CLI_UPDATE_CHECK="0")


def _json_tail(text: str) -> dict:
    """CLI 출력에서 마지막 JSON 객체를 꺼낸다(앞에 로그 줄이 섞여 나온다)."""
    start = text.rfind("\n{")
    start = 0 if start < 0 and text.lstrip().startswith("{") else start + 1
    return json.loads(text[start:])


# ---- 잔액·견적 (무료 조회) -------------------------------------------------
def flow_balance() -> float | None:
    gflow = shutil.which("gflow") or "gflow"
    r = subprocess.run([gflow, "credits", "user", "--json"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=_env())
    try:
        return float(_json_tail(r.stdout).get("credits"))
    except Exception:
        # 잔액 0이면 gflow가 WireFormatError를 낸다
        return 0.0 if "WireFormat" in (r.stdout + r.stderr) else None


def _higgs(*args: str) -> dict:
    cmd = [*prod._resolve_node_cli("higgsfield", "@higgsfield/cli/bin/higgsfield.js"), *args, "--json"]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=_env())
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip()[:300])
    return _json_tail(r.stdout)


def higgs_balance() -> float | None:
    try:
        return float(_higgs("account", "status")["credits"])
    except Exception:
        return None


_cost_cache: dict[tuple[str, int], float] = {}


def higgs_cost(model: str, duration: int) -> float:
    key = (model, duration)
    if key not in _cost_cache:
        _cost_cache[key] = float(_higgs("generate", "cost", model, "--prompt", "slow push-in",
                                        "--duration", str(duration), "--aspect-ratio", "9:16")["credits"])
    return _cost_cache[key]


# ---- 계획 -----------------------------------------------------------------
@dataclass
class Step:
    scene_id: int
    service: str  # flow | higgs | wait
    model: str
    cost: float
    reason: str


def _project_dir(pid: str) -> Path:
    path = REPO / load_settings(REPO).output_dir / pid
    if not (path / "project.json").exists():
        _fail(f"프로젝트가 없습니다: {pid}")
    return path


def _scenes(path: Path) -> list[dict]:
    f = path / prod.VIDEO_SCENES_FILENAME
    if not f.exists():
        _fail("video_scenes.json이 없습니다. shorts-handoff의 scenes를 먼저 적용하세요.", 3)
    return json.loads(f.read_text(encoding="utf-8"))


def _video(path: Path, sid: int) -> Path:
    return path / prod.SCENES_DIR_NAME / f"scene_{sid:02d}_video.mp4"


def _has_video(path: Path, sid: int) -> bool:
    v = _video(path, sid)
    return v.exists() and v.stat().st_size >= MIN_VIDEO_BYTES


def _auto_continuity(prev: dict | None, cur: dict) -> bool:
    """앞 씬과 주인공이 함께 나오거나 소품이 겹치면 원테이크(Kling 시작+끝 프레임)로 잇는다."""
    if not prev:
        return False
    if prev.get("requires_character") and cur.get("requires_character"):
        return True
    return bool(set(prev.get("required_props") or []) & set(cur.get("required_props") or []))


def _ids(text: str | None) -> set[int] | None:
    return {int(x) for x in text.split(",") if x.strip()} if text else None


def build_plan(path: Path, args) -> tuple[list[Step], float, float]:
    scenes = sorted(_scenes(path), key=lambda s: s["scene_id"])
    chosen = _ids(args.scenes)
    forced = _ids(args.continuity) or set()
    flow = 0.0 if args.no_flow else (flow_balance() or 0.0)
    higgs = 0.0 if args.no_higgs else (higgs_balance() or 0.0)
    flow_left, higgs_left = flow, higgs
    planned: set[int] = set()
    steps: list[Step] = []
    by_id = {s["scene_id"]: s for s in scenes}

    for sc in scenes:
        sid = sc["scene_id"]
        if sc.get("is_locked"):
            continue
        if chosen is not None and sid not in chosen:
            continue
        if chosen is None and _has_video(path, sid):
            continue
        if not (path / prod.SCENES_DIR_NAME / f"scene_{sid:02d}_start.png").exists():
            steps.append(Step(sid, "wait", "-", 0, "시작 이미지 없음"))
            continue

        prev = by_id.get(sid - 1)
        # 원테이크는 앞 씬 마지막 프레임이 있어야 의미가 있다(이번 계획에서 앞 씬을 먼저 만들 수도 있다)
        prev_ready = prev is not None and (
            (path / prod.SCENES_DIR_NAME / f"scene_{sid - 1:02d}_final.png").exists() or (sid - 1) in planned
        )
        want_kling = prev_ready and (sid in forced or (not args.no_continuity and _auto_continuity(prev, sc)))

        if want_kling and not args.no_higgs:
            cost = higgs_cost(KLING_MODEL, args.duration)
            if higgs_left >= cost:
                higgs_left -= cost
                steps.append(Step(sid, "higgs", KLING_MODEL, cost, "앞 씬과 원테이크"))
                planned.add(sid)
                continue

        if not args.no_flow and flow_left >= FLOW_COST:
            flow_left -= FLOW_COST
            why = "원테이크 원했지만 Higgsfield 부족, Flow 단독" if want_kling else "단독 씬, 무료 Flow 우선"
            steps.append(Step(sid, "flow", FLOW_MODEL, FLOW_COST, why))
            planned.add(sid)
            continue
        if not args.no_higgs:
            cost = higgs_cost(HIGGS_SINGLE_MODEL, args.duration)
            if higgs_left >= cost:
                higgs_left -= cost
                steps.append(Step(sid, "higgs", HIGGS_SINGLE_MODEL, cost, "Flow 사용 안 함" if args.no_flow else "Flow 잔액 부족"))
                planned.add(sid)
                continue
        steps.append(Step(sid, "wait", "-", 0, "잔액 부족. Flow 리셋까지 대기"))
    return steps, flow, higgs


def print_plan(steps: list[Step], flow: float, higgs: float) -> None:
    print(f"잔액  Flow {flow:g}  Higgsfield {higgs:g}")
    if not steps:
        print("만들 씬이 없습니다.")
        return
    f, h = flow, higgs
    for s in steps:
        if s.service == "flow":
            f -= s.cost
        elif s.service == "higgs":
            h -= s.cost
        cost = f"{s.cost:g}cr" if s.service != "wait" else "-"
        print(f"  씬 {s.scene_id:2d}  {s.service:5s}  {s.model:22s}  {cost:>7s}  남음 F{f:g}/H{h:g}  {s.reason}")
    todo = [s for s in steps if s.service != "wait"]
    wait = [s.scene_id for s in steps if s.service == "wait"]
    print(f"생성 {len(todo)}개, 대기 {len(wait)}개{' ' + str(wait) if wait else ''}")


# ---- 실행 -----------------------------------------------------------------
def _backup(path: Path, sid: int) -> None:
    v = _video(path, sid)
    if v.exists():
        dst = path / "videos_backup"
        dst.mkdir(exist_ok=True)
        shutil.copy2(v, dst / f"scene_{sid:02d}_video.{time.strftime('%y%m%d_%H%M%S')}.mp4")


def run(path: Path, args) -> int:
    steps, flow, higgs = build_plan(path, args)
    print_plan(steps, flow, higgs)
    todo = [s for s in steps if s.service != "wait"]
    if not args.yes:
        print("\n계획만 보여줬습니다. 생성하려면 --yes를 붙이세요.")
        return 0
    settings = load_settings(REPO)
    for s in todo:
        before = flow_balance() if s.service == "flow" else higgs_balance()
        if before is None or before < s.cost:
            print(f"씬 {s.scene_id}: 잔액 {before} < 견적 {s.cost:g}. 여기서 멈춥니다.")
            return 4
        _backup(path, s.scene_id)
        # 앞 씬 마지막 프레임에 Veo 글자가 남아 있으면 Kling이 그 글자를 이어받는다
        prev_rec = qc.load_qc(path)["videos"].get(str(s.scene_id - 1), {})
        clean_start = qc.video_source(path, s.scene_id - 1, qc.load_qc(path)) != "flow" or bool(prev_rec.get("cleaned"))
        print(f"씬 {s.scene_id}: {s.model} 생성 중 ...", flush=True)
        t0 = time.time()
        try:
            prod.generate_scene_video_for_project(path, s.scene_id, settings, model_name=s.model,
                                                  duration=args.duration, match_prev_frame=(s.model == KLING_MODEL))
        except Exception as exc:  # noqa: BLE001
            print(f"씬 {s.scene_id} 실패: {str(exc)[:400]}")
            print("나머지 씬은 만들지 않았습니다. 원인을 확인한 뒤 다시 실행하세요.")
            return 1
        qc.record_video_source(path, s.scene_id, s.model, clean_start)
        try:
            print(f"씬 {s.scene_id} 워터마크: {qc.clean_video(path, s.scene_id)}")
        except Exception as exc:  # noqa: BLE001
            print(f"씬 {s.scene_id} 워터마크 정리 실패(영상은 있음): {str(exc)[:200]}")
        after = flow_balance() if s.service == "flow" else higgs_balance()
        spent = (before - after) if after is not None else float("nan")
        note = "" if abs(spent - s.cost) < 0.01 else f" (견적 {s.cost:g}과 다름)"
        print(f"씬 {s.scene_id} 완료 {time.time() - t0:.0f}초, 사용 {spent:g}cr{note}, 남음 {after}")
    waiting = [s.scene_id for s in steps if s.service == "wait"]
    if waiting:
        print(f"대기 씬 {waiting}: 잔액이 생기면 같은 명령을 다시 실행하세요.")
        return 4
    print("모든 대상 씬 영상 생성 완료. 다음: shorts-video-qc로 검사와 워터마크 제거.")
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(description="shorts-video-dispatch")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("balance")
    for name in ("plan", "run"):
        p = sub.add_parser(name)
        p.add_argument("pid")
        p.add_argument("--scenes")
        p.add_argument("--continuity")
        p.add_argument("--no-continuity", action="store_true")
        p.add_argument("--no-flow", action="store_true")
        p.add_argument("--no-higgs", action="store_true")
        p.add_argument("--duration", type=int, default=5)
        if name == "run":
            p.add_argument("--yes", action="store_true")
    a = ap.parse_args()

    if a.cmd == "balance":
        print(f"Flow {flow_balance()}  Higgsfield {higgs_balance()}")
        return
    path = _project_dir(a.pid)
    if a.cmd == "plan":
        print_plan(*build_plan(path, a))
        return
    sys.exit(run(path, a))


if __name__ == "__main__":
    main()
