"use client";

import Image from "next/image";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";

import {
  api,
  hideAsset as hideAssetRequest,
  restoreAssets,
  uploadAsset,
  type AssetKind,
} from "@/lib/api";
import {
  DEFAULT_LANG,
  DICTS,
  LANGS,
  readStoredLang,
  writeStoredLang,
  type Lang,
} from "@/lib/i18n";
import {
  DEFAULT_FORM,
  type AssetList,
  type AssetOption,
  type Clip,
  type Job,
  type JobForm,
  type Preset,
} from "@/lib/types";

const EMPTY_ASSETS: AssetList = { watermark: [], outro: [], hidden_count: 0 };

function assetUrl(value: string) {
  return `/api/assets/file?path=${encodeURIComponent(value)}`;
}

function Field({
  label,
  hint,
  hidden,
  children,
}: {
  label: string;
  hint?: string;
  hidden?: boolean;
  children: ReactNode;
}) {
  return (
    // div, bukan label: isi Field bisa berupa grid tombol (mis. galeri
    // watermark), dan tombol di dalam <label> membingungkan pembaca layar.
    <div className="field" hidden={hidden}>
      <span>{label}</span>
      {children}
      {hint ? <small>{hint}</small> : null}
    </div>
  );
}

function Check({
  label,
  checked,
  onChange,
  hidden,
}: {
  label: string;
  checked: boolean;
  onChange: (value: boolean) => void;
  hidden?: boolean;
}) {
  return (
    <label className="check" hidden={hidden}>
      <input
        type="checkbox"
        checked={checked}
        onChange={(event) => onChange(event.target.checked)}
      />
      {label}
    </label>
  );
}

