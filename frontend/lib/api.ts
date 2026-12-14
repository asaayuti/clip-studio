export type AssetKind = "watermark" | "outro";

async function parse<T>(res: Response): Promise<T> {
  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (!res.ok) {
    const raw =
      data && typeof data === "object" && "detail" in data
        ? (data as { detail: unknown }).detail
        : text || `HTTP ${res.status}`;
    // API mengirim daftar alasan validasi; gabungkan agar enak dibaca.
    const detail = Array.isArray(raw)
      ? raw.map((item) => String(item)).join("; ")
      : String(raw);
    throw new Error(detail);
  }
  return data as T;
}

export async function api<T>(
  path: string,
  init?: RequestInit,
): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    cache: "no-store",
  });
  return parse<T>(res);
}

export async function uploadAsset(
  kind: AssetKind,
  file: File,
): Promise<{ value: string; name: string }> {
  const query = new URLSearchParams({ kind, name: file.name });
  const res = await fetch(`/api/assets?${query.toString()}`, {
    method: "POST",
    headers: { "Content-Type": file.type || "application/octet-stream" },
    body: file,
    cache: "no-store",
  });
  return parse<{ value: string; name: string }>(res);
}

export async function restoreAssets(): Promise<void> {
  const res = await fetch("/api/assets/restore", {
    method: "POST",
    cache: "no-store",
  });
  await parse<{ ok: boolean }>(res);
}

export async function hideAsset(value: string): Promise<void> {
  const query = new URLSearchParams({ path: value });
  const res = await fetch(`/api/assets?${query.toString()}`, {
    method: "DELETE",
    cache: "no-store",
  });
  await parse<{ ok: boolean }>(res);
}
