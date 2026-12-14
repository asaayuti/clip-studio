export type Lang = "en" | "id";

export const LANGS: Lang[] = ["en", "id"];
export const LANG_KEY = "clip-studio-lang";
export const DEFAULT_LANG: Lang = "en";

type LayoutText = { name: string; hint: string };

export type Dict = {
  brandTag: string;
  apiOnline: string;
  apiOffline: string;
  formModeAria: string;
  modeSimple: string;
  modeAdvanced: string;
  modeHintAdvanced: string;
  modeHintSimple: string;

  sourceSection: string;
  sourceSubtitle: string;
  sourceLabel: string;
  sourceHint: string;
  sourcePlaceholder: string;
  presetsLoading: string;
  customTitle: string;
  customHint: string;
  customNamePlaceholder: string;
  customSave: string;
  customEmpty: string;
  customMeta: (clips: number, min: number, max: number, layout: string) => string;
  customDeleteAria: (name: string) => string;
  delete: string;
  dryRunNoEncode: string;
  contactSheet: string;
  signalDebug: string;

  clipsSection: string;
  clipsSubtitle: string;
  clipCount: string;
  minSeconds: string;
  maxSeconds: string;
  manualRanges: string;
  durationPlan: string;
  durationPlanHint: string;
  durationPlanPlaceholder: string;
  firstMinutes: string;
  firstMinutesHint: string;
  firstMinutesPlaceholder: string;
  include: string;
  includeHint: string;
  exclude: string;
  excludeHint: string;

  layoutSection: string;
  layoutSubtitle: string;
  layouts: Record<"split" | "single" | "banner", LayoutText>;
  layoutAlt: (name: string) => string;
  facecamRect: string;
  facecamDetect: string;
  facecamDetectAuto: string;
  facecamDetectYuNet: string;
  facecamDetectSkin: string;
  facecamRatio: string;
  facecamFill: string;
  facecamFillHint: string;
  fillBlur: string;
  fillBlack: string;
  fillCover: string;
  fillMirror: string;
  gameRect: string;
  gameRectHint: string;
  gameFit: string;
  fitCover: string;
  fitContain: string;
  reframeSingle: string;
  reframeCenter: string;
  reframeFace: string;
  vertical: string;
  ignoreFacecamPreset: string;
  hookOverlay: string;
  hookDetails: string;
  hookDetailsHint: string;
  hookText: string;
  hookTextHint: string;
  hookTextPlaceholder: string;
  tag: string;
  hookDuration: string;
  bannerTitleDetails: string;
  titleLabel: string;
  titleHint: string;
  titlePlaceholder: string;

  captionSection: string;
  captionSubtitle: string;
  burnSubtitles: string;
  language: string;
  model: string;
  modelRecommended: string;
  style: string;
  animation: string;
  wordsPerLine: string;
  position: string;
  wordSource: string;
  wordSourceStreamer: string;
  wordSourceAll: string;
  nsp: string;
  nspHint: string;
  captionBox: string;
  uppercase: string;
  ocrGameSubtitles: string;
  snapSentences: string;
  promptDetails: string;
  captionPrompt: string;
  captionPromptPlaceholder: string;

  brandingSection: string;
  brandingSubtitle: string;
  watermarkImage: string;
  watermarkHint: string;
  addAsset: string;
  removeAssetAria: (name: string) => string;
  confirmHideAsset: (name: string) => string;
  restoreHidden: (count: number) => string;
  watermarkAlt: (name: string) => string;
  noImages: string;
  watermarkPosition: string;
  posTopRight: string;
  posTopLeft: string;
  posBottomRight: string;
  posBottomLeft: string;
  watermarkWidth: string;
  watermarkMargin: string;
  watermarkCover: string;
  outroVideo: string;
  outroHint: string;
  noVideos: string;
  postCaption: string;
  hashtag: string;
  poster: string;
  thumbnail: string;
  postCaptionFile: string;
  loudnorm: string;
  thumbnailAudioDetails: string;
  thumbnailStyle: string;
  thumbnailText: string;
  thumbnailTextPlaceholder: string;
  crf: string;
  downloadWorkers: string;

  filterSection: string;
  filterSubtitle: string;
  filterBlack: string;
  filterMotion: string;
  cutsceneRatio: string;
  filterCutscene: string;
  noFilter: string;
  noMotion: string;
  noCache: string;
  noSkipUsed: string;
  chatFetchDetails: string;
  chatCsv: string;
  fetchFormat: string;
  fetchFormatHint: string;

  sending: string;
  jobRunning: string;
  startJob: string;
  dryRun: string;
  resetForm: string;
  cancel: string;
  errorPresetName: string;
  errorSource: string;

  jobMonitor: string;
  jobIdle: string;
  jobEmptyBefore: string;
  jobEmptyAfter: string;
  waitingWorker: string;
  openFullSize: string;
  contactSheetAlt: string;
  secondsShort: string;
  scoreLabel: (score: string) => string;
  clipMeta: (start: string, end: string, score: string, lines: number) => string;
  openVideo: string;
  noClipsBefore: string;
  noClipsAfter: string;
  recentJobs: string;
  noHistory: string;
  clipCountShort: (count: number) => string;
};

