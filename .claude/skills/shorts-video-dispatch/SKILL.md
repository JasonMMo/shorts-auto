---
name: shorts-video-dispatch
description: shorts-auto 프로젝트의 씬 영상을 Flow(무료, 하루 50cr)와 Higgsfield Lite(구독 잔액)에 나눠 만든다. 잔액과 견적을 무료로 조회해 씬마다 모델을 고르고, 씬 순서대로 생성하다가 잔액이 모자라면 멈춘다. "씬 영상 만들어줘", "남은 씬 영상", "크레딧으로 영상 생성", "dispatch" 요청에 사용.
---

# shorts-video-dispatch

도우미: `.claude/skills/shorts-video-dispatch/scripts/dispatch.py` (저장소 루트에서 `python`으로 실행). 웹 UI의 씬 영상 버튼과 같은 앱 함수(`generate_scene_video_for_project`)를 부른다. Claude 클라이언트는 생성이 막혀 있다.

## 명령

```bash
D=.claude/skills/shorts-video-dispatch/scripts/dispatch.py
python $D balance                        # Flow·Higgsfield 잔액 (무료)
python $D plan <pid> [옵션]              # 씬별 배분 계획 (무료, 아무것도 만들지 않음)
python $D run  <pid> [옵션] --yes        # 계획대로 생성 (크레딧 사용)
```

옵션: `--scenes 5,7,8`(기본: 영상이 없는 씬), `--continuity 3,4`(원테이크 강제), `--no-continuity`, `--no-flow`, `--no-higgs`, `--duration 5`

종료 코드: 0 완료, 4 잔액 부족으로 일부 대기, 3 씬 데이터 없음, 1 생성 실패

## 배분 규칙 (스크립트가 적용)

1. 씬 순서대로 본다. 잠긴 씬은 건너뛴다. 시작 이미지가 없는 씬은 대기로 둔다.
2. 앞 씬과 이어지는 장면(두 씬 다 주인공이 나오거나 소품이 겹침)이고 앞 씬 마지막 프레임이 있으면 **Higgsfield `kling_o3_flf`**(6.25cr)를 쓴다. 앞 씬 마지막 프레임을 시작으로, 이번 씬 이미지를 끝 프레임으로 쓴다.
3. 그 밖의 씬, 또는 Kling 잔액이 모자란 씬은 **Flow `flow_veo_lite`**(10cr)를 쓴다.
4. Flow도 모자라면 **Higgsfield `grok_video_v15_lite`**(5cr)를 쓴다.
5. 다 모자라면 대기로 둔다. Flow는 매일 50cr이 다시 채워진다. Higgsfield는 채워지지 않는다.

Higgsfield 견적은 `higgsfield generate cost`로 매번 조회한다. Flow 견적은 실측값 10을 쓰고, 생성한 뒤 잔액 차이로 다시 확인한다.

## 순서

1. `balance`로 잔액을 본다.
2. `plan <pid>`를 실행하고, 계획 표를 사용자에게 그대로 보여준다. 원테이크 자동 판단이 장면 내용과 맞지 않으면 `video_scenes.json`의 `continuity.handoff_description`을 보고 `--continuity`나 `--no-continuity`로 고친 계획을 다시 보여준다.
3. **사용자가 계획을 승인한 뒤에만** 같은 옵션에 `--yes`를 붙여 `run`을 실행한다. 크레딧이 실제로 빠지는 단계다. 영상 1개에 수 분이 걸리므로 백그라운드로 돌리고 끝나면 결과를 읽는다.
4. 결과를 보고한다: 만든 씬, 씬마다 쓴 크레딧, 남은 잔액, 대기 씬과 다시 실행할 시점(Flow 리셋).
5. 다음 단계는 shorts-video-qc다. 영상 검사를 거기서 한다. Flow 영상의 "Veo" 글자는 run이 생성 직후 qc.py로 지우고 출처를 `media_qc.json`에 남긴다.

`--scenes`로 이미 영상이 있는 씬을 고르면, 스크립트가 기존 영상을 `outputs/<pid>/videos_backup/`에 시각을 붙여 백업한 뒤 다시 만든다.

## 오류

- `ProfileLockedError`: 앱 서버가 같은 Flow 프로필로 다른 작업을 돌리는 중이다. 그 작업이 끝난 뒤 다시 실행한다.
- 실패한 씬이 있으면 스크립트는 그 뒤 씬을 만들지 않고 멈춘다. 원인을 확인하기 전에는 다시 실행하지 않는다. 같은 실패가 반복되면 크레딧만 빠진다.
- `gflow credits user`가 WireFormatError를 내면 Flow 잔액이 0이라는 뜻이다. 스크립트는 이 경우를 0으로 처리한다.

## 하지 않는 일

- 충전, 플랜 업그레이드, 결제 화면은 열지 않는다. 잔액이 모자라면 대기로 보고한다.
- 웹 UI에서 영상을 만드는 중에는 run을 동시에 실행하지 않는다. Higgsfield 동시 작업 한도는 1이고, Flow 프로필도 경합한다.
- feedback-regenerate, recommend-motion, apply-motion은 쓰지 않는다. 종량제 Claude API를 부른다. 프롬프트를 고쳐야 하면 shorts-handoff의 scenes를 다시 적용하거나 `video_scenes.json`을 직접 고친다.
- 계정 이메일을 출력하거나 보고에 넣지 않는다.
