export type Level = 'low' | 'medium' | 'high';
export type ScoreStatus = 'ready' | 'pending' | 'invalid' | 'unavailable';

/** 서버 /v1/scores:batch 응답 항목 */
export interface ScoreResult {
  url: string;
  status: ScoreStatus;
  blog_id: string | null;
  score: number | null;
  level: Level | null;
  reasons: string[];
  source?: 'blog' | 'cafe';
  /** full: 수집한 글로 판정, snippet: 검색 결과의 제목·요약문만으로 판정 */
  basis?: 'full' | 'snippet';
}

/** 수집할 수 없는 글(카페)을 검색 결과 문구로 판정할 때 보내는 항목 */
export interface SnippetItem {
  url: string;
  title: string;
  snippet: string;
}

/** 사용자가 연 카페 글의 본문 (서버 /v1/articles:score 요청) */
export interface ArticleItem {
  url: string;
  title: string;
  paragraphs: string[];
  headings: string[];
  links: string[];
}

export type FeedbackLabel = 'spam' | 'ok';
/** 피드백할 때 사용자가 본 판정 */
export interface ShownScore {
  basis: 'full' | 'snippet';
  score: number;
}

export type Message =
  | { type: 'scores'; urls: string[] }
  | { type: 'snippetScores'; items: SnippetItem[] }
  | { type: 'articleScore'; item: ArticleItem }
  | { type: 'feedback'; url: string; label: FeedbackLabel; shown?: ShownScore };

export type ScoresResponse = { ok: true; results: ScoreResult[] } | { ok: false; error: string };
export type ArticleResponse = { ok: true; result: ScoreResult } | { ok: false; error: string };
export type FeedbackResponse = { ok: boolean; error?: string };
