---
name: shorts-pipeline
description: shorts-auto 쇼츠 한 편을 레퍼런스부터 업로드 정보까지 순서대로 진행한다. 프로젝트가 몇 단계에 있는지 보고 다음 할 일과 맡을 skill(shorts-handoff, shorts-video-dispatch, shorts-video-qc)을 알려주며, Claude API 없이 TTS를 돌린다. "쇼츠 만들자", "다음 단계", "어디까지 했지", "파이프라인", "TTS 생성" 요청에 사용.
---

# shorts-pipeline

전체 흐름과 비용 규칙은 `docs/workflow.md`에 있다. 이 skill은 순서만 잡고, 단계별 작업은 각 skill에 넘긴다.

도우미: `.claude/skills/shorts-pipeline/scripts/pipeline.py` (저장소 루트에서 `python`으로 실행)

```bash
P=.claude/skills/shorts-pipeline/scripts/pipeline.py
python $P status            # 서버 상태 + 프로젝트별 다음 단계
python $P status <pid>      # 단계별 완료 여부와 다음 할 일 (파일만 봄, 무료)
python $P tts <pid>         # TTS + 자막 정렬. Claude 교정 없이 실행 (로컬, 무료)
```

## 시작할 때

1. `status`를 실행한다. API나 웹이 꺼져 있으면 저장소 루트에서 `pnpm dev:api`, `pnpm dev:web`을 백그라운드로 켠다. API 서버는 코드를 바꿔도 다시 시작하지 않는다.
2. 사용자가 프로젝트를 말하지 않았으면 목록을 보여주고 고르게 한다. 새 편이면 웹 UI에서 레퍼런스를 고르는 것부터다.
3. `status <pid>`의 `다음:` 줄에 나온 단계를 진행하고, 끝나면 다시 `status <pid>`로 확인한다.

## 단계와 담당

| 단계 | 담당 | 비용 |
|---|---|---|
| 1 레퍼런스 · 2 오디오 · 3 STT | 웹 UI 버튼 | 무료 |
| 4 분석 · 5 후보 · 6 최종 대본 | **shorts-handoff** (후보 선택은 사용자가 정함) | 0 (세션이 씀) |
| 7-1 TTS | `pipeline.py tts` | 0 |
| 컨셉 키트·씬 프롬프트 | **shorts-handoff** `scenes` (TTS 뒤에 하면 씬 길이가 맞춰짐) | 0 |
| 7-2 에셋 시트 · 7-3 씬 이미지 | 웹 UI 버튼. 모델은 Flow를 고른다 | 0 (실패한 씬만 Higgsfield 2cr) |
| 이미지 워터마크 | **shorts-video-qc** `clean-images` (영상 만들기 전에) | 0 |
| 7-4 씬 영상 | **shorts-video-dispatch** (계획을 보여주고 승인 후 run) | Flow·Higgsfield 크레딧 |
| QC | **shorts-video-qc** (z.ai 검사, bad 씬은 dispatch로 다시 만듦) | z.ai 구독 |
| 8 렌더 · 9 업로드 정보 | 웹 UI 버튼. 업로드 문구는 세션에서 SEO 체크리스트로 다듬기 | 0 |

## TTS

- 웹 UI의 TTS 버튼은 누르지 않는다. 자막 정렬 단계가 종량제 Claude API로 STT를 교정한다.
- `tts`는 같은 앱 경로를 키를 비운 채 부르고, Qwen3-TTS 서버에 Base 1.7B 모델을 먼저 올린다. 모델 없이 생성하면 서버가 죽은 적이 있다.
- 서버에 연결하지 못하면(exit 3) 사용자에게 Pinokio에서 Qwen3-TTS를 켜 달라고 한다.
- 끝나면 `final_script.md`와 `raw_stt.json`을 비교해 STT가 틀린 글자를 `raw_stt.json`에서 직접 고친다(예: 내가→네가).

## 멈추고 묻는 곳

- 대본 후보 선택, 영상 생성 계획 승인, bad 씬 다시 만들기. 셋 다 사용자가 정한다.
- 크레딧이 모자라면 대기로 보고한다. 충전이나 결제는 하지 않는다.

## 누르지 않는 웹 UI 버튼 (종량제 Claude API)

분석, 후보 생성, 최종화, TTS(정렬 교정), feedback-regenerate, recommend-motion, apply-motion.
