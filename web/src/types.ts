export interface Snapshot {
  archive: string;
  title: string;
  date: string;
  uuid: string;
}

export interface Citation {
  article: string;
  section: string;
  section_path: string;
  path: string;
  anchor: string | null;
  url: string;
  source_url: string;
  snapshot_uuid: string;
  snapshot_date: string;
}

export interface AnswerImage {
  path: string;
  url: string;
  kind: string;
  caption: string;
  alt: string;
  license: string;
  attribution: string;
}

export interface AnswerFormula {
  tex: string;
  mathml: string;
  alt: string;
  media: AnswerImage | null;
}

export interface AnswerTable {
  headers: string[][];
  cells: string[];
  caption: string;
}

export interface AnswerUnit {
  unit_type: string;
  text: string;
  citation: Citation;
  images: AnswerImage[];
  formulas: AnswerFormula[];
  table: AnswerTable | null;
}

export interface NearbyArticle {
  title: string;
  path: string;
  url: string;
  snippet: string;
}

export interface AskResponse {
  query: string;
  language: "en";
  snapshot: Snapshot;
  refused: boolean;
  reason: string | null;
  units: AnswerUnit[];
  nearby: NearbyArticle[];
}

export interface Health {
  status: string;
  version: string;
  archive: {
    path: string;
    title: string;
    language: string;
    snapshot_date: string;
    flavour: string;
    uuid: string;
    article_count: number;
  };
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
  answer?: AskResponse;
  error?: string;
}
