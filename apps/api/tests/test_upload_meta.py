import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app
from app.production.upload_meta import UploadMeta, check_policy, description_with_hashtags
from app.projects.service import create_project


def _setup(tmp_path: Path):
    client = TestClient(create_app(repo_root=tmp_path))
    outputs_dir = tmp_path / "outputs"
    project = create_project(outputs_dir, project_title="영웅 vs 가족", now="261129_1200")
    proj_dir = outputs_dir / project.project_id
    (proj_dir / "selected_script_candidate.json").write_text(
        json.dumps(
            {
                "title": "후보 제목",
                "title_options": ["옵션 A", "영웅 vs 가족"],
                "description": "영상 설명입니다.",
                "tags": "#한류 #K 드라마 #오징어게임 #해외반응",
                "keywords": "한류, K드라마, 한류",
                "main_curiosity_question": "여러분은 어느 쪽인가요?",
                "fact_check_qa": [
                    {"claim": "엔드게임 약 27억 9천만 달러", "status": "verified"},
                    {"claim": "평론가 발언", "status": "verified"},
                    {"claim": "출처 불명 주장", "status": "unverified"},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return client, project.project_id, proj_dir


def test_get_returns_unsaved_draft_from_candidate(tmp_path: Path):
    client, pid, _ = _setup(tmp_path)
    resp = client.get(f"/api/projects/{pid}/production/upload-meta")
    assert resp.status_code == 200
    data = resp.json()
    meta = data["meta"]
    assert data["saved"] is False
    assert meta["title"] == "영웅 vs 가족"
    assert meta["title_options"] == ["영웅 vs 가족", "옵션 A"]
    assert meta["hashtags"] == ["#한류", "#K", "#드라마"]
    assert meta["tags"] == ["한류", "K드라마"]
    assert meta["pinned_comment"] == "여러분은 어느 쪽인가요?"
    assert "엔드게임 약 27억 9천만 달러" in meta["description"]
    assert "평론가 발언" not in meta["description"]
    assert any("출처 불명 주장" in c["message"] for c in data["checks"])
    assert data["description_with_hashtags"].endswith("#한류 #K #드라마")


def test_put_saves_and_get_returns_saved(tmp_path: Path):
    client, pid, proj_dir = _setup(tmp_path)
    payload = {"title": " 새 제목 ", "description": "설명", "hashtags": ["쇼츠", "#K 드라마"], "tags": ["a", " a ", "b"]}
    resp = client.put(f"/api/projects/{pid}/production/upload-meta", json=payload)
    assert resp.status_code == 200
    assert resp.json()["saved"] is True
    stored = json.loads((proj_dir / "upload_meta.json").read_text(encoding="utf-8"))
    assert stored["title"] == "새 제목"
    assert stored["hashtags"] == ["#쇼츠", "#K드라마"]
    assert stored["tags"] == ["a", "b"]

    again = client.get(f"/api/projects/{pid}/production/upload-meta").json()
    assert again["saved"] is True
    assert again["meta"]["title"] == "새 제목"

    draft = client.post(f"/api/projects/{pid}/production/upload-meta/draft").json()
    assert draft["saved"] is False
    assert draft["meta"]["title"] == "영웅 vs 가족"


def test_policy_checks_limits():
    meta = UploadMeta(
        title="가" * 101,
        description="<b>",
        hashtags=[f"#t{i}" for i in range(61)],
        tags=["x" * 300, "y" * 300],
    )
    errors = [c.message for c in check_policy(meta) if c.level == "error"]
    assert any("100자" in m for m in errors)
    assert any("모든 해시태그를 무시" in m for m in errors)
    assert any("500자" in m for m in errors)
    assert any("'<'" in m for m in errors)


def test_policy_ok_for_short_title_and_three_hashtags():
    meta = UploadMeta(title="짧은 제목", description="설명", hashtags=["#a", "#b", "#c"])
    checks = check_policy(meta)
    assert not [c for c in checks if c.level == "error"]
    assert description_with_hashtags(meta) == "설명\n\n#a #b #c"