const en: Dict = {
  brandTag: "local control room",
  apiOnline: "online",
  apiOffline: "offline",
  formModeAria: "Form mode",
  modeSimple: "Simple",
  modeAdvanced: "Advanced",
  modeHintAdvanced: "Every parameter, filter, and encoding option is shown.",
  modeHintSimple:
    "Core options only. Pick Advanced for layout, detailed captions, and filters.",

  sourceSection: "Source",
  sourceSubtitle: "YouTube URL or local file",
  sourceLabel: "Source",
  sourceHint: "Example: https://youtube.com/watch?v=... or samples/live/gta6-ep9.mp4",
  sourcePlaceholder: "Paste a URL or video path...",
  presetsLoading: "Loading presets...",
  customTitle: "Custom presets",
  customHint: "Save the current form; stored in this browser.",
  customNamePlaceholder: "Preset name, e.g. Late night GTA",
  customSave: "Save as preset",
  customEmpty: "No custom presets yet. Configure the form, name it, then save.",
  customMeta: (clips, min, max, layout) =>
    `${clips} clips · ${min}–${max} s · ${layout}`,
  customDeleteAria: (name) => `Delete preset ${name}`,
  delete: "Delete",
  dryRunNoEncode: "Dry run (no encode)",
  contactSheet: "Contact sheet",
  signalDebug: "Signal debug",

  clipsSection: "Clip selection",
  clipsSubtitle: "score, duration, and search limit",
  clipCount: "Number of clips",
  minSeconds: "Minimum (seconds)",
  maxSeconds: "Maximum (seconds)",
  manualRanges: "Manual ranges & limits",
  durationPlan: "Duration plan",
  durationPlanHint: "4x15-30,3x30-60,3x60-120 — overrides top/min/max",
  durationPlanPlaceholder: "empty = use min/max",
  firstMinutes: "First-minutes limit",
  firstMinutesHint: "empty = the whole video",
  firstMinutesPlaceholder: "e.g. 5",
  include: "Include",
  includeHint: "render only these ranges, scoring is skipped",
  exclude: "Exclude",
  excludeHint: "ranges that must not be picked",

  layoutSection: "Layout & facecam",
  layoutSubtitle: "facecam coordinates at 1920×1080 for URLs",
  layouts: {
    split: {
      name: "Split",
      hint: "Facecam on top, gameplay below (9:16).",
    },
    single: {
      name: "Single",
      hint: "Full frame without a facecam panel.",
    },
    banner: {
      name: "Banner 4:5",
      hint: "Title bar on top, facecam top-left.",
    },
  },
  layoutAlt: (name) => `Layout ${name}`,
  facecamRect: "Facecam x,y,w,h",
  facecamDetect: "Facecam detection",
  facecamDetectAuto: "Auto (YuNet + skin)",
  facecamDetectYuNet: "YuNet",
  facecamDetectSkin: "Skin heuristic",
  facecamRatio: "Facecam ratio",
  facecamFill: "Facecam fill",
  facecamFillHint:
    "blur = blurred background, black = black bars, cover = full zoom, mirror = shorter panel without zoom",
  fillBlur: "Blur",
  fillBlack: "Black",
  fillCover: "Cover (zoom)",
  fillMirror: "Zoom out (shorter panel)",
  gameRect: "Game rect x,y,w,h",
  gameRectHint: "empty = auto-detect",
  gameFit: "Game fit",
  fitCover: "Cover (full, cropped)",
  fitContain: "Contain (whole, bars)",
  reframeSingle: "Reframe single",
  reframeCenter: "Center crop",
  reframeFace: "Face tracking (YuNet)",
  vertical: "Vertical 9:16",
  ignoreFacecamPreset: "Ignore facecam preset",
  hookOverlay: "Hook overlay",
  hookDetails: "Hook overlay (optional)",
  hookDetailsHint:
    "A text box at the start of the clip, usable in Split or Single layout. Tick Hook overlay above to enable it.",
  hookText: "Hook text",
  hookTextHint: "**word** = accent, | = new line",
  hookTextPlaceholder: "Hook text...",
  tag: "Tag",
  hookDuration: "Hook duration (seconds)",
  bannerTitleDetails: "Banner title (Banner layout)",
  titleLabel: "Title",
  titleHint: "auto uppercase, emoji allowed",
  titlePlaceholder: "VIDEO TITLE",

  captionSection: "Caption",
  captionSubtitle: "Local Whisper + ASS burn-in",
  burnSubtitles: "Subtitles (burn into video)",
  language: "Language",
  model: "Model",
  modelRecommended: "small (recommended)",
  style: "Style",
  animation: "Animation",
  wordsPerLine: "Words per line",
  position: "Position",
  wordSource: "Word source",
  wordSourceStreamer: "streamer only",
  wordSourceAll: "all audio",
  nsp: "NSP",
  nspHint: "raise it when game audio is loud",
  captionBox: "Caption box",
  uppercase: "Uppercase",
  ocrGameSubtitles: "OCR game subtitles",
  snapSentences: "Snap sentences",
  promptDetails: "Prompt & advanced options",
  captionPrompt: "Caption prompt",
  captionPromptPlaceholder: "slang / game term context",

  brandingSection: "Branding & output",
  brandingSubtitle: "watermark, outro, post caption",
  watermarkImage: "Watermark (image)",
  watermarkHint: "click to select, + to add a file, × to remove; empty means none",
  addAsset: "Add",
  removeAssetAria: (name) => `Hide ${name}`,
  confirmHideAsset: (name) =>
    `Hide ${name} from the gallery? The file stays in assets/.`,
  restoreHidden: (count) => `Restore ${count} hidden`,
  watermarkAlt: (name) => `Watermark ${name}`,
  noImages: "No image files in assets/ yet.",
  watermarkPosition: "Watermark position",
  posTopRight: "top right",
  posTopLeft: "top left",
  posBottomRight: "bottom right",
  posBottomLeft: "bottom left",
  watermarkWidth: "Watermark width (%)",
  watermarkMargin: "Watermark margin (%)",
  watermarkCover: "Watermark cover",
  outroVideo: "Outro (video)",
  outroHint: "click to select, + to add a file, × to remove; empty means none",
  noVideos: "No video files in assets/ yet.",
  postCaption: "Post caption",
  hashtag: "Hashtag",
  poster: "Poster",
  thumbnail: "Thumbnail",
  postCaptionFile: "Post caption text (.txt)",
  loudnorm: "Loudnorm -14 LUFS",
  thumbnailAudioDetails: "Thumbnail & audio",
  thumbnailStyle: "Thumbnail style",
  thumbnailText: "Thumbnail text",
  thumbnailTextPlaceholder: "empty = auto",
  crf: "CRF",
  downloadWorkers: "Download workers",

  filterSection: "Filters & performance",
  filterSubtitle: "cutscene, dark frames, cache",
  filterBlack: "Black filter",
  filterMotion: "Motion filter",
  cutsceneRatio: "Cutscene ratio",
  filterCutscene: "Filter cutscene",
  noFilter: "No filter",
  noMotion: "No motion",
  noCache: "No cache",
  noSkipUsed: "No skip used",
  chatFetchDetails: "Chat & fetch",
  chatCsv: "Chat CSV",
  fetchFormat: "Fetch format",
  fetchFormatHint: "299 = 1080p, 298 = 720p",

  sending: "Sending...",
  jobRunning: "Job running...",
  startJob: "Start job",
  dryRun: "Dry run",
  resetForm: "Reset form",
  cancel: "Cancel",
  errorPresetName: "Name the preset first.",
  errorSource: "Enter a YouTube URL or a local video path first.",

  jobMonitor: "Job monitor",
  jobIdle: "idle",
  jobEmptyBefore: "No job yet. Fill in the source, pick a preset, then hit",
  jobEmptyAfter: ".",
  waitingWorker: "Waiting for worker...",
  openFullSize: "open full size",
  contactSheetAlt: "Clip candidate contact sheet",
  secondsShort: "s",
  scoreLabel: (score) => `score ${score}`,
  clipMeta: (start, end, score, lines) =>
    `${start}–${end} · score ${score} · ${lines} caption lines`,
  openVideo: "open video",
  noClipsBefore: "Job finished with no clips. Check the log or the",
  noClipsAfter: "folder.",
  recentJobs: "Recent jobs",
  noHistory: "No history yet.",
  clipCountShort: (count) => `${count} clips`,
};

