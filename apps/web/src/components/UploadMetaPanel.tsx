import { useEffect, useState } from "react";
import type { CSSProperties } from "react";
import { draftUploadMeta, fetchUploadMeta, saveUploadMeta } from "../api";
import type { UploadMeta, UploadMetaResponse } from "../types";
import { buildSeoChecklist, seoScore } from "./seoChecklist";

type Props = {
  readonly projectId: string;
  /** 저장 성공 후 호출 (파이프라인 9단계 상태 갱신용) */
  readonly onSaved?: () => void;
};

const box: CSSProperties = {
  background: "rgba(0, 0, 0, 0.4)",
  border: "1px solid rgba(255, 255, 255, 0.12)",
  borderRadius: "10px",
  padding: "1.2rem",
  display: "flex",
  flexDirection: "column",
  gap: "0.9rem",
  color: "#e2e8f0"
};

const field: CSSProperties = {
  width: "100%",
  boxSizing: "border-box",
  background: "rgba(15, 23, 42, 0.8)",
  color: "#f1f5f9",
  border: "1px solid rgba(148, 163, 184, 0.35)",
  borderRadius: "8px",
  padding: "8px 10px",
  fontSize: "13px",
  fontFamily: "inherit"
};

const label: CSSProperties = { fontSize: "12px", fontWeight: 700, color: "#94a3b8" };
const smallButton: CSSProperties = { padding: "4px 10px", fontSize: "12px" };
const levelIcon = { error: "❌", warning: "⚠️", ok: "✅" } as const;
const levelColor = { error: "#f87171", warning: "#fbbf24", ok: "#4ade80" } as const;
const seoMark = { pass: "[ㅇ]", fail: "[x]", na: "[-]" } as const;
const seoColor = { pass: "#4ade80", fail: "#f87171", na: "#94a3b8" } as const;

const splitList = (value: string): string[] =>
  value
    .split(/[,\n]+/)
    .map((v) => v.trim())
    .filter(Boolean);

