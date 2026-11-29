---
name: shorts-video-qc
description: shorts-auto 프로젝트의 씬 이미지·영상을 검사하고 정리한다. Flow 이미지의 Gemini 반짝이와 Flow 영상의 "Veo" 글자를 로컬에서 지우고(원본 백업), z.ai analyze_video로 얼굴 바뀜·변형·튀어나옴·글자를 씬마다 검사해 결과를 기록한다. "영상 검사", "워터마크 지워줘", "QC", "씬 영상 확인" 요청에 사용.
---

# shorts-video-qc

도우미: `.claude/skills/shorts-video-qc/scripts/qc.py` (저장소 루트에서 전역 `python`으로 실행). 이미지 정리에 opencv-python이 필요하고, 영상에는 ffmpeg만 쓴다. 유료 API는 부르지 않는다.

## 명령

```bash
Q=.claude/skills/shorts-video-qc/scripts/qc.py
python $Q status       <pid>                    # 씬별 출처·정리 여부·검사 결과
python $Q clean-images <pid> [--scenes 1,2]     # Flow 이미지(756x1344) 반짝이 제거
python $Q clean-videos <pid> [--scenes 1,2]     # Flow 영상 "Veo" 글자 제거
python $Q checklist    <pid> [--scenes 1,2]     # z.ai에 보낼 경로와 질문
python $Q mark         <pid> <scene> ok|bad [--note "메모"]
```

기록 파일: `outputs/<pid>/media_qc.json`. 이미 정리한 씬은 다시 정리하지 않는다.

## 워터마크 규칙 (스크립트가 적용)

- **Flow 이미지**: 오른쪽 아래에서 (125,125) 떨어진 곳, 반지름 30 원을 cv2 inpaint로 지운다. 원본은 `scenes_wm_backup/`에 둔다. 확인용 모서리 모음이 `outputs/<pid>/_qc_corners.png`로 저장된다.
- **Flow 영상**: x=678, y=1250, 32x19(720x1280 기준)를 ffmpeg delogo로 전체 구간에서 지운다. 그 뒤 `scene_XX_final.png`를 다시 뽑아 다음 씬 원테이크가 깨끗한 프레임에서 시작하게 한다.
- **Kling 원테이크**: 앞 씬이 Flow이고 정리 전 마지막 프레임에서 시작했다면 앞 2.5초만 지운다.
- 출처는 dispatch가 남긴 기록(모델명)으로 판단한다. 기록이 없으면 길이로 짐작한다(7.5초 이상이면 Flow). 짐작이 틀리면 `--scenes`로 범위를 좁혀 실행한다.
- 원본 영상은 `videos_backup/scene_XX_video.raw.<시각>.mp4`로 남는다.

shorts-video-dispatch로 만든 영상은 생성 직후 이미 정리돼 있다. 웹 UI로 만든 영상만 `clean-videos`가 필요하다.

## 순서

1. `status <pid>`로 현황을 본다.
2. 반짝이가 남은 이미지가 있으면 `clean-images`를 실행하고 `_qc_corners.png`를 열어 확인한다. 영상을 만들기 **전에** 하는 게 좋다(이미지 워터마크가 영상에 따라 들어간다).
3. 정리 안 된 영상이 있으면 `clean-videos`를 실행한다.
4. `checklist <pid>`를 실행해 씬마다 `video_source`와 `prompt`를 받는다. 씬마다 `mcp__zai-mcp-server__analyze_video`를 그 두 값 그대로 부른다(z.ai 구독, 추가 비용 없음). 8MB를 넘는 영상은 낮은 화질 사본을 scratchpad에 만들어 보낸다.
5. 답의 `VERDICT`에 따라 `mark <pid> <씬> ok` 또는 `bad --note "<문제와 시각>"`로 기록한다. 애매하면 문제 시각의 프레임을 ffmpeg로 뽑아 직접 보고 정한다.
6. 결과를 표로 보고한다: 씬, 판정, 문제 요약. bad 씬이 있으면 사용자 승인을 받아 `shorts-video-dispatch run <pid> --scenes <씬> --no-continuity --yes`로 다시 만든다. 원테이크(Kling)가 앞 인물을 뒤 인물로 바꿔버린 경우가 있었기 때문에 다시 만들 때는 단독 생성이 기본이다. 다시 만든 뒤 그 씬만 4~5단계를 반복한다.

## 하지 않는 일

- 다시 만들기를 승인 없이 실행하지 않는다. 크레딧이 빠진다.
- 백업 폴더(`videos_backup/`, `scenes_wm_backup/`)의 파일을 지우거나 덮어쓰지 않는다.
- feedback-regenerate 등 Claude API를 부르는 앱 기능은 쓰지 않는다.
