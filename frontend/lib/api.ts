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
