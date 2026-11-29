/**
 * YouTube 업로드 SEO 체크리스트 (루트의 "SEO 체크리스트.md" 12개 항목).
 * Shorts에서는 챕터가 표시되지 않고 설명의 링크도 클릭되지 않으므로 두 항목은 "참고(Shorts 해당 없음)"로 표시한다.
 */

export type SeoStatus = "pass" | "fail" | "na";

export interface SeoItem {
  readonly label: string;
  readonly status: SeoStatus;
  readonly detail: string;
  /** 통과하지 못했을 때 보여줄 개선 제안 */
  readonly hint?: string;
}

export interface SeoInput {
  readonly title: string;
  readonly description: string;
  readonly hashtags: readonly string[];
  readonly tags: readonly string[];
  readonly focusKeyword: string;
}

const norm = (v: string) => v.replace(/\s+/g, "").toLowerCase();

export function buildSeoChecklist({ title, description, hashtags, tags, focusKeyword }: SeoInput): SeoItem[] {
  const kw = focusKeyword.trim();
  const titleLen = title.trim().length;
  const kwIndex = kw ? norm(title).indexOf(norm(kw)) : -1;
  const descLen = description.trim().length;
  const tagChars = tags.join("").length;
  const titleNorm = norm(title);
  const overlapping = tags.filter((t) => t.trim() && titleNorm.includes(norm(t)));
  const inlineHashtags = description.match(/(^|\s)#[^\s#]+/g) ?? [];
  const hashtagCount = new Set([...hashtags, ...inlineHashtags.map((h) => h.trim())].map(norm)).size;
  const chapterCount = (description.match(/^\s*\(?\d{1,2}:\d{2}\)?\s+\S/gm) ?? []).length;
  const hasLink = /https?:\/\/\S+/.test(description);

  const ok = (cond: boolean): SeoStatus => (cond ? "pass" : "fail");

  return [
    {
      label: "제목 길이 15~60자",
      status: ok(titleLen >= 15 && titleLen <= 60),
      detail: `${titleLen}자`,
      hint: titleLen < 15 ? "검색어가 들어갈 여지가 없습니다. 핵심 키워드와 궁금증을 붙여 15자 이상으로." : "60자를 넘으면 잘립니다. 뒷부분을 줄이세요."
    },
    {
      label: "제목에 핵심 키워드 포함",
      status: kw ? ok(kwIndex >= 0) : "fail",
      detail: kw ? `"${kw}"` : "핵심 키워드 미지정",
      hint: kw ? `제목에 "${kw}"를 그대로 넣으세요.` : "핵심 키워드 칸에 이 영상의 대표 검색어를 1개 정하세요."
    },
    {
      label: "핵심 키워드를 제목 앞쪽에 배치",
      status: kw && kwIndex >= 0 ? ok(kwIndex <= Math.max(10, titleNorm.length / 3)) : "fail",
      detail: kwIndex >= 0 ? `${kwIndex + 1}번째 글자부터` : "-",
      hint: "모바일에서는 제목 앞 20자 정도만 보입니다. 키워드를 맨 앞으로 옮기세요."
    },
    {
      label: "숫자·물음표 등 클릭 유도 요소",
      status: ok(/[0-9?？!]/.test(title)),
      detail: /[0-9?？!]/.test(title) ? "있음" : "없음",
      hint: "숫자(예: 27억 달러, 28일)나 물음표로 끝나는 질문형 제목이 클릭률을 올립니다."
    },
    {
      label: "설명 250자 이상",
      status: ok(descLen >= 250),
      detail: `${descLen}자`,
      hint: "영상 요약 + 근거 수치 + 질문 1개로 250자 이상 채우세요."
    },
    {
      label: "설명 첫 150자에 핵심 키워드",
      status: kw ? ok(norm(description.slice(0, 150)).includes(norm(kw))) : "fail",
      detail: kw ? (norm(description.slice(0, 150)).includes(norm(kw)) ? "포함" : "없음") : "-",
      hint: "검색 결과·더보기 전에 보이는 첫 문장에 핵심 키워드를 넣으세요."
    },
    {
      label: "태그 5개 이상",
      status: ok(tags.length >= 5),
      detail: `${tags.length}개`,
      hint: "핵심 키워드, 작품명, 장르, 비교 대상 등으로 5개 이상."
    },
    {
      label: "태그 총 500자 이하",
      status: ok(tags.length > 0 && tagChars <= 500),
      detail: `${tagChars}자`,
      hint: tags.length === 0 ? "태그를 먼저 입력하세요." : "500자를 넘으면 업로드가 거부됩니다."
    },
    {
      label: "제목과 겹치는 태그",
      status: ok(overlapping.length > 0),
      detail: `${overlapping.length}개${overlapping.length ? ` (${overlapping.slice(0, 3).join(", ")})` : ""}`,
      hint: "제목에 쓰인 단어를 태그에도 1개 이상 넣으면 연관성 신호가 강해집니다."
    },
    {
      label: "설명에 해시태그 1~15개",
      status: ok(hashtagCount >= 1 && hashtagCount <= 15),
      detail: `${hashtagCount}개`,
      hint: hashtagCount > 15 ? "15개를 넘으면 YouTube가 모든 해시태그를 무시합니다." : "#Shorts 포함 3개 내외를 권장합니다."
    },
    {
      label: "챕터(타임스탬프) 3개 이상",
      status: chapterCount >= 3 ? "pass" : "na",
      detail: chapterCount >= 3 ? `${chapterCount}개` : "Shorts 해당 없음",
      hint: "Shorts에는 챕터가 표시되지 않습니다. 롱폼에만 적용하세요."
    },
    {
      label: "설명에 링크(관련 영상·SNS)",
      status: hasLink ? "pass" : "na",
      detail: hasLink ? "있음" : "Shorts 해당 없음",
      hint: "Shorts 설명의 링크는 클릭되지 않습니다. 업로드 후 '관련 동영상' 연결이나 고정 댓글을 활용하세요."
    }
  ];
}

export function seoScore(items: readonly SeoItem[]): { passed: number; total: number } {
  const applicable = items.filter((i) => i.status !== "na");
  return { passed: applicable.filter((i) => i.status === "pass").length, total: applicable.length };
}
