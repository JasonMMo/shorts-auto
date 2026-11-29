"""shorts-video-qc 도우미: 씬 이미지·영상의 워터마크 제거와 품질 검사 기록.

워터마크 (로컬, 무료):
  - Flow 이미지(756x1344): 오른쪽 아래 Gemini 반짝이. cv2 inpaint로 지운다
  - Flow 영상(720x1280): 오른쪽 아래 "Veo" 글자. ffmpeg delogo로 지운다
  - Kling 원테이크가 워터마크 남은 Flow 마지막 프레임에서 시작했다면 앞 2.5초에 글자가 남는다

품질 검사는 z.ai `analyze_video`(MCP, 세션이 호출)로 하고, 결과를 `mark`로 기록한다.
기록 파일: outputs/<id>/media_qc.json

실행 (저장소 루트에서, 전역 python. 이미지 정리는 opencv-python 필요):
  python .claude/skills/shorts-video-qc/scripts/qc.py <명령> ...

명령:
  status       <id>                       씬별 이미지·영상 출처, 정리 여부, 검사 결과
  clean-images <id> [--scenes 1,2]        Flow 이미지 반짝이 제거 (원본은 scenes_wm_backup/)
  clean-videos <id> [--scenes 1,2]        Flow 영상 "Veo" 제거 (원본은 videos_backup/)
  checklist    <id> [--scenes 1,2]        z.ai에 보낼 영상 경로와 질문
  mark         <id> <scene> ok|bad [--note 메모]
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
OUTPUTS = REPO / "outputs"
QC_FILE = "media_qc.json"

FLOW_IMAGE_SIZE = (756, 1344)
SPARKLE = {"dx": 125, "dy": 125, "r": 30}  # 오른쪽 아래 모서리 기준 중심, 반지름
VEO_BOX = {"x": 678, "y": 1250, "w": 32, "h": 19, "frame": (720, 1280)}
INHERIT_SECONDS = 2.5
FLOW_MIN_SECONDS = 7.5  # 출처 기록이 없을 때: Veo Lite 영상은 8초(7.93)로 나온다
ZAI_MAX_BYTES = 8 * 1024 * 1024

for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]


def _fail(msg: str, code: int = 1) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


# ---- 기록 ------------------------------------------------------------------
def load_qc(path: Path) -> dict:
    f = path / QC_FILE
    data = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    data.setdefault("images", {})
    data.setdefault("videos", {})
    return data


def save_qc(path: Path, data: dict) -> None:
    (path / QC_FILE).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def record_video_source(path: Path, sid: int, model: str, clean_start: bool) -> None:
    """dispatch가 영상을 만든 직후 부른다. 새 영상이므로 이전 정리·검사 기록은 지운다."""
    data = load_qc(path)
    data["videos"][str(sid)] = {"model": model, "clean_start": clean_start,
                                "created": time.strftime("%Y-%m-%d %H:%M:%S")}
    save_qc(path, data)


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


# ---- 파일 ------------------------------------------------------------------
def project_dir(pid: str) -> Path:
    path = OUTPUTS / pid
    if not (path / "project.json").exists():
        _fail(f"프로젝트가 없습니다: {pid}")
    return path


def _scenes_file(path: Path) -> list[dict]:
    f = path / "video_scenes.json"
    if not f.exists():
        _fail("video_scenes.json이 없습니다.", 3)
    return sorted(json.loads(f.read_text(encoding="utf-8")), key=lambda s: s["scene_id"])


def _img(path: Path, sid: int) -> Path:
    return path / "scenes" / f"scene_{sid:02d}_start.png"


def _vid(path: Path, sid: int) -> Path:
    return path / "scenes" / f"scene_{sid:02d}_video.mp4"


def _final(path: Path, sid: int) -> Path:
    return path / "scenes" / f"scene_{sid:02d}_final.png"


def _ids(text: str | None) -> set[int] | None:
    return {int(x) for x in text.split(",") if x.strip()} if text else None


def _targets(path: Path, scenes: str | None) -> list[int]:
    chosen = _ids(scenes)
    return [s["scene_id"] for s in _scenes_file(path) if chosen is None or s["scene_id"] in chosen]


def _probe(video: Path) -> tuple[int, int, float]:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:format=duration",
         "-of", "json", str(video)], capture_output=True, text=True, encoding="utf-8").stdout
    d = json.loads(out)
    st = d["streams"][0]
    return int(st["width"]), int(st["height"]), float(d["format"]["duration"])


def _image_size(img: Path) -> tuple[int, int]:
    from PIL import Image
    with Image.open(img) as im:
        return im.size


def video_source(path: Path, sid: int, qc: dict) -> str:
    """flow | higgs | unknown. 기록이 없으면 길이로 짐작한다."""
    rec = qc["videos"].get(str(sid), {})
    model = rec.get("model", "")
    if model:
        return "flow" if model.startswith("flow_") else "higgs"
    v = _vid(path, sid)
    if not v.exists():
        return "unknown"
    _, _, dur = _probe(v)
    return "flow" if dur >= FLOW_MIN_SECONDS else "higgs"


def image_cleaned(path: Path, sid: int, qc: dict) -> bool:
    """기록이 있거나, 백업 원본이 있고 현재 파일과 다르면(qc 이전에 손으로 정리한 경우) 정리된 것으로 본다."""
    if qc["images"].get(str(sid), {}).get("cleaned"):
        return True
    backup = path / "scenes_wm_backup" / _img(path, sid).name
    cur = _img(path, sid)
    return backup.exists() and cur.exists() and backup.read_bytes() != cur.read_bytes()


def video_cleaned(path: Path, sid: int, qc: dict) -> bool:
    """기록이 있으면 기록대로. 기록이 없는 옛 영상은 손으로 정리할 때 남긴 원본
    (videos_backup/scene_XX_video.mp4, 시각 없는 이름)이 현재와 다르면 정리된 것으로 본다."""
    rec = qc["videos"].get(str(sid))
    if rec is not None:
        return bool(rec.get("cleaned"))
    legacy = path / "videos_backup" / _vid(path, sid).name
    cur = _vid(path, sid)
    return legacy.exists() and cur.exists() and legacy.stat().st_size != cur.stat().st_size


# ---- 이미지 정리 -----------------------------------------------------------
def clean_images(path: Path, scenes: str | None) -> None:
    import cv2
    import numpy as np

    qc = load_qc(path)
    backup = path / "scenes_wm_backup"
    tiles = []
    for sid in _targets(path, scenes):
        img_path = _img(path, sid)
        if not img_path.exists():
            continue
        if image_cleaned(path, sid, qc):
            print(f"씬 {sid:2d} 이미지: 이미 정리됨")
            continue
        if _image_size(img_path) != FLOW_IMAGE_SIZE:
            print(f"씬 {sid:2d} 이미지: Flow 크기가 아님, 건너뜀")
            continue
        backup.mkdir(exist_ok=True)
        if not (backup / img_path.name).exists():
            shutil.copy2(img_path, backup / img_path.name)
        img = cv2.imread(str(img_path))
        h, w = img.shape[:2]
        mask = np.zeros((h, w), np.uint8)
        cv2.circle(mask, (w - SPARKLE["dx"], h - SPARKLE["dy"]), SPARKLE["r"], 255, -1)
        out = cv2.inpaint(img, mask, 7, cv2.INPAINT_TELEA)
        cv2.imwrite(str(img_path), out)
        qc["images"][str(sid)] = {"cleaned": _now()}
        tiles.append(out[h - 200:h, w - 200:w])
        print(f"씬 {sid:2d} 이미지: 반짝이 제거")
    save_qc(path, qc)
    if tiles:
        preview = path / "_qc_corners.png"
        cv2.imwrite(str(preview), np.hstack(tiles))
        print(f"확인용 모서리 이미지: {preview}")


# ---- 영상 정리 -------------------------------------------------------------
def _delogo(video: Path, head_seconds: float | None) -> None:
    w, h, _ = _probe(video)
    sx, sy = w / VEO_BOX["frame"][0], h / VEO_BOX["frame"][1]
    box = (f"delogo=x={round(VEO_BOX['x'] * sx)}:y={round(VEO_BOX['y'] * sy)}"
           f":w={round(VEO_BOX['w'] * sx)}:h={round(VEO_BOX['h'] * sy)}")
    if head_seconds:
        box += f":enable='lt(t,{head_seconds})'"
    tmp = video.with_name(f"_clean_{video.name}")
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-vf", box,
                        "-c:v", "libx264", "-crf", "16", "-preset", "medium", "-pix_fmt", "yuv420p",
                        "-c:a", "copy", str(tmp)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0 or not tmp.exists() or tmp.stat().st_size < 1000:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"ffmpeg delogo 실패: {r.stderr.strip()[:300]}")
    tmp.replace(video)


def _refresh_final_frame(path: Path, sid: int) -> None:
    """다음 씬 Kling 원테이크가 깨끗한 프레임에서 시작하도록 마지막 프레임을 다시 뽑는다."""
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-sseof", "-0.1", "-i", str(_vid(path, sid)),
                    "-update", "1", "-q:v", "1", str(_final(path, sid))], capture_output=True)


def _backup_video(path: Path, sid: int) -> None:
    dst = path / "videos_backup"
    dst.mkdir(exist_ok=True)
    target = dst / f"scene_{sid:02d}_video.raw.{time.strftime('%y%m%d_%H%M%S')}.mp4"
    shutil.copy2(_vid(path, sid), target)


def clean_video(path: Path, sid: int, qc: dict | None = None) -> str:
    """씬 하나의 워터마크를 정리하고 한 일을 돌려준다. dispatch도 생성 직후 이 함수를 부른다."""
    own = qc is None
    qc = qc or load_qc(path)
    v = _vid(path, sid)
    if not v.exists():
        return "영상 없음"
    if video_cleaned(path, sid, qc):
        qc["videos"].setdefault(str(sid), {}).setdefault("cleaned", "기존(손 정리)")
        if own:
            save_qc(path, qc)
        return "이미 정리됨"
    rec = qc["videos"].setdefault(str(sid), {})
    src = video_source(path, sid, qc)
    prev_src = video_source(path, sid - 1, qc) if sid > 1 else "unknown"
    if src == "flow":
        _backup_video(path, sid)
        _delogo(v, None)
        _refresh_final_frame(path, sid)
        rec["cleaned"], action = _now(), "Veo 글자 제거, 마지막 프레임 다시 추출"
    # 출처 기록이 없는 영상(웹 UI로 만든 것)은 Kling 원테이크였을 수 있으니 앞부분만 정리한다
    elif (rec.get("model", "kling").startswith("kling") and prev_src == "flow"
          and not rec.get("clean_start", False)):
        _backup_video(path, sid)
        _delogo(v, INHERIT_SECONDS)
        _refresh_final_frame(path, sid)
        rec["cleaned"], action = _now(), f"앞 씬에서 이어받은 Veo 글자 제거(앞 {INHERIT_SECONDS}초)"
    else:
        rec["cleaned"], action = _now(), "워터마크 없음"
    rec.setdefault("model", "")
    if own:
        save_qc(path, qc)
    return action


def clean_videos(path: Path, scenes: str | None) -> None:
    qc = load_qc(path)
    for sid in _targets(path, scenes):
        try:
            print(f"씬 {sid:2d} 영상: {clean_video(path, sid, qc)}")
        except Exception as exc:  # noqa: BLE001
            save_qc(path, qc)
            _fail(f"씬 {sid} 정리 실패: {exc}")
    save_qc(path, qc)


# ---- 검사 ------------------------------------------------------------------
QUESTION = """This is one {seconds:.1f}s clip from a {style} YouTube Short. Intended content: {subject}
Check each item and answer OK or PROBLEM with the timestamp:
1. Face or identity drift: does any character's face, hair, clothing or body type change into someone else mid-clip?
2. Deformation: melting, extra or missing limbs or fingers, broken anatomy, objects merging.
3. Pop-in: objects or people appearing or disappearing abruptly.
4. Text or watermark: any visible letters, logo or watermark (especially bottom-right).
5. Match: does the clip show the intended content?
Finish with one line: VERDICT: PASS or VERDICT: FAIL (FAIL if any item 1-4 is PROBLEM or item 5 clearly fails)."""


def checklist(path: Path, scenes: str | None) -> None:
    by_id = {s["scene_id"]: s for s in _scenes_file(path)}
    kit_file = path / "concept_kit.json"
    style = "claymation"
    if kit_file.exists():
        kit = json.loads(kit_file.read_text(encoding="utf-8"))
        style = str(kit.get("visual_style") or kit.get("style") or style)[:40]
    qc = load_qc(path)
    for sid in _targets(path, scenes):
        v = _vid(path, sid)
        if not v.exists():
            continue
        sc = by_id[sid]
        cont = sc.get("continuity") or {}
        subject = cont.get("subject_state") or sc.get("start_image_prompt", "")[:200]
        _, _, dur = _probe(v)
        size = v.stat().st_size
        rec = qc["videos"].get(str(sid), {})
        print(f"=== 씬 {sid} | {video_source(path, sid, qc)} | 정리 {'O' if video_cleaned(path, sid, qc) else 'X'} | "
              f"검사 {rec.get('qc', {}).get('verdict', '-')}")
        print(f"video_source: {v.resolve()}")
        if size > ZAI_MAX_BYTES:
            print(f"주의: {size / 1e6:.1f}MB로 z.ai 한도 8MB를 넘습니다. 낮은 화질 사본으로 검사하세요.")
        print("prompt:")
        print(QUESTION.format(seconds=dur, style=style, subject=subject))
        print()


def mark(path: Path, sid: int, verdict: str, note: str) -> None:
    qc = load_qc(path)
    rec = qc["videos"].setdefault(str(sid), {})
    rec["qc"] = {"verdict": verdict, "note": note, "at": _now()}
    save_qc(path, qc)
    print(f"씬 {sid} 검사 결과 기록: {verdict}{' - ' + note if note else ''}")


def status(path: Path) -> None:
    qc = load_qc(path)
    bad = []
    for sc in _scenes_file(path):
        sid = sc["scene_id"]
        img, v = _img(path, sid), _vid(path, sid)
        irec = qc["images"].get(str(sid), {})
        vrec = qc["videos"].get(str(sid), {})
        isz = _image_size(img) if img.exists() else None
        itxt = "-" if not isz else ("Flow " + ("정리됨" if image_cleaned(path, sid, qc) else "반짝이 남음")
                                     if isz == FLOW_IMAGE_SIZE else f"{isz[0]}x{isz[1]}")
        if v.exists():
            src = video_source(path, sid, qc)
            model = vrec.get("model") or f"{src}(길이로 추정)"
            verdict = vrec.get("qc", {}).get("verdict", "미검사")
            vtxt = f"{model:24s} 정리 {'O' if video_cleaned(path, sid, qc) else 'X'}  검사 {verdict}"
            if verdict == "bad":
                bad.append(sid)
        else:
            vtxt = "영상 없음"
        print(f"씬 {sid:2d}  이미지 {itxt:14s}  영상 {vtxt}")
    if bad:
        print(f"다시 만들 씬: {','.join(map(str, bad))}  (shorts-video-dispatch run --scenes ...)")


def main() -> None:
    ap = argparse.ArgumentParser(description="shorts-video-qc")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status").add_argument("pid")
    for name in ("clean-images", "clean-videos", "checklist"):
        p = sub.add_parser(name)
        p.add_argument("pid")
        p.add_argument("--scenes")
    m = sub.add_parser("mark")
    m.add_argument("pid")
    m.add_argument("scene", type=int)
    m.add_argument("verdict", choices=("ok", "bad"))
    m.add_argument("--note", default="")
    a = ap.parse_args()

    path = project_dir(a.pid)
    if a.cmd == "status":
        status(path)
    elif a.cmd == "clean-images":
        clean_images(path, a.scenes)
    elif a.cmd == "clean-videos":
        clean_videos(path, a.scenes)
    elif a.cmd == "checklist":
        checklist(path, a.scenes)
    elif a.cmd == "mark":
        mark(path, a.scene, a.verdict, a.note)


if __name__ == "__main__":
    main()