const id: Dict = {
  brandTag: "ruang kendali lokal",
  apiOnline: "online",
  apiOffline: "offline",
  formModeAria: "Mode form",
  modeSimple: "Simpel",
  modeAdvanced: "Advanced",
  modeHintAdvanced: "Semua parameter, filter, dan opsi encoding tampil.",
  modeHintSimple:
    "Hanya opsi inti. Pilih Advanced untuk layout, caption detail, dan filter.",

  sourceSection: "Sumber",
  sourceSubtitle: "URL YouTube atau file lokal",
  sourceLabel: "Sumber",
  sourceHint: "Contoh: https://youtube.com/watch?v=... atau samples/live/gta6-ep9.mp4",
  sourcePlaceholder: "Tempel URL atau path video...",
  presetsLoading: "Memuat preset...",
  customTitle: "Preset sendiri",
  customHint: "Simpan isi form sekarang, tersimpan di browser ini.",
  customNamePlaceholder: "Nama preset, mis. GTA Malam",
  customSave: "Simpan sebagai preset",
  customEmpty: "Belum ada preset sendiri. Atur form, beri nama, lalu simpan.",
  customMeta: (clips, min, max, layout) =>
    `${clips} klip · ${min}–${max} dtk · ${layout}`,
  customDeleteAria: (name) => `Hapus preset ${name}`,
  delete: "Hapus",
  dryRunNoEncode: "Dry run (tanpa encode)",
  contactSheet: "Contact sheet",
  signalDebug: "Debug sinyal",

  clipsSection: "Pemilihan klip",
  clipsSubtitle: "skor, durasi, dan batas pencarian",
  clipCount: "Jumlah klip",
  minSeconds: "Minimal (detik)",
  maxSeconds: "Maksimal (detik)",
  manualRanges: "Rentang manual & batas",
  durationPlan: "Duration plan",
  durationPlanHint: "4x15-30,3x30-60,3x60-120 — menimpa top/min/max",
  durationPlanPlaceholder: "kosong = pakai min/max",
  firstMinutes: "Limit menit pertama",
  firstMinutesHint: "kosong = seluruh video",
  firstMinutesPlaceholder: "mis. 5",
  include: "Include",
  includeHint: "hanya render rentang ini, scoring dilewati",
  exclude: "Exclude",
  excludeHint: "rentang yang tidak boleh dipilih",

  layoutSection: "Layout & facecam",
  layoutSubtitle: "koordinat facecam 1920×1080 untuk URL",
  layouts: {
    split: {
      name: "Split",
      hint: "Facecam di atas, gameplay di bawah (9:16).",
    },
    single: {
      name: "Single",
      hint: "Frame penuh tanpa panel facecam.",
    },
    banner: {
      name: "Banner 4:5",
      hint: "Bar judul di atas, facecam kiri atas.",
    },
  },
  layoutAlt: (name) => `Layout ${name}`,
  facecamRect: "Facecam x,y,w,h",
  facecamDetect: "Deteksi facecam",
  facecamDetectAuto: "Auto (YuNet + kulit)",
  facecamDetectYuNet: "YuNet",
  facecamDetectSkin: "Heuristik warna kulit",
  facecamRatio: "Facecam ratio",
  facecamFill: "Pinggir facecam",
  facecamFillHint:
    "blur = latar kabur, black = bar hitam, cover = zoom penuh, mirror = panel dipendekkan tanpa zoom",
  fillBlur: "Blur",
  fillBlack: "Hitam",
  fillCover: "Cover (zoom)",
  fillMirror: "Zoom out (panel lebih pendek)",
  gameRect: "Game rect x,y,w,h",
  gameRectHint: "kosong = deteksi otomatis",
  gameFit: "Game fit",
  fitCover: "Cover (penuh, crop)",
  fitContain: "Contain (utuh, bar)",
  reframeSingle: "Reframe single",
  reframeCenter: "Center crop",
  reframeFace: "Face tracking (YuNet)",
  vertical: "Vertikal 9:16",
  ignoreFacecamPreset: "Abaikan preset facecam",
  hookOverlay: "Hook overlay",
  hookDetails: "Hook overlay (opsional)",
  hookDetailsHint:
    "Kotak teks di awal klip, bisa dipakai di layout Split atau Single. Aktifkan centang Hook overlay di atas.",
  hookText: "Teks hook",
  hookTextHint: "**kata** = aksen, | = baris baru",
  hookTextPlaceholder: "Teks hook...",
  tag: "Tag",
  hookDuration: "Durasi hook (detik)",
  bannerTitleDetails: "Judul banner (layout Banner)",
  titleLabel: "Title",
  titleHint: "otomatis kapital, emoji boleh",
  titlePlaceholder: "JUDUL VIDEO",

  captionSection: "Caption",
  captionSubtitle: "Whisper lokal + burn-in ASS",
  burnSubtitles: "Subtitle (bakar ke video)",
  language: "Bahasa",
  model: "Model",
  modelRecommended: "small (disarankan)",
  style: "Style",
  animation: "Animasi",
  wordsPerLine: "Kata per baris",
  position: "Posisi",
  wordSource: "Sumber kata",
  wordSourceStreamer: "streamer saja",
  wordSourceAll: "semua suara",
  nsp: "NSP",
  nspHint: "naikkan kalau audio game ramai",
  captionBox: "Kotak caption",
  uppercase: "Uppercase",
  ocrGameSubtitles: "OCR subtitle game",
  snapSentences: "Snap kalimat",
  promptDetails: "Prompt & opsi lanjutan",
  captionPrompt: "Caption prompt",
  captionPromptPlaceholder: "konteks slang / istilah game",

  brandingSection: "Branding & output",
  brandingSubtitle: "watermark, outro, caption posting",
  watermarkImage: "Watermark (gambar)",
  watermarkHint: "klik untuk memilih, + untuk menambah file, × untuk menghapus",
  addAsset: "Tambah",
  removeAssetAria: (name) => `Sembunyikan ${name}`,
  confirmHideAsset: (name) =>
    `Sembunyikan ${name} dari galeri? File tetap ada di assets/.`,
  restoreHidden: (count) => `Kembalikan ${count} aset`,
  watermarkAlt: (name) => `Watermark ${name}`,
  noImages: "Belum ada berkas gambar di assets/.",
  watermarkPosition: "Posisi watermark",
  posTopRight: "kanan atas",
  posTopLeft: "kiri atas",
  posBottomRight: "kanan bawah",
  posBottomLeft: "kiri bawah",
  watermarkWidth: "Lebar watermark (%)",
  watermarkMargin: "Margin watermark (%)",
  watermarkCover: "Cover watermark",
  outroVideo: "Outro (video)",
  outroHint: "klik untuk memilih, + untuk menambah file, × untuk menghapus",
  noVideos: "Belum ada berkas video di assets/.",
  postCaption: "Post caption",
  hashtag: "Hashtag",
  poster: "Poster",
  thumbnail: "Thumbnail",
  postCaptionFile: "Teks caption posting (.txt)",
  loudnorm: "Loudnorm -14 LUFS",
  thumbnailAudioDetails: "Thumbnail & audio",
  thumbnailStyle: "Thumbnail style",
  thumbnailText: "Thumbnail text",
  thumbnailTextPlaceholder: "kosong = otomatis",
  crf: "CRF",
  downloadWorkers: "Workers download",

  filterSection: "Filter & performa",
  filterSubtitle: "cutscene, frame gelap, cache",
  filterBlack: "Filter black",
  filterMotion: "Filter motion",
  cutsceneRatio: "Cutscene ratio",
  filterCutscene: "Filter cutscene",
  noFilter: "No filter",
  noMotion: "No motion",
  noCache: "No cache",
  noSkipUsed: "No skip used",
  chatFetchDetails: "Chat & fetch",
  chatCsv: "Chat CSV",
  fetchFormat: "Fetch format",
  fetchFormatHint: "299 = 1080p, 298 = 720p",

  sending: "Mengirim...",
  jobRunning: "Job berjalan...",
  startJob: "Mulai job",
  dryRun: "Dry run",
  resetForm: "Reset form",
  cancel: "Batalkan",
  errorPresetName: "Beri nama preset dulu.",
  errorSource: "Isi URL YouTube atau path video lokal dulu.",

  jobMonitor: "Job monitor",
  jobIdle: "idle",
  jobEmptyBefore: "Belum ada job. Isi sumber, pilih preset, lalu klik",
  jobEmptyAfter: ".",
  waitingWorker: "Menunggu worker...",
  openFullSize: "buka ukuran penuh",
  contactSheetAlt: "Contact sheet kandidat klip",
  secondsShort: "dtk",
  scoreLabel: (score) => `skor ${score}`,
  clipMeta: (start, end, score, lines) =>
    `${start}–${end} · skor ${score} · ${lines} baris caption`,
  openVideo: "buka video",
  noClipsBefore: "Job selesai tanpa clip. Cek log atau folder",
  noClipsAfter: ".",
  recentJobs: "Recent jobs",
  noHistory: "Belum ada riwayat.",
  clipCountShort: (count) => `${count} klip`,
};

export const DICTS: Record<Lang, Dict> = { en, id };

export function readStoredLang(): Lang {
  try {
    const raw = window.localStorage.getItem(LANG_KEY);
    if (raw === "en" || raw === "id") return raw;
  } catch {
    // localStorage bisa diblokir; jatuh ke default
  }
  return DEFAULT_LANG;
}

export function writeStoredLang(lang: Lang) {
  try {
    window.localStorage.setItem(LANG_KEY, lang);
  } catch {
    // abaikan; pilihan tetap berlaku selama sesi
  }
}