export function UploadMetaPanel({ projectId, onSaved }: Props) {
  const [data, setData] = useState<UploadMetaResponse | null>(null);
  const [meta, setMeta] = useState<UploadMeta | null>(null);
  const [hashtagsText, setHashtagsText] = useState("");
  const [tagsText, setTagsText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);

  const apply = (res: UploadMetaResponse) => {
    setData(res);
    setMeta(res.meta);
    setHashtagsText(res.meta.hashtags.join(" "));
    setTagsText(res.meta.tags.join(", "));
    setDirty(!res.saved);
  };

  const save = async () => {
    await run(() => saveUploadMeta(projectId, currentMeta()));
    onSaved?.();
  };

  const run = async (action: () => Promise<UploadMetaResponse>) => {
    setBusy(true);
    setError(null);
    try {
      apply(await action());
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    void run(() => fetchUploadMeta(projectId));
  }, [projectId]);

  if (!meta) {
    return (
      <div style={box}>
        <strong style={{ color: "#38bdf8" }}>📤 YouTube 업로드 정보</strong>
        <span style={{ fontSize: "13px" }}>{error ? `불러오기 실패: ${error}` : "불러오는 중..."}</span>
      </div>
    );
  }

  const update = (patch: Partial<UploadMeta>) => {
    setMeta({ ...meta, ...patch });
    setDirty(true);
  };

  const currentMeta = (): UploadMeta => ({
    ...meta,
    hashtags: hashtagsText.split(/[\s,]+/).filter(Boolean),
    tags: splitList(tagsText)
  });

  const copy = async (key: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(key);
      window.setTimeout(() => setCopied((c) => (c === key ? null : c)), 1500);
    } catch {
      setError("클립보드 복사에 실패했습니다.");
    }
  };

  const copyButton = (key: string, text: string) => (
    <button type="button" className="secondary-button" style={smallButton} onClick={() => void copy(key, text)}>
      {copied === key ? "✔ 복사됨" : "📋 복사"}
    </button>
  );

  const hashtagsPreview = hashtagsText
    .split(/[\s,]+/)
    .filter(Boolean)
    .map((h) => (h.startsWith("#") ? h : `#${h}`))
    .join(" ");
  const seoItems = buildSeoChecklist({
    title: meta.title,
    description: meta.description,
    hashtags: hashtagsText.split(/[\s,]+/).filter(Boolean),
    tags: splitList(tagsText),
    focusKeyword: meta.focus_keyword ?? ""
  });
  const score = seoScore(seoItems);
  const descriptionForCopy = hashtagsPreview ? `${meta.description.trimEnd()}\n\n${hashtagsPreview}` : meta.description;

  return (
    <div style={box}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
        <strong style={{ color: "#38bdf8", fontSize: "0.95rem" }}>📤 YouTube 업로드 정보</strong>
        <div style={{ display: "flex", gap: "6px", alignItems: "center" }}>
          <span style={{ fontSize: "12px", color: dirty ? "#fbbf24" : "#4ade80" }}>
            {dirty ? "저장 안 됨" : `저장됨${meta.updated_at ? ` · ${meta.updated_at.replace("T", " ")}` : ""}`}
          </span>
          <button
            type="button"
            className="secondary-button"
            style={smallButton}
            disabled={busy}
            onClick={() => {
              if (!dirty || window.confirm("편집한 내용을 버리고 대본 후보 기반 초안으로 바꿀까요?")) {
                void run(() => draftUploadMeta(projectId));
              }
            }}
          >
            ↺ 초안 다시 만들기
          </button>
          <button
            type="button"
            className="secondary-button"
            style={{ ...smallButton, borderColor: "#38bdf8" }}
            disabled={busy}
            onClick={() => void save()}
          >
            💾 저장 + 정책 점검
          </button>
        </div>
      </div>

      {error && <div style={{ color: "#f87171", fontSize: "12px" }}>❌ {error}</div>}

      <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <span style={label}>제목 ({meta.title.length}/100자 · Shorts 피드 권장 40자 이내)</span>
          {copyButton("title", meta.title)}
        </div>
        <input style={field} value={meta.title} onChange={(e) => update({ title: e.target.value })} />
        {meta.title_options.length > 1 && (
          <div style={{ display: "flex", flexWrap: "wrap", gap: "6px" }}>
            {meta.title_options.map((opt) => (
              <button
                key={opt}
                type="button"
                className="secondary-button"
                style={{ ...smallButton, fontWeight: 500, opacity: opt === meta.title ? 1 : 0.75 }}
                onClick={() => update({ title: opt })}
              >
                {opt === meta.title ? "● " : ""}
                {opt}
              </button>
            ))}
          </div>
        )}
      </div>

      <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <span style={label}>설명 (복사 시 해시태그가 마지막 줄에 붙습니다)</span>
          {copyButton("description", descriptionForCopy)}
        </div>
        <textarea
          style={{ ...field, minHeight: "170px", resize: "vertical" }}
          value={meta.description}
          onChange={(e) => update({ description: e.target.value })}
        />
      </div>

      <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <span style={label}>해시태그 (공백 구분, 처음 3개가 제목 위에 표시)</span>
          {copyButton("hashtags", hashtagsPreview)}
        </div>
        <input
          style={field}
          value={hashtagsText}
          onChange={(e) => {
            setHashtagsText(e.target.value);
            setDirty(true);
          }}
        />
      </div>

      <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <span style={label}>태그 (쉼표 구분, 전체 500자 이내)</span>
          {copyButton("tags", splitList(tagsText).join(", "))}
        </div>
        <input
          style={field}
          value={tagsText}
          onChange={(e) => {
            setTagsText(e.target.value);
            setDirty(true);
          }}
        />
      </div>

      <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
        <span style={label}>핵심 키워드 (SEO 체크 기준 · 제목 앞쪽·설명 첫 150자·태그에 들어가야 함)</span>
        <input
          style={field}
          value={meta.focus_keyword ?? ""}
          placeholder="예: 한국 드라마"
          onChange={(e) => update({ focus_keyword: e.target.value })}
        />
      </div>

      <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <span style={label}>고정 댓글 (댓글 참여 유도)</span>
          {copyButton("pinned", meta.pinned_comment)}
        </div>
        <textarea
          style={{ ...field, minHeight: "56px", resize: "vertical" }}
          value={meta.pinned_comment}
          onChange={(e) => update({ pinned_comment: e.target.value })}
        />
      </div>

      <div style={{ display: "flex", gap: "16px", flexWrap: "wrap", fontSize: "13px" }}>
        <label style={{ display: "flex", gap: "6px", alignItems: "center" }}>
          <input
            type="checkbox"
            checked={meta.altered_content}
            onChange={(e) => update({ altered_content: e.target.checked })}
          />
          변경/합성 콘텐츠 공개 (실제처럼 보이는 AI 장면)
        </label>
        <label style={{ display: "flex", gap: "6px", alignItems: "center" }}>
          <input
            type="checkbox"
            checked={meta.made_for_kids}
            onChange={(e) => update({ made_for_kids: e.target.checked })}
          />
          아동용 콘텐츠
        </label>
      </div>

      <div style={{ borderTop: "1px solid rgba(255,255,255,0.1)", paddingTop: "0.7rem" }}>
        <span style={label}>
          SEO 체크리스트 - {score.passed}/{score.total} (입력하는 대로 바로 점검 · [-]는 Shorts 해당 없음)
        </span>
        <ul style={{ listStyle: "none", padding: 0, margin: "6px 0 0", display: "flex", flexDirection: "column", gap: "5px" }}>
          {seoItems.map((item) => (
            <li key={item.label} style={{ fontSize: "12px" }}>
              <span style={{ color: seoColor[item.status], fontWeight: 700 }}>{seoMark[item.status]}</span>{" "}
              {item.label} - <span style={{ color: "#cbd5e1" }}>{item.detail}</span>
              {item.status !== "pass" && item.hint ? (
                <div style={{ color: "#94a3b8", margin: "2px 0 0 28px" }}>💡 {item.hint}</div>
              ) : null}
            </li>
          ))}
        </ul>
      </div>

      {data && (
        <div style={{ borderTop: "1px solid rgba(255,255,255,0.1)", paddingTop: "0.7rem" }}>
          <span style={label}>정책 점검 {dirty ? "(마지막 저장 기준 — 저장하면 다시 점검)" : ""}</span>
          <ul style={{ listStyle: "none", padding: 0, margin: "6px 0 0", display: "flex", flexDirection: "column", gap: "4px" }}>
            {data.checks.map((c) => (
              <li key={c.message} style={{ fontSize: "12px", color: levelColor[c.level] }}>
                {levelIcon[c.level]} {c.message}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
