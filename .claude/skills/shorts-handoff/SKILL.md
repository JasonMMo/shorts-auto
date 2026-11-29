---
name: shorts-handoff
description: shorts-auto 앱이 Claude API로 하던 글쓰기 단계(레퍼런스 분석·대본 후보·최종 대본·컨셉 키트와 씬 프롬프트)를 이 세션이 대신 쓰고 앱 상태에 적용한다. 종량제 API를 쓰지 않는다. "분석해줘", "대본 후보 만들어줘", "최종 대본", "씬 프롬프트 만들어줘", "handoff" 요청에 사용.
---

# shorts-handoff

앱의 `/reference/analyze`, `/scripts/candidates`, `/scripts/finalize`, 그리고 finalize가 자동으로 부르는 씬 생성은 모두 Claude API(종량제)를 쓴다. 이 skill에서는 같은 프롬프트를 세션이 받아 직접 답을 쓴다. 그 답은 앱의 검증, 상태 갱신, 파일 쓰기 코드를 그대로 거쳐 저장된다.

도우미: `.claude/skills/shorts-handoff/scripts/handoff.py`. 인자 없이 `python`으로 실행하면 된다. API 서버와 같은 uv 환경으로 알아서 다시 실행하고, anthropic·openai 클라이언트 생성을 막는다.

## 명령

```bash
H=.claude/skills/shorts-handoff/scripts/handoff.py
python $H projects                                  # 프로젝트 목록
python $H status <pid>                              # 단계 상태 + kind별 결과 파일 유무
python $H request <pid> <kind> <out.md> [--feedback "..."] [--style claymation]
python $H respond <pid> <kind> <answer.json> [--feedback "..."] [--style claymation]
python $H select  <pid> <candidate_id>              # 대본 후보 선택 (final 전에 필요)
```

kind: `analysis` → `candidates` → (`select`) → `final` → `scenes`

종료 코드: 0 성공, 2 검증 실패(답을 고쳐서 다시 respond), 3 선행 단계 없음, 1 그 밖의 오류.

## 순서

1. `status <pid>`로 현재 단계와 이미 있는 결과를 확인한다. 이미 결과가 있는 kind를 다시 쓰면 덮어쓰게 되므로 먼저 사용자에게 묻는다.
2. `request <pid> <kind> <scratchpad>/req_<kind>.md`로 프롬프트를 받아 끝까지 읽는다. 프롬프트 끝의 JSON 스키마가 정답 형식이다.
3. 답을 JSON 하나로 `<scratchpad>/<kind>_answer.json`에 쓴다. 코드 펜스와 설명 문장은 넣지 않는다.
4. `respond <pid> <kind> <answer.json>`을 실행한다. exit 2가 나오면 오류 메시지를 보고 JSON을 고쳐 다시 실행한다. 3번 실패하면 멈추고 사용자에게 보고한다.
5. 결과(추천 주제 수, 후보 제목과 글자 수, TTS 검증, 루프 점수, 씬 수와 총 길이)를 한국어로 짧게 보고한다.

analysis와 candidates는 respond 전에 먼저 검증한다. 검증에 실패하면 프로젝트는 그대로 남는다.

## kind별 주의

- **analysis**: 외국어 원본에 한국어 내레이션이 섞인 영상은 STT가 틀리기 쉽다. `reference_script.md`가 이상하면 화면 자막(burned-in)이나 rea-video 결과를 기준으로 삼는다. 추천 주제는 5개를 쓴다.
- **candidates**: 후보는 `draft_a`, `draft_b` 2개다. 후보마다 스키마의 필수 필드를 모두 채운다.
- **final**: 먼저 `select`로 후보를 골라야 한다. `final_script`는 TTS가 그대로 읽을 문장이다. 숫자와 영어는 읽히는 대로 쓴다. 끝 문장은 첫 문장으로 자연스럽게 이어지게(루프) 쓴다.
- **scenes**: TTS 이후에 실행하면 STT 타이밍에 맞춰 씬 길이를 보정한다. 내레이션 한 구절이 씬 하나다. `narration`은 최종 대본 문장을 그대로 옮긴다. 이미지·영상 프롬프트는 영어로 쓴다. 실존 영화 캐릭터나 배우의 얼굴은 넣지 않는다. 스타일은 `--style`(기본 claymation)로 정한다.

## 하지 않는 일

- 앱 UI의 Claude 버튼(분석, 후보 생성, 최종화, feedback-regenerate, recommend-motion, apply-motion)은 누르지 않는다. 종량제 API가 호출된다.
- 앱의 프롬프트 소스(`apps/api/app/**`)는 고치지 않는다. 답이 검증을 통과하지 못하면 답을 고친다.
- 이미지·영상 생성은 이 skill의 일이 아니다. 그 작업은 shorts-video-dispatch에서 한다.
