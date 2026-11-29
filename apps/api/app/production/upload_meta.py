"""YouTube 업로드 메타데이터(제목·설명·해시태그·태그·고정 댓글) 초안 생성과 정책 점검.

LLM을 호출하지 않는다. 대본 후보(selected_script_candidate.json)에 이미 있는
제목 후보·설명·태그·팩트체크 결과를 조합해 초안을 만들고, YouTube 업로드 제한을
규칙으로 점검한다.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

UPLOAD_META_FILENAME = "upload_meta.json"

TITLE_MAX = 100  # YouTube 제목 하드 리밋
TITLE_SHORTS_VISIBLE = 40  # Shorts 피드에서 잘리지 않는 대략적 길이
DESCRIPTION_MAX = 5000
TAGS_TOTAL_MAX = 500  # 태그 칸 전체 글자 수 (쉼표 포함)
HASHTAGS_IGNORED_OVER = 60  # 60개 초과 시 YouTube가 모든 해시태그를 무시
HASHTAGS_SHOWN_ABOVE_TITLE = 3


class UploadMeta(BaseModel):
    title: str = ""
    title_options: list[str] = Field(default_factory=list)
    description: str = ""
    hashtags: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    focus_keyword: str = ""  # SEO 핵심 키워드 (제목·설명 앞부분·태그에 들어가야 함)
    pinned_comment: str = ""
    altered_content: bool = False
    made_for_kids: bool = False
    updated_at: str | None = None


class PolicyCheck(BaseModel):
    level: Literal["error", "warning", "ok"]
    message: str


class UploadMetaResponse(BaseModel):
    meta: UploadMeta
    checks: list[PolicyCheck]
    saved: bool
    description_with_hashtags: str


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def normalize_hashtag(raw: str) -> str:
    tag = re.sub(r"\s+", "", raw.strip()).lstrip("#")
    return f"#{tag}" if tag else ""


def _split_hashtags(raw: object) -> list[str]:
    if isinstance(raw, list):
        items = [str(x) for x in raw]
    else:
        items = re.split(r"[\s,]+", str(raw or ""))
    seen: list[str] = []
    for item in items:
        tag = normalize_hashtag(item)
        if tag and tag not in seen:
            seen.append(tag)
    return seen


def _split_keywords(raw: object) -> list[str]:
    items = raw if isinstance(raw, list) else str(raw or "").split(",")
    seen: list[str] = []
    for item in items:
        word = str(item).strip().lstrip("#")
        if word and word not in seen:
            seen.append(word)
    return seen


def _verified_sources(candidate: dict) -> list[str]:
    """설명란에 넣을 검증된 수치 주장만 고른다 (숫자가 없는 주장은 출처 표기 의미가 적다)."""
    lines: list[str] = []
    for qa in candidate.get("fact_check_qa") or []:
        if not isinstance(qa, dict) or qa.get("status") != "verified":
            continue
        claim = str(qa.get("claim") or "").strip()
        if claim and re.search(r"\d", claim):
            lines.append(f"- {claim}")
    return lines


def build_draft(project_dir: Path) -> UploadMeta:
    """대본 후보 데이터로 업로드 메타데이터 초안을 만든다."""
    candidate = _read_json(project_dir / "selected_script_candidate.json")
    project = _read_json(project_dir / "project.json")

    base_title = str(project.get("project_title") or candidate.get("title") or "").strip()
    if base_title == "untitled":
        base_title = ""
    options: list[str] = []
    for t in [base_title, *(candidate.get("title_options") or [])]:
        t = str(t).strip()
        if t and t not in options:
            options.append(t)

    hashtags = _split_hashtags(candidate.get("tags"))[:HASHTAGS_SHOWN_ABOVE_TITLE]

    question = str(candidate.get("main_curiosity_question") or "").strip()
    parts = [str(candidate.get("description") or "").strip()]
    if question:
        parts.append(f"{question} 댓글로 알려주세요 👇")
    sources = _verified_sources(candidate)
    if sources:
        parts.append("📌 확인된 사실\n" + "\n".join(sources))
    description = "\n\n".join(p for p in parts if p)

    tail = str((candidate.get("loop_design") or {}).get("tail_bridge") or "").strip()
    pinned = question or tail

    tags = _split_keywords(candidate.get("keywords"))
    return UploadMeta(
        title=options[0] if options else "",
        title_options=options,
        description=description,
        hashtags=hashtags,
        tags=tags,
        focus_keyword=tags[0] if tags else "",
        pinned_comment=pinned,
    )


def load_upload_meta(project_dir: Path) -> UploadMeta | None:
    path = project_dir / UPLOAD_META_FILENAME
    if not path.exists():
        return None
    return UploadMeta.model_validate(_read_json(path))


def save_upload_meta(project_dir: Path, meta: UploadMeta) -> UploadMeta:
    cleaned = meta.model_copy(
        update={
            "title": meta.title.strip(),
            "hashtags": _split_hashtags(meta.hashtags),
            "tags": _split_keywords(meta.tags),
            "updated_at": datetime.now().isoformat(timespec="seconds"),
        }
    )
    (project_dir / UPLOAD_META_FILENAME).write_text(
        json.dumps(cleaned.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return cleaned


def description_with_hashtags(meta: UploadMeta) -> str:
    """YouTube 설명란에 그대로 붙여 넣을 텍스트 (해시태그는 마지막 줄)."""
    tags_line = " ".join(meta.hashtags)
    if not tags_line:
        return meta.description
    return f"{meta.description.rstrip()}\n\n{tags_line}" if meta.description.strip() else tags_line


def check_policy(meta: UploadMeta, project_dir: Path | None = None) -> list[PolicyCheck]:
    checks: list[PolicyCheck] = []

    def add(level: Literal["error", "warning", "ok"], message: str) -> None:
        checks.append(PolicyCheck(level=level, message=message))

    title = meta.title.strip()
    if not title:
        add("error", "제목이 비어 있습니다.")
    elif len(title) > TITLE_MAX:
        add("error", f"제목이 {len(title)}자로 YouTube 제한({TITLE_MAX}자)을 넘습니다.")
    elif len(title) > TITLE_SHORTS_VISIBLE:
        add("warning", f"제목이 {len(title)}자입니다. Shorts 피드에서는 약 {TITLE_SHORTS_VISIBLE}자 이후가 잘릴 수 있습니다.")
    else:
        add("ok", f"제목 길이 {len(title)}자 (Shorts 피드에서 잘리지 않음)")
    if re.search(r"[<>]", title):
        add("error", "제목에 '<' 또는 '>' 문자는 쓸 수 없습니다.")

    full_desc = description_with_hashtags(meta)
    if len(full_desc) > DESCRIPTION_MAX:
        add("error", f"설명이 {len(full_desc)}자로 제한({DESCRIPTION_MAX}자)을 넘습니다.")
    if re.search(r"[<>]", full_desc):
        add("error", "설명에 '<' 또는 '>' 문자는 쓸 수 없습니다.")

    n_hash = len(meta.hashtags)
    if n_hash > HASHTAGS_IGNORED_OVER:
        add("error", f"해시태그가 {n_hash}개입니다. {HASHTAGS_IGNORED_OVER}개를 넘으면 YouTube가 모든 해시태그를 무시합니다.")
    elif n_hash > HASHTAGS_SHOWN_ABOVE_TITLE:
        add("warning", f"해시태그 {n_hash}개 중 처음 {HASHTAGS_SHOWN_ABOVE_TITLE}개만 제목 위에 표시됩니다.")
    elif n_hash == 0:
        add("warning", "해시태그가 없습니다. 1~3개를 권장합니다.")
    else:
        add("ok", f"해시태그 {n_hash}개 (모두 제목 위에 표시)")
    if any(" " in h or h == "#" for h in meta.hashtags):
        add("error", "해시태그에 공백이 있으면 링크가 끊깁니다.")

    tags_len = len(",".join(meta.tags))
    if tags_len > TAGS_TOTAL_MAX:
        add("error", f"태그 칸이 {tags_len}자로 제한({TAGS_TOTAL_MAX}자)을 넘습니다.")

    if meta.altered_content:
        add("ok", "변경/합성 콘텐츠 공개: 예 (실제처럼 보이는 AI 장면이 있을 때 필요)")
    else:
        add("warning", "변경/합성 콘텐츠 공개: 아니요 — 실존 인물·실제 장소·실제 사건처럼 보이는 AI 장면이 있으면 '예'로 바꿔야 합니다. 명백한 애니메이션·클레이 스타일은 '아니요'로 충분합니다.")

    if project_dir is not None:
        candidate = _read_json(project_dir / "selected_script_candidate.json")
        unverified = [
            str(qa.get("claim") or "").strip()
            for qa in candidate.get("fact_check_qa") or []
            if isinstance(qa, dict) and qa.get("status") != "verified" and qa.get("claim")
        ]
        for claim in unverified:
            add("warning", f"확인되지 않은 주장: {claim} — 설명란에 단정적으로 쓰지 마세요.")

    return checks


def build_response(project_dir: Path, meta: UploadMeta, saved: bool) -> UploadMetaResponse:
    return UploadMetaResponse(
        meta=meta,
        checks=check_policy(meta, project_dir),
        saved=saved,
        description_with_hashtags=description_with_hashtags(meta),
    )