function fmtTime(seconds: number | undefined): string {
  if (seconds === undefined || Number.isNaN(seconds)) return "—";
  const total = Math.max(0, Math.round(seconds));
  const minutes = Math.floor(total / 60);
  const rest = total % 60;
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

function fmtDate(epoch: number, lang: Lang): string {
  return new Date(epoch * 1000).toLocaleString(
    lang === "id" ? "id-ID" : "en-US",
    {
      dateStyle: "short",
      timeStyle: "short",
    },
  );
}

function sourceName(source: string): string {
  const clean = source.split("?")[0].replace(/\/+$/, "");
  return clean.split("/").pop() || source;
}

function triValue(value: string): boolean | null {
  if (value === "auto") return null;
  return value === "on";
}

function triText(value: boolean | null): string {
  if (value === null) return "auto";
  return value ? "on" : "off";
}

const NULLABLE_TEXT = [
  "duration_plan",
  "exclude",
  "include",
  "game_rect",
  "template",
  "title",
  "hook",
  "tag",
  "caption_prompt",
  "watermark",
  "outro",
  "thumbnail_text",
  "post_caption",
  "hashtags",
  "chat",
  "fetch_format",
] as const;

function payloadFrom(form: JobForm): Record<string, unknown> {
  const payload: Record<string, unknown> = { ...form };
  for (const key of NULLABLE_TEXT) {
    const value = payload[key];
    if (typeof value === "string" && !value.trim()) payload[key] = null;
  }
  if (form.limit === null || form.limit === 0) payload.limit = null;
  return payload;
}

type Mode = "simple" | "advanced";

type LayoutKey = "split" | "single" | "banner";

const LAYOUTS: {
  key: LayoutKey;
  layout: JobForm["layout"];
  template: JobForm["template"];
}[] = [
  { key: "split", layout: "split", template: "" },
  { key: "single", layout: "single", template: "" },
  { key: "banner", layout: "single", template: "banner" },
];

function layoutKeyOf(form: JobForm): LayoutKey {
  if (form.template === "banner") return "banner";
  return form.layout === "split" ? "split" : "single";
}

const MODE_KEY = "clip-studio-mode";
const CUSTOM_KEY = "clip-studio-custom-presets";

type CustomPreset = {
  id: string;
  name: string;
  values: JobForm;
};

function readCustomPresets(): CustomPreset[] {
  try {
    const raw = window.localStorage.getItem(CUSTOM_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (item): item is CustomPreset =>
        typeof item?.id === "string" &&
        typeof item?.name === "string" &&
        typeof item?.values === "object",
    );
  } catch {
    return [];
  }
}

function writeCustomPresets(items: CustomPreset[]) {
  window.localStorage.setItem(CUSTOM_KEY, JSON.stringify(items));
}

export default function Home() {
  const [form, setForm] = useState<JobForm>(DEFAULT_FORM);
  const [mode, setMode] = useState<Mode>("simple");
  const [lang, setLang] = useState<Lang>(DEFAULT_LANG);
  const t = DICTS[lang];
  const [presets, setPresets] = useState<Preset[]>([]);
  const [job, setJob] = useState<Job | null>(null);
  const [recent, setRecent] = useState<Job[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [online, setOnline] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [custom, setCustom] = useState<CustomPreset[]>([]);
  const [presetName, setPresetName] = useState("");
  const [activeCustomId, setActiveCustomId] = useState<string | null>(null);
  const [assets, setAssets] = useState<AssetList>(EMPTY_ASSETS);
  const [assetBusy, setAssetBusy] = useState(false);
  const watermarkFileRef = useRef<HTMLInputElement>(null);
  const outroFileRef = useRef<HTMLInputElement>(null);
  const logRef = useRef<HTMLPreElement>(null);

  useEffect(() => {
    const saved = window.localStorage.getItem(MODE_KEY);
    if (saved === "simple" || saved === "advanced") setMode(saved);
    setLang(readStoredLang());
    setCustom(readCustomPresets());
  }, []);

  const switchMode = (next: Mode) => {
    setMode(next);
    window.localStorage.setItem(MODE_KEY, next);
  };

  const switchLang = (next: Lang) => {
    setLang(next);
    writeStoredLang(next);
  };

  const update = <K extends keyof JobForm>(key: K, value: JobForm[K]) => {
    setForm((current) => ({ ...current, [key]: value }));
  };

  const applyLayout = (choice: (typeof LAYOUTS)[number]) => {
    setForm((current) => ({
      ...current,
      layout: choice.layout,
      template: choice.template,
    }));
  };

  const refreshRecent = useCallback(async () => {
    try {
      const data = await api<{ jobs: Job[] }>("/api/jobs");
      setRecent(data.jobs);
    } catch {
      // daftar recent bukan hal kritis
    }
  }, []);

  const refreshAssets = useCallback(async () => {
    try {
      const data = await api<AssetList>("/api/assets");
      setAssets(data);
    } catch {
      // galeri aset bukan hal kritis
    }
  }, []);

  const uploadAssetFile = async (kind: AssetKind, file: File | undefined) => {
    if (!file) return;
    setAssetBusy(true);
    setError(null);
    try {
      const saved = await uploadAsset(kind, file);
      await refreshAssets();
      update(kind, saved.value);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setAssetBusy(false);
    }
  };

  const hideAsset = async (kind: AssetKind, value: string) => {
    if (!window.confirm(t.confirmHideAsset(value))) return;
    setAssetBusy(true);
    setError(null);
    try {
      await hideAssetRequest(value);
      await refreshAssets();
      if (form[kind] === value) update(kind, "");
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setAssetBusy(false);
    }
  };

  const restoreHiddenAssets = async () => {
    setAssetBusy(true);
    setError(null);
    try {
      await restoreAssets();
      await refreshAssets();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setAssetBusy(false);
    }
  };

  useEffect(() => {
    let alive = true;
    api<{ presets: Preset[] }>("/api/presets")
      .then((data) => {
        if (alive) setPresets(data.presets);
      })
      .catch(() => undefined);
    void refreshAssets();
    api<{ ok: boolean }>("/api/health")
      .then(() => {
        if (alive) setOnline(true);
      })
      .catch(() => {
        if (alive) setOnline(false);
      });
    void refreshRecent();
    return () => {
      alive = false;
    };
  }, [refreshRecent, refreshAssets]);

  useEffect(() => {
    if (!activeId) return;
    let cancelled = false;
    let misses = 0;
    let timer: ReturnType<typeof setTimeout> | null = null;

    const tick = async () => {
      try {
        const next = await api<Job>(`/api/jobs/${activeId}`);
        if (cancelled) return;
        misses = 0;
        setJob(next);
        if (["done", "failed", "cancelled"].includes(next.status)) {
          setActiveId(null);
          void refreshRecent();
          return;
        }
      } catch (exc) {
        if (!cancelled) {
          misses += 1;
          setError(exc instanceof Error ? exc.message : String(exc));
          if (misses >= 3) {
            setActiveId(null);
            return;
          }
        }
      }
      if (!cancelled) timer = setTimeout(tick, 1200);
    };

    void tick();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [activeId, refreshRecent]);

  useEffect(() => {
    const node = logRef.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [job?.logs?.length]);

  const applyPreset = (preset: Preset) => {
    setActiveCustomId(null);
    setForm((current) => ({
      ...DEFAULT_FORM,
      ...preset.defaults,
      source: current.source,
      preset: preset.key,
    }));
  };

  const saveCustomPreset = () => {
    const name = presetName.trim();
    if (!name) {
      setError(t.errorPresetName);
      return;
    }
    const values: JobForm = { ...form, preset: "custom" };
    const next: CustomPreset[] = [
      ...custom.filter((item) => item.name !== name),
      { id: `custom-${Date.now()}`, name, values },
    ];
    setCustom(next);
    writeCustomPresets(next);
    setPresetName("");
    setActiveCustomId(next[next.length - 1].id);
    setError(null);
  };

  const applyCustomPreset = (item: CustomPreset) => {
    setActiveCustomId(item.id);
    setForm((current) => ({
      ...DEFAULT_FORM,
      ...item.values,
      source: current.source,
      preset: "custom",
    }));
  };

  const deleteCustomPreset = (id: string) => {
    const next = custom.filter((item) => item.id !== id);
    setCustom(next);
    writeCustomPresets(next);
    setActiveCustomId((current) => (current === id ? null : current));
  };

  const startJob = async (dryRun?: boolean) => {
    if (!form.source.trim()) {
      setError(t.errorSource);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const payload = payloadFrom({
        ...form,
        dry_run: dryRun ?? form.dry_run,
      });
      const created = await api<Job>("/api/jobs", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      setJob(created);
      setActiveId(created.id);
      void refreshRecent();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  };

  const cancelJob = async () => {
    if (!job) return;
    try {
      const next = await api<Job>(`/api/jobs/${job.id}/cancel`, {
        method: "POST",
      });
      setJob(next);
      setActiveId(null);
      void refreshRecent();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    }
  };

  const openJob = async (id: string) => {
    setError(null);
    try {
      const next = await api<Job>(`/api/jobs/${id}`);
      setJob(next);
      setActiveId(
        ["queued", "running"].includes(next.status) ? next.id : null,
      );
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    }
  };

  const running = Boolean(activeId);
  const advanced = mode === "advanced";
  const step = advanced
    ? { source: 1, clips: 2, layout: 3, caption: 4, output: 5, filter: 6 }
    : { source: 1, clips: 2, layout: 0, caption: 3, output: 4, filter: 0 };
  const logs = useMemo(() => (job?.logs ?? []).join("\n"), [job?.logs]);
  const elapsed =
    job?.started_at != null
      ? Math.max(
          0,
          (job.finished_at ?? Date.now() / 1000) - job.started_at,
        )
      : 0;

  return (
    <>
      <header className="topbar">
        <div className="brand">
          <strong>clip-studio</strong>
          <span>{t.brandTag}</span>
        </div>
        <div className="status">
          <div className="lang-switch" role="group" aria-label="Language">
            {LANGS.map((code) => (
              <button
                key={code}
                type="button"
                className={lang === code ? "active" : ""}
                onClick={() => switchLang(code)}
              >
                {code.toUpperCase()}
              </button>
            ))}
          </div>
          <span className={online ? "dot on" : "dot"} />
          API {online ? t.apiOnline : t.apiOffline}
          <span className="chip">127.0.0.1</span>
        </div>
      </header>

      <main className="shell">
        <div className="layout">
          <section className="panel form-panel">
            <div className="mode-bar">
              <div className="mode-switch" role="group" aria-label={t.formModeAria}>
                <button
                  type="button"
                  className={mode === "simple" ? "active" : ""}
                  onClick={() => switchMode("simple")}
                >
                  {t.modeSimple}
                </button>
                <button
                  type="button"
                  className={advanced ? "active" : ""}
                  onClick={() => switchMode("advanced")}
                >
                  {t.modeAdvanced}
                </button>
              </div>
              <p className="hint">
                {advanced ? t.modeHintAdvanced : t.modeHintSimple}
              </p>
            </div>

            <div className="section">
              <div className="section-head">
                <h2>{step.source} · {t.sourceSection}</h2>
                <small>{t.sourceSubtitle}</small>
              </div>
              <Field
                label={t.sourceLabel}
                hint={t.sourceHint}
              >
                <input
                  className="source-input"
                  value={form.source}
                  onChange={(event) => update("source", event.target.value)}
                  placeholder={t.sourcePlaceholder}
                />
              </Field>
              <div className="preset-grid">
                {presets.length === 0 ? (
                  <p className="hint">{t.presetsLoading}</p>
                ) : (
                  presets.map((preset) => (
                    <button
                      key={preset.key}
                      type="button"
                      className={`preset-btn ${
                        form.preset === preset.key ? "active" : ""
                      }`}
                      onClick={() => applyPreset(preset)}
                    >
                      <strong>{preset.name}</strong>
                      <span>{preset.description}</span>
                    </button>
                  ))
                )}
              </div>
              <div className="custom-preset" hidden={!advanced}>
                <div className="custom-head">
                  <strong>{t.customTitle}</strong>
                  <span className="hint">{t.customHint}</span>
                </div>
                <div className="custom-save">
                  <input
                    value={presetName}
                    onChange={(event) => setPresetName(event.target.value)}
                    placeholder={t.customNamePlaceholder}
                  />
                  <button
                    type="button"
                    className="ghost-btn"
                    onClick={saveCustomPreset}
                  >
                    {t.customSave}
                  </button>
                </div>
                {custom.length > 0 ? (
                  <ul className="custom-list">
                    {custom.map((item) => (
                      <li key={item.id}>
                        <button
                          type="button"
                          className={`preset-btn ${
                            activeCustomId === item.id ? "active" : ""
                          }`}
                          onClick={() => applyCustomPreset(item)}
                        >
                          <strong>{item.name}</strong>
                          <span>
                            {t.customMeta(
                              item.values.top,
                              item.values.min_len,
                              item.values.max_len,
                              item.values.layout,
                            )}
                          </span>
                        </button>
                        <button
                          type="button"
                          className="ghost-btn danger"
                          onClick={() => deleteCustomPreset(item.id)}
                          aria-label={t.customDeleteAria(item.name)}
                        >
                          {t.delete}
                        </button>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="hint">{t.customEmpty}</p>
                )}
              </div>
              <div className="checks">
                <Check
                  label={t.dryRunNoEncode}
                  checked={form.dry_run}
                  onChange={(value) => update("dry_run", value)}
                  hidden={!advanced}
                />
                <Check
                  label={t.contactSheet}
                  checked={form.contact_sheet}
                  onChange={(value) => update("contact_sheet", value)}
                />
                {advanced ? (
                  <Check
                    label={t.signalDebug}
                    checked={form.debug}
                    onChange={(value) => update("debug", value)}
                  />
                ) : null}
              </div>
            </div>

            <div className="section">
              <div className="section-head">
                <h2>{step.clips} · {t.clipsSection}</h2>
                <small>{t.clipsSubtitle}</small>
              </div>
              <div className="grid-3">
                <Field label={t.clipCount}>
                  <input
                    type="number"
                    min={1}
                    max={50}
                    value={form.top}
                    onChange={(event) =>
                      update("top", Number(event.target.value))
                    }
                  />
                </Field>
                <Field label={t.minSeconds}>
                  <input
                    type="number"
                    min={5}
                    value={form.min_len}
                    onChange={(event) =>
                      update("min_len", Number(event.target.value))
                    }
                  />
                </Field>
                <Field label={t.maxSeconds}>
                  <input
                    type="number"
                    min={5}
                    value={form.max_len}
                    onChange={(event) =>
                      update("max_len", Number(event.target.value))
                    }
                  />
                </Field>
              </div>
              <details className="group" hidden={!advanced}>
                <summary>{t.manualRanges}</summary>
                <div className="grid">
                  <Field
                    label={t.durationPlan}
                    hint={t.durationPlanHint}
                  >
                    <input
                      value={form.duration_plan}
                      onChange={(event) =>
                        update("duration_plan", event.target.value)
                      }
                      placeholder={t.durationPlanPlaceholder}
                    />
                  </Field>
                  <Field
                    label={t.firstMinutes}
                    hint={t.firstMinutesHint}
                  >
                    <input
                      type="number"
                      min={1}
                      value={form.limit ?? ""}
                      onChange={(event) =>
                        update(
                          "limit",
                          event.target.value === ""
                            ? null
                            : Number(event.target.value),
                        )
                      }
                      placeholder={t.firstMinutesPlaceholder}
                    />
                  </Field>
                  <Field
                    label={t.include}
                    hint={t.includeHint}
                  >
                    <input
                      value={form.include}
                      onChange={(event) =>
                        update("include", event.target.value)
                      }
                      placeholder="12038-12068,2653-2683"
                    />
                  </Field>
                  <Field label={t.exclude} hint={t.excludeHint}>
                    <input
                      value={form.exclude}
                      onChange={(event) =>
                        update("exclude", event.target.value)
                      }
                      placeholder="4441-4501,1200-1300"
                    />
                  </Field>
                </div>
              </details>
            </div>

            <div className="section" hidden={!advanced}>
              <div className="section-head">
                <h2>{step.layout} · {t.layoutSection}</h2>
                <small>{t.layoutSubtitle}</small>
              </div>
              <div className="layout-grid">
                {LAYOUTS.map((choice) => (
                  <button
                    key={choice.key}
                    type="button"
                    className={`layout-btn ${
                      layoutKeyOf(form) === choice.key ? "active" : ""
                    }`}
                    onClick={() => applyLayout(choice)}
                  >
                    <Image
                      className="layout-preview"
                      src={`/layouts/${choice.key}.jpg`}
                      alt={t.layoutAlt(t.layouts[choice.key].name)}
                      width={270}
                      height={480}
                      unoptimized
                    />
                    <strong>{t.layouts[choice.key].name}</strong>
                    <span>{t.layouts[choice.key].hint}</span>
                  </button>
                ))}
              </div>
              <div className="grid">
                <Field label={t.facecamRect}>
                  <input
                    value={form.facecam}
                    onChange={(event) =>
                      update("facecam", event.target.value)
                    }
                    placeholder="1637,535,283,315"
                  />
                </Field>
                <Field label={t.facecamDetect}>
                  <select
                    value={form.facecam_detect}
                    onChange={(event) =>
                      update(
                        "facecam_detect",
                        event.target.value as JobForm["facecam_detect"],
                      )
                    }
                  >
                    <option value="auto">{t.facecamDetectAuto}</option>
                    <option value="yunet">YuNet</option>
                    <option value="skin">{t.facecamDetectSkin}</option>
                  </select>
                </Field>
                <Field label={t.facecamRatio}>
                  <input
                    type="number"
                    step="0.05"
                    min="0.25"
                    max="0.6"
                    value={form.facecam_ratio}
                    onChange={(event) =>
                      update("facecam_ratio", Number(event.target.value))
                    }
                  />
                </Field>
                <Field
                  label={t.facecamFill}
                  hint={t.facecamFillHint}
                >
                  <select
                    value={form.facecam_fill}
                    onChange={(event) =>
                      update(
                        "facecam_fill",
                        event.target.value as JobForm["facecam_fill"],
                      )
                    }
                  >
                    <option value="blur">Blur</option>
                    <option value="black">{t.fillBlack}</option>
                    <option value="cover">{t.fillCover}</option>
                    <option value="mirror">{t.fillMirror}</option>
                  </select>
                </Field>
                <Field label={t.gameRect} hint={t.gameRectHint}>
                  <input
                    value={form.game_rect}
                    onChange={(event) =>
                      update("game_rect", event.target.value)
                    }
                    placeholder="0,0,1920,1020"
                  />
                </Field>
                <Field label={t.gameFit}>
                  <select
                    value={form.game_fit}
                    onChange={(event) =>
                      update(
                        "game_fit",
                        event.target.value as JobForm["game_fit"],
                      )
                    }
                  >
                    <option value="cover">{t.fitCover}</option>
                    <option value="contain">{t.fitContain}</option>
                  </select>
                </Field>
                <Field label={t.reframeSingle}>
                  <select
                    value={form.reframe}
                    onChange={(event) =>
                      update(
                        "reframe",
                        event.target.value as JobForm["reframe"],
                      )
                    }
                  >
                    <option value="center">Center crop</option>
                    <option value="face">Face tracking (YuNet)</option>
                  </select>
                </Field>
              </div>
              <div className="checks">
                <Check
                  label={t.vertical}
                  checked={form.vertical}
                  onChange={(value) => update("vertical", value)}
                />
                <Check
                  label={t.ignoreFacecamPreset}
                  checked={form.no_facecam_preset}
                  onChange={(value) => update("no_facecam_preset", value)}
                />
                <Check
                  label={t.hookOverlay}
                  checked={form.hook_overlay}
                  onChange={(value) => update("hook_overlay", value)}
                  hidden={!advanced}
                />
              </div>
              <details className="group" open={form.hook_overlay}>
                <summary>{t.hookDetails}</summary>
                <p className="hint">{t.hookDetailsHint}</p>
                <div className="grid">
                  <Field label={t.hookText} hint={t.hookTextHint}>
                    <input
                      value={form.hook}
                      onChange={(event) => update("hook", event.target.value)}
                      placeholder={t.hookTextPlaceholder}
                    />
                  </Field>
                  <Field label={t.tag}>
                    <input
                      value={form.tag}
                      onChange={(event) => update("tag", event.target.value)}
                    />
                  </Field>
                  <Field label={t.hookDuration}>
                    <input
                      type="number"
                      step="0.5"
                      min="0.5"
                      value={form.hook_duration}
                      onChange={(event) =>
                        update("hook_duration", Number(event.target.value))
                      }
                    />
                  </Field>
                </div>
              </details>
              <details className="group" open={form.template === "banner"}>
                <summary>{t.bannerTitleDetails}</summary>
                <div className="grid">
                  <Field
                    label={t.titleLabel}
                    hint={t.titleHint}
                  >
                    <input
                      value={form.title}
                      onChange={(event) => update("title", event.target.value)}
                      placeholder={t.titlePlaceholder}
                    />
                  </Field>
                </div>
              </details>
            </div>

            <div className="section">
              <div className="section-head">
                <h2>{step.caption} · {t.captionSection}</h2>
                <small>{t.captionSubtitle}</small>
              </div>
              <div className="toggle-row">
                <input
                  type="checkbox"
                  checked={form.captions}
                  onChange={(event) =>
                    update("captions", event.target.checked)
                  }
                />
                {t.burnSubtitles}
              </div>
              <div className="grid-3">
                <Field label={t.language}>
                  <input
                    value={form.caption_lang}
                    onChange={(event) =>
                      update("caption_lang", event.target.value)
                    }
                    placeholder="id"
                  />
                </Field>
                <Field label={t.model}>
                  <select
                    value={form.caption_model}
                    onChange={(event) =>
                      update(
                        "caption_model",
                        event.target.value as JobForm["caption_model"],
                      )
                    }
                  >
                    <option value="tiny">tiny</option>
                    <option value="base">base</option>
                    <option value="small">{t.modelRecommended}</option>
                    <option value="medium">medium</option>
                  </select>
                </Field>
                <Field label={t.style}>
                  <select
                    value={form.caption_style}
                    onChange={(event) =>
                      update("caption_style", event.target.value)
                    }
                  >
                    {["default", "bold", "boxed", "clean", "neon", "retro"].map(
                      (style) => (
                        <option key={style} value={style}>
                          {style}
                        </option>
                      ),
                    )}
                  </select>
                </Field>
              </div>
              <div className="grid-3" hidden={!advanced}>
                <Field label={t.animation}>
                  <select
                    value={form.caption_animation}
                    onChange={(event) =>
                      update(
                        "caption_animation",
                        event.target.value as JobForm["caption_animation"],
                      )
                    }
                  >
                    <option value="fade">fade</option>
                    <option value="pop">pop</option>
                    <option value="none">none</option>
                  </select>
                </Field>
                <Field label={t.wordsPerLine}>
                  <input
                    type="number"
                    min={1}
                    max={6}
                    value={form.caption_words}
                    onChange={(event) =>
                      update("caption_words", Number(event.target.value))
                    }
                  />
                </Field>
                <Field label={t.position}>
                  <select
                    value={form.caption_pos}
                    onChange={(event) =>
                      update(
                        "caption_pos",
                        event.target.value as JobForm["caption_pos"],
                      )
                    }
                  >
                    <option value="auto">auto</option>
                    <option value="seam">seam</option>
                    <option value="top">top</option>
                    <option value="bottom">bottom</option>
                  </select>
                </Field>
                <Field label={t.wordSource}>
                  <select
                    value={form.caption_source}
                    onChange={(event) =>
                      update(
                        "caption_source",
                        event.target.value as JobForm["caption_source"],
                      )
                    }
                  >
                    <option value="streamer">{t.wordSourceStreamer}</option>
                    <option value="all">{t.wordSourceAll}</option>
                  </select>
                </Field>
                <Field label={t.nsp} hint={t.nspHint}>
                  <input
                    type="number"
                    step="0.05"
                    min="0"
                    max="1"
                    value={form.caption_nsp}
                    onChange={(event) =>
                      update("caption_nsp", Number(event.target.value))
                    }
                  />
                </Field>
                <Field label={t.captionBox}>
                  <select
                    value={triText(form.caption_box)}
                    onChange={(event) =>
                      update("caption_box", triValue(event.target.value))
                    }
                  >
                    <option value="auto">auto</option>
                    <option value="on">on</option>
                    <option value="off">off</option>
                  </select>
                </Field>
                <Field label={t.uppercase}>
                  <select
                    value={triText(form.caption_uppercase)}
                    onChange={(event) =>
                      update(
                        "caption_uppercase",
                        triValue(event.target.value),
                      )
                    }
                  >
                    <option value="auto">auto</option>
                    <option value="on">on</option>
                    <option value="off">off</option>
                  </select>
                </Field>
              </div>
              <div className="checks" hidden={!advanced}>
                <Check
                  label={t.ocrGameSubtitles}
                  checked={form.caption_ocr}
                  onChange={(value) => update("caption_ocr", value)}
                />
                <Check
                  label={t.snapSentences}
                  checked={form.snap_sentences}
                  onChange={(value) => update("snap_sentences", value)}
                />
              </div>
              <details className="group" hidden={!advanced}>
                <summary>{t.promptDetails}</summary>
                <Field label={t.captionPrompt}>
                  <input
                    value={form.caption_prompt}
                    onChange={(event) =>
                      update("caption_prompt", event.target.value)
                    }
                    placeholder={t.captionPromptPlaceholder}
                  />
                </Field>
              </details>
            </div>

            <div className="section">
              <div className="section-head">
                <h2>{step.output} · {t.brandingSection}</h2>
                <small>{t.brandingSubtitle}</small>
              </div>
              <div className="grid">
                <Field label={t.watermarkImage} hint={t.watermarkHint}>
                  <div className="asset-grid">
                    {assets.watermark.map((asset) => (
                      <div
                        key={asset.value}
                        className={`asset-card ${
                          form.watermark === asset.value ? "active" : ""
                        }`}
                      >
                        <button
                          type="button"
                          className="asset-pick"
                          onClick={() =>
                            update(
                              "watermark",
                              form.watermark === asset.value ? "" : asset.value,
                            )
                          }
                          title={asset.value}
                        >
                          <Image
                            className="asset-thumb"
                            src={assetUrl(asset.value)}
                            alt={t.watermarkAlt(asset.name)}
                            width={160}
                            height={160}
                            unoptimized
                          />
                          <span>{asset.name.replace(/\.[^.]+$/, "")}</span>
                        </button>
                        <button
                          type="button"
                          className="asset-remove"
                          aria-label={t.removeAssetAria(asset.name)}
                          onClick={() =>
                            void hideAsset("watermark", asset.value)
                          }
                        >
                          ×
                        </button>
                      </div>
                    ))}
                    <button
                      type="button"
                      className="asset-card asset-add"
                      onClick={() => watermarkFileRef.current?.click()}
                      disabled={assetBusy}
                      title={t.addAsset}
                    >
                      <span className="asset-plus">+</span>
                      <span>{t.addAsset}</span>
                    </button>
                    <input
                      ref={watermarkFileRef}
                      className="visually-hidden"
                      type="file"
                      accept=".png,.webp,.jpg,.jpeg"
                      onChange={(event) => {
                        void uploadAssetFile(
                          "watermark",
                          event.target.files?.[0],
                        );
                        event.target.value = "";
                      }}
                    />
                  </div>
                </Field>
                <Field label={t.watermarkPosition} hidden={!advanced}>
                  <select
                    value={form.watermark_pos}
                    onChange={(event) =>
                      update(
                        "watermark_pos",
                        event.target.value as JobForm["watermark_pos"],
                      )
                    }
                  >
                    <option value="tr">{t.posTopRight}</option>
                    <option value="tl">{t.posTopLeft}</option>
                    <option value="br">{t.posBottomRight}</option>
                    <option value="bl">{t.posBottomLeft}</option>
                  </select>
                </Field>
                <Field label={t.watermarkWidth} hidden={!advanced}>
                  <input
                    type="number"
                    min={1}
                    max={100}
                    value={form.watermark_width}
                    onChange={(event) =>
                      update("watermark_width", Number(event.target.value))
                    }
                  />
                </Field>
                <Field label={t.watermarkMargin} hidden={!advanced}>
                  <input
                    type="number"
                    min={0}
                    max={50}
                    value={form.watermark_margin}
                    onChange={(event) =>
                      update("watermark_margin", Number(event.target.value))
                    }
                  />
                </Field>
                <Field label={t.watermarkCover} hidden={!advanced}>
                  <input
                    type="number"
                    step="0.05"
                    min="0.01"
                    max="1"
                    value={form.watermark_cover}
                    onChange={(event) =>
                      update("watermark_cover", Number(event.target.value))
                    }
                  />
                </Field>
                <Field label={t.outroVideo} hint={t.outroHint}>
                  <div className="asset-grid">
                    {assets.outro.map((asset) => (
                      <div
                        key={asset.value}
                        className={`asset-card ${
                          form.outro === asset.value ? "active" : ""
                        }`}
                      >
                        <button
                          type="button"
                          className="asset-pick"
                          onClick={() =>
                            update(
                              "outro",
                              form.outro === asset.value ? "" : asset.value,
                            )
                          }
                          title={asset.value}
                        >
                          <video
                            className="asset-thumb"
                            src={`${assetUrl(asset.value)}#t=0.5`}
                            muted
                            playsInline
                            preload="metadata"
                          />
                          <span>
                            {asset.name}
                            {asset.size_mb ? ` · ${asset.size_mb} MB` : ""}
                          </span>
                        </button>
                        <button
                          type="button"
                          className="asset-remove"
                          aria-label={t.removeAssetAria(asset.name)}
                          onClick={() => void hideAsset("outro", asset.value)}
                        >
                          ×
                        </button>
                      </div>
                    ))}
                    <button
                      type="button"
                      className="asset-card asset-add"
                      onClick={() => outroFileRef.current?.click()}
                      disabled={assetBusy}
                      title={t.addAsset}
                    >
                      <span className="asset-plus">+</span>
                      <span>{t.addAsset}</span>
                    </button>
                    <input
                      ref={outroFileRef}
                      className="visually-hidden"
                      type="file"
                      accept=".mp4,.mov,.webm"
                      onChange={(event) => {
                        void uploadAssetFile("outro", event.target.files?.[0]);
                        event.target.value = "";
                      }}
                    />
                  </div>
                  {form.outro ? (
                    <video
                      key={form.outro}
                      className="asset-player"
                      src={assetUrl(form.outro)}
                      controls
                      muted
                      playsInline
                      preload="metadata"
                    />
                  ) : null}
                </Field>
                <Field label={t.postCaption}>
                  <input
                    value={form.post_caption}
                    onChange={(event) =>
                      update("post_caption", event.target.value)
                    }
                  />
                </Field>
                <Field label={t.hashtag}>
                  <input
                    value={form.hashtags}
                    onChange={(event) =>
                      update("hashtags", event.target.value)
                    }
                  />
                </Field>
              </div>
              {assets.hidden_count > 0 ? (
                <button
                  type="button"
                  className="ghost-btn"
                  onClick={() => void restoreHiddenAssets()}
                  disabled={assetBusy}
                >
                  {t.restoreHidden(assets.hidden_count)}
                </button>
              ) : null}
              <div className="checks">
                <Check
                  label={t.poster}
                  checked={form.poster}
                  onChange={(value) => update("poster", value)}
                />
                <Check
                  label={t.thumbnail}
                  checked={form.thumbnail}
                  onChange={(value) => update("thumbnail", value)}
                />
                <Check
                  label={t.postCaptionFile}
                  checked={form.post_auto}
                  onChange={(value) => update("post_auto", value)}
                />
                {advanced ? (
                  <Check
                    label={t.loudnorm}
                    checked={form.loudnorm}
                    onChange={(value) => update("loudnorm", value)}
                  />
                ) : null}
              </div>
              <details className="group" hidden={!advanced}>
                <summary>{t.thumbnailAudioDetails}</summary>
                <div className="grid">
                  <Field label={t.thumbnailStyle}>
                    <select
                      value={form.thumbnail_style}
                      onChange={(event) =>
                        update("thumbnail_style", event.target.value)
                      }
                    >
                      {["impact", "banner", "minimal", "boxed", "neon"].map(
                        (style) => (
                          <option key={style} value={style}>
                            {style}
                          </option>
                        ),
                      )}
                    </select>
                  </Field>
                  <Field label={t.thumbnailText}>
                    <input
                      value={form.thumbnail_text}
                      onChange={(event) =>
                        update("thumbnail_text", event.target.value)
                      }
                      placeholder={t.thumbnailTextPlaceholder}
                    />
                  </Field>
                  <Field label={t.crf}>
                    <input
                      type="number"
                      min={10}
                      max={35}
                      value={form.crf}
                      onChange={(event) =>
                        update("crf", Number(event.target.value))
                      }
                    />
                  </Field>
                  <Field label={t.downloadWorkers}>
                    <input
                      type="number"
                      min={1}
                      max={16}
                      value={form.workers}
                      onChange={(event) =>
                        update("workers", Number(event.target.value))
                      }
                    />
                  </Field>
                </div>
              </details>
            </div>

            <div className="section" hidden={!advanced}>
              <div className="section-head">
                <h2>{step.filter} · {t.filterSection}</h2>
                <small>{t.filterSubtitle}</small>
              </div>
              <div className="grid-3">
                <Field label={t.filterBlack}>
                  <input
                    type="number"
                    step="0.05"
                    min="0"
                    max="1"
                    value={form.filter_black}
                    onChange={(event) =>
                      update("filter_black", Number(event.target.value))
                    }
                  />
                </Field>
                <Field label={t.filterMotion}>
                  <input
                    type="number"
                    step="0.1"
                    min="0"
                    value={form.filter_motion}
                    onChange={(event) =>
                      update("filter_motion", Number(event.target.value))
                    }
                  />
                </Field>
                <Field label={t.cutsceneRatio}>
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    max="1"
                    value={form.filter_cutscene_ratio}
                    onChange={(event) =>
                      update(
                        "filter_cutscene_ratio",
                        Number(event.target.value),
                      )
                    }
                  />
                </Field>
              </div>
              <div className="checks">
                <Check
                  label={t.filterCutscene}
                  checked={form.filter_cutscene}
                  onChange={(value) => update("filter_cutscene", value)}
                />
                <Check
                  label={t.noFilter}
                  checked={form.no_filter}
                  onChange={(value) => update("no_filter", value)}
                />
                <Check
                  label={t.noMotion}
                  checked={form.no_motion}
                  onChange={(value) => update("no_motion", value)}
                />
                <Check
                  label={t.noCache}
                  checked={form.no_cache}
                  onChange={(value) => update("no_cache", value)}
                />
                <Check
                  label={t.noSkipUsed}
                  checked={form.no_skip_used}
                  onChange={(value) => update("no_skip_used", value)}
                />
              </div>
              <details className="group">
                <summary>{t.chatFetchDetails}</summary>
                <div className="grid">
                  <Field label={t.chatCsv}>
                    <input
                      value={form.chat}
                      onChange={(event) => update("chat", event.target.value)}
                      placeholder="path/chat.csv"
                    />
                  </Field>
                  <Field label={t.fetchFormat} hint={t.fetchFormatHint}>
                    <input
                      value={form.fetch_format}
                      onChange={(event) =>
                        update("fetch_format", event.target.value)
                      }
                      placeholder="298"
                    />
                  </Field>
                </div>
              </details>
            </div>

            <div className="actions">
              <button
                className="btn btn-primary"
                onClick={() => void startJob()}
                disabled={busy || running}
              >
                {busy ? t.sending : running ? t.jobRunning : t.startJob}
              </button>
              <button
                className="btn"
                hidden={!advanced}
                onClick={() => void startJob(true)}
                disabled={busy || running}
              >
                {t.dryRun}
              </button>
              <button
                className="btn btn-ghost"
                onClick={() => setForm(DEFAULT_FORM)}
                disabled={busy || running}
              >
                {t.resetForm}
              </button>
              {running ? (
                <button className="btn btn-danger" onClick={() => void cancelJob()}>
                  {t.cancel}
                </button>
              ) : null}
            </div>
            {error ? <div className="error">{error}</div> : null}
          </section>

          <aside className="side">
            <section className="panel job-panel">
              <div className="job-head">
                <div className="job-title">Job monitor</div>
                {job ? (
                  <span className={`badge ${job.status}`}>{job.status}</span>
                ) : (
                  <span className="badge">idle</span>
                )}
              </div>
              {!job ? (
                <div className="job-empty">
                  {t.jobEmptyBefore} <strong>{t.startJob}</strong>
                  {t.jobEmptyAfter}
                </div>
              ) : (
                <>
                  <div className="meta">
                    <span>{job.id}</span>
                    <span>{sourceName(job.source)}</span>
                    <span>{job.preset}</span>
                    <span>{fmtTime(elapsed)}</span>
                  </div>
                  <pre className="log" ref={logRef}>
                    {logs || t.waitingWorker}
                  </pre>
                  {job.error ? <div className="error">{job.error}</div> : null}
                  {job.contact_sheet_url ? (
                    <div className="sheet-block">
                      <div className="sheet-head">
                        <strong>Contact sheet</strong>
                        <a
                          href={job.contact_sheet_url}
                          target="_blank"
                          rel="noreferrer"
                        >
                          {t.openFullSize}
                        </a>
                      </div>
                      <a
                        href={job.contact_sheet_url}
                        target="_blank"
                        rel="noreferrer"
                      >
                        <Image
                          className="sheet-img"
                          src={job.contact_sheet_url}
                          alt={t.contactSheetAlt}
                          width={1224}
                          height={1358}
                          unoptimized
                        />
                      </a>
                      {job.clip_candidates && job.clip_candidates.length > 0 ? (
                        <ul className="sheet-list">
                          {job.clip_candidates.map((item) => (
                            <li key={item.index}>
                              <span>
                                #{String(item.index).padStart(2, "0")}
                              </span>
                              <code>
                                {item.start.toFixed(1)}-{item.end.toFixed(1)}
                              </code>
                              <span>{item.duration.toFixed(1)} {t.secondsShort}</span>
                              <span>{t.scoreLabel(item.score.toFixed(2))}</span>
                            </li>
                          ))}
                        </ul>
                      ) : null}
                    </div>
                  ) : null}
                  {job.clips && job.clips.length > 0 ? (
                    <div className="clip-grid">
                      {job.clips.map((clip: Clip, index: number) => (
                        <article className="clip-card" key={clip.file}>
                          {clip.url ? (
                            <video
                              controls
                              preload="metadata"
                              poster={clip.poster_url}
                              src={clip.url}
                            />
                          ) : null}
                          <div className="clip-body">
                            <div className="clip-title">
                              <span>
                                #{String(index + 1).padStart(2, "0")}{" "}
                                {clip.file}
                              </span>
                              <span>{clip.size_mb?.toFixed(1)} MB</span>
                            </div>
                            <div className="clip-sub">
                              {t.clipMeta(
                                fmtTime(clip.start),
                                fmtTime(clip.end),
                                clip.score?.toFixed(2) ?? "—",
                                clip.captions?.lines ?? 0,
                              )}
                            </div>
                            <div className="clip-links">
                              {clip.url ? (
                                <a href={clip.url} target="_blank" rel="noreferrer">
                                  {t.openVideo}
                                </a>
                              ) : null}
                              {clip.poster_url ? (
                                <a
                                  href={clip.poster_url}
                                  target="_blank"
                                  rel="noreferrer"
                                >
                                  poster
                                </a>
                              ) : null}
                              {clip.thumbnail_url ? (
                                <a
                                  href={clip.thumbnail_url}
                                  target="_blank"
                                  rel="noreferrer"
                                >
                                  thumbnail
                                </a>
                              ) : null}
                              {clip.caption_url ? (
                                <a
                                  href={clip.caption_url}
                                  target="_blank"
                                  rel="noreferrer"
                                >
                                  caption
                                </a>
                              ) : null}
                            </div>
                          </div>
                        </article>
                      ))}
                    </div>
                  ) : job.status === "done" ? (
                    <div className="job-empty">
                      {t.noClipsBefore} <code>{job.outdir}</code>
                      {t.noClipsAfter}
                    </div>
                  ) : null}
                </>
              )}
            </section>

            <section className="panel recent">
              <h2>Recent jobs</h2>
              {recent.length === 0 ? (
                <p className="hint">Belum ada riwayat.</p>
              ) : (
                <div className="recent-list">
                  {recent.map((item) => (
                    <button
                      className="recent-item"
                      key={item.id}
                      onClick={() => void openJob(item.id)}
                    >
                      <span>
                        {sourceName(item.source)}
                        <small>
                          {fmtDate(item.created_at, lang)} · {t.clipCountShort(item.clip_count ?? 0)}
                        </small>
                      </span>
                      <span className={`badge ${item.status}`}>
                        {item.status}
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </section>
          </aside>
        </div>
      </main>
    </>
  );
}
