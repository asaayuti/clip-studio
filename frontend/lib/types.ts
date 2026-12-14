export type JobForm = {
  source: string;
  preset: string;
  top: number;
  min_len: number;
  max_len: number;
  duration_plan: string;
  exclude: string;
  include: string;
  limit: number | null;
  dry_run: boolean;
  contact_sheet: boolean;
  debug: boolean;

  vertical: boolean;
  layout: "split" | "single";
  facecam: string;
  facecam_detect: "auto" | "yunet" | "skin";
  no_facecam_preset: boolean;
  facecam_ratio: number;
  facecam_fill: "blur" | "black" | "cover" | "mirror";
  game_rect: string;
  game_fit: "cover" | "contain";
  reframe: "center" | "face";
  template: string;
  title: string;
  hook: string;
  tag: string;
  hook_duration: number;
  hook_overlay: boolean;
  hook_style: "white" | "dark";

  captions: boolean;
  caption_lang: string;
  caption_model: "tiny" | "base" | "small" | "medium";
  caption_style: string;
  caption_animation: "fade" | "pop" | "none";
  caption_words: number;
  caption_pos: "auto" | "bottom" | "top" | "seam";
  caption_source: "streamer" | "all";
  caption_ocr: boolean;
  caption_nsp: number;
  caption_prompt: string;
  caption_box: boolean | null;
  caption_uppercase: boolean | null;
  snap_sentences: boolean;

  watermark: string;
  watermark_pos: "tr" | "tl" | "br" | "bl";
  watermark_width: number;
  watermark_margin: number;
  watermark_opacity: number;
  watermark_cover: number;
  outro: string;
  outro_mute: boolean;
  loudnorm: boolean;

  poster: boolean;
  thumbnail: boolean;
  thumbnail_style: string;
  thumbnail_text: string;
  post_auto: boolean;
  post_caption: string;
  hashtags: string;

  chat: string;
  filter_cutscene: boolean;
  filter_cutscene_ratio: number;
  filter_black: number;
  filter_motion: number;
  no_filter: boolean;
  no_motion: boolean;
  no_cache: boolean;
  no_skip_used: boolean;
  crf: number;
  fetch_format: string;
  workers: number;
};

export type Clip = {
  file: string;
  start: number;
  end: number;
  score?: number;
  size_mb?: number;
  peak?: number;
  url?: string;
  poster?: string;
  thumbnail?: string;
  poster_url?: string;
  thumbnail_url?: string;
  caption_url?: string;
  captions?: {
    language?: string;
    lines?: number;
    file?: string;
    srt?: string;
    style?: string;
    animation?: string;
    ocr?: boolean;
    transcribe_s?: number;
  };
  post_caption?: {
    file?: string;
    hashtags?: string;
    auto?: boolean;
  };
};

export type Job = {
  id: string;
  status: "queued" | "running" | "done" | "failed" | "cancelled";
  source: string;
  preset: string;
  outdir: string;
  created_at: number;
  started_at?: number | null;
  finished_at?: number | null;
  returncode?: number | null;
  clip_count?: number;
  error?: string | null;
  logs?: string[];
  clips?: Clip[];
  contact_sheet_url?: string | null;
  clip_candidates?: ClipCandidate[];
};

export type ClipCandidate = {
  index: number;
  start: number;
  end: number;
  duration: number;
  score: number;
};

export type Preset = {
  key: string;
  name: string;
  description: string;
  defaults: Partial<JobForm>;
};

export type AssetOption = {
  value: string;
  name: string;
  size_mb: number | null;
};

export type AssetList = {
  watermark: AssetOption[];
  outro: AssetOption[];
  /** Jumlah aset yang disingkirkan dari galeri (file tetap di disk). */
  hidden_count: number;
};

export const DEFAULT_FORM: JobForm = {
  source: "",
  preset: "gameplay",
  top: 5,
  min_len: 20,
  max_len: 60,
  duration_plan: "",
  exclude: "",
  include: "",
  limit: null,
  dry_run: false,
  contact_sheet: true,
  debug: false,

  vertical: true,
  layout: "split",
  facecam: "1637,535,283,315",
  facecam_detect: "auto",
  no_facecam_preset: false,
  facecam_ratio: 0.5,
  facecam_fill: "blur",
  game_rect: "",
  game_fit: "cover",
  reframe: "center",
  template: "",
  title: "",
  hook: "",
  tag: "CLIP",
  hook_duration: 3,
  hook_overlay: false,
  hook_style: "white",

  captions: true,
  caption_lang: "id",
  caption_model: "small",
  caption_style: "default",
  caption_animation: "fade",
  caption_words: 3,
  caption_pos: "auto",
  caption_source: "all",
  caption_ocr: false,
  caption_nsp: 0.8,
  caption_prompt: "",
  caption_box: false,
  caption_uppercase: true,
  snap_sentences: false,

  watermark: "",
  watermark_pos: "tr",
  watermark_width: 22,
  watermark_margin: 3,
  watermark_opacity: 1,
  watermark_cover: 1,
  outro: "",
  outro_mute: false,
  loudnorm: false,

  poster: true,
  thumbnail: true,
  thumbnail_style: "impact",
  thumbnail_text: "",
  post_auto: true,
  post_caption: "",
  hashtags: "",

  chat: "",
  filter_cutscene: false,
  filter_cutscene_ratio: 0.34,
  filter_black: 0.45,
  filter_motion: 1.5,
  no_filter: false,
  no_motion: false,
  no_cache: false,
  no_skip_used: false,
  crf: 20,
  fetch_format: "",
  workers: 8,
};
