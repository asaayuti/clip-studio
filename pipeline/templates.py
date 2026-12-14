"""
templates.py — template visual untuk klip.

Setiap template mendefinisikan kanvas + cara menata facecam/gameplay + overlay
teks. Dua gaya yang sudah ada:

- banner : 4:5, bar putih di atas (judul kapital + emoji), facecam kiri atas.
- hookbox: 9:16, facecam strip penuh di atas, kotak hook putih + tag merah
  yang tampil beberapa detik pertama.

Template dipilih lewat `--template <key>` di highlights.py. Menambah template
baru = tambah entri di TEMPLATES + renderer overlay-nya di file ini.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

ASSET_DIR = Path(__file__).resolve().parent / "assets"
FONT_DIR = ASSET_DIR / "fonts"

WHITE = (255, 255, 255, 255)
BLACK = (12, 12, 12, 255)
BLUE = (25, 97, 185, 255)  # #1961B9, biru aksen hook
BLUE_LIGHT = (62, 139, 237, 255)  # #3E8BED, aksen di kotak gelap
RED = (196, 11, 45, 255)  # #C40B2D, merah tag & aksen hook putih
RENDER_VERSION = 3  # naikkan kalau proporsi/font/warna overlay berubah

# proporsi banner 4:5 (referensi: 720x902, banner 132 px)
BANNER_H_FRAC = 0.1466
BANNER_CAP_FRAC = 58 / 132  # tinggi huruf kapital / tinggi banner
BANNER_TEXT_CENTER_FRAC = 74.5 / 132
BANNER_PAD_FRAC = 45 / 720
BANNER_MAX_X_FRAC = 0.874
BANNER_FACE_FRAC = 218 / 720
BANNER_FACE_ASPECT = 218 / 264  # kotak facecam referensi (potret)

# proporsi hookbox 9:16 (referensi: 576x1024)
HOOK_CAM_H_FRAC = 250 / 1024
HOOK_CAM_BIAS = 0.05  # 0 = ambil dari atas facecam (jaga kepala)
HOOK_BOX_W_FRAC = 428 / 576
HOOK_BOX_TOP_FRAC = 637 / 1024
HOOK_FONT_FRAC = 36 / 576  # ukuran font / lebar kanvas
HOOK_LH_FRAC = 36 / 576
HOOK_PAD_X_FRAC = 18 / 576
HOOK_PAD_Y_FRAC = 17 / 576
HOOK_RADIUS_FRAC = 12 / 576
HOOK_TAG_FONT_FRAC = 22 / 576
HOOK_TAG_PAD_X_FRAC = 12 / 576
HOOK_TAG_H_FRAC = 30 / 576
HOOK_TAG_RADIUS_FRAC = 8 / 576


@dataclass(frozen=True)
class Template:
    key: str
    name: str
    description: str
    width: int
    height: int
    style: str  # "banner" | "hookbox"
    facecam: str  # "overlay" | "strip"
    text_kind: str  # "title" | "hook"
    preview: str = ""

    @property
    def size(self) -> tuple[int, int]:
        return self.width, self.height


THUMBNAIL_STYLES = ("impact", "banner", "minimal", "boxed", "neon")

TEMPLATES: dict[str, Template] = {
    "banner": Template(
        key="banner",
        name="Banner 4:5",
        description=(
            "Bar putih + judul kapital + emoji, facecam kiri atas, "
            "gameplay 4:5 penuh. Cocok buat clip reaksi/review."
        ),
        width=1080,
        height=1350,
        style="banner",
        facecam="overlay",
        text_kind="title",
        preview="assets/templates/banner.jpg",
    ),
}

# Hook overlay berdiri sendiri: kotak hook transparan yang ditempel ke layout
# split/single, bukan template layout tersendiri.
HOOK_OVERLAY = Template(
    key="hookbox",
    name="Hook Overlay",
    description=(
        "Kotak hook transparan di awal klip; ditempel ke layout split "
        "atau single tanpa mengubah komposisinya."
    ),
    width=1080,
    height=1920,
    style="hookbox",
    facecam="strip",
    text_kind="hook",
)


def get_template(key: str) -> Template:
    """Ambil template berdasarkan key; error jelas kalau tidak ada."""
    try:
        return TEMPLATES[key]
    except KeyError:
        pilihan = ", ".join(TEMPLATES)
        raise SystemExit(f"template tidak dikenal: {key} (pilihan: {pilihan})")


def list_templates() -> list[Template]:
    return list(TEMPLATES.values())


# --------------------------------------------------------------------- utils


def _require_pillow():
    try:
        from PIL import Image, ImageDraw, ImageFilter, ImageFont
    except ImportError:
        raise SystemExit(
            "template butuh Pillow. Install:\n"
            "  uv pip install --python .venv/bin/python pillow"
        )
    return Image, ImageDraw, ImageFilter, ImageFont


def _font_path(name: str) -> Path:
    path = FONT_DIR / name
    if not path.is_file():
        raise SystemExit(f"font template tidak ada: {path}")
    return path


def _emoji_font_path() -> Path | None:
    """Cari font emoji berwarna lewat fontconfig, lalu path umum."""
    try:
        res = subprocess.run(
            ["fc-match", "-f", "%{file}", "Noto Color Emoji"],
            capture_output=True,
            text=True,
            check=False,
        )
        p = Path(res.stdout.strip())
        if res.returncode == 0 and p.is_file() and "Emoji" in p.name:
            return p
    except OSError:
        pass
    for candidate in (
        Path("/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf"),
        Path("/usr/share/fonts/noto/NotoColorEmoji.ttf"),
        Path.home() / ".local/share/fonts/NotoColorEmoji.ttf",
    ):
        if candidate.is_file():
            return candidate
    return None


def _is_emoji(ch: str) -> bool:
    cp = ord(ch[0])
    return (
        0x1F300 <= cp <= 0x1FAFF
        or 0x2600 <= cp <= 0x27BF
        or 0x2B00 <= cp <= 0x2BFF
        or cp in (0xA9, 0xAE, 0x203C, 0x2049, 0x2122, 0x2139, 0x3030, 0x303D)
        or cp in (0x3297, 0x3299)
    )


def _graphemes(text: str) -> list[str]:
    """Kelompokkan emoji + variation selector/ZWJ/skin tone jadi satu unit."""
    out: list[str] = []
    i = 0
    while i < len(text):
        cluster = text[i]
        i += 1
        while i < len(text):
            cp = ord(text[i])
            if cp in (0xFE0F, 0xFE0E, 0x20E3) or 0x1F3FB <= cp <= 0x1F3FF:
                cluster += text[i]
                i += 1
            elif cp == 0x200D and i + 1 < len(text):
                cluster += text[i] + text[i + 1]
                i += 2
            else:
                break
        out.append(cluster)
    return out


def _runs(text: str) -> list[tuple[bool, str]]:
    """Pisah teks jadi run (emoji?, teks) supaya bisa pakai dua font."""
    merged: list[list] = []
    for cluster in _graphemes(text):
        emoji = _is_emoji(cluster)
        if merged and merged[-1][0] == emoji:
            merged[-1][1] += cluster
        else:
            merged.append([emoji, cluster])
    return [(bool(e), s) for e, s in merged]


def _cap_height(font) -> int:
    """Tinggi huruf kapital 'M' dalam piksel (ink bbox)."""
    Image, ImageDraw, _, _ = _require_pillow()
    size = max(8, int(font.size))
    im = Image.new("L", (size * 3, size * 3), 0)
    ImageDraw.Draw(im).text((size, size * 2), "M", font=font, fill=255, anchor="ls")
    bbox = im.getbbox()
    return max(1, (bbox[3] - bbox[1]) if bbox else 1)


def _inter(size: int, weight: int = 700):
    """Inter variable dengan optical size maksimum + weight tertentu."""
    _, _, _, ImageFont = _require_pillow()
    font = ImageFont.truetype(str(_font_path("Inter[opsz,wght].ttf")), size)
    try:
        font.set_variation_by_axes([32, weight])
    except (OSError, ValueError):
        try:
            font.set_variation_by_name("Bold" if weight >= 700 else "SemiBold")
        except (OSError, ValueError):
            pass
    return font


def _slug(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]


def _even(value: int) -> int:
    return value - (value % 2)


# -------------------------------------------------------------------- banner


def render_banner(text: str, width: int, banner_h: int, out_path: Path) -> Path:
    """
    Render bar putih + judul kapital + emoji (kalau ada), simpan PNG.

    Proporsi mengikuti referensi: padding kiri 6,25% lebar, tinggi kapital
    44% tinggi banner, teks sedikit di bawah tengah bar.
    """
    Image, ImageDraw, _, ImageFont = _require_pillow()
    text = " ".join(text.upper().split())
    if not text:
        raise SystemExit("judul banner kosong")

    cap_target = max(8, round(banner_h * BANNER_CAP_FRAC))
    center_y = banner_h * BANNER_TEXT_CENTER_FRAC
    pad_x = round(width * BANNER_PAD_FRAC)
    max_x = width * BANNER_MAX_X_FRAC

    anton = _font_path("Anton-Regular.ttf")
    probe = ImageFont.truetype(str(anton), 100)
    cap_ratio = _cap_height(probe) / 100.0
    font_size = round(cap_target / cap_ratio)
    font = ImageFont.truetype(str(anton), font_size)
    cap = _cap_height(font)

    emoji_path = _emoji_font_path()
    emoji_font = None
    if emoji_path is not None:
        try:
            emoji_font = ImageFont.truetype(str(emoji_path), 109)
        except OSError:
            emoji_font = None

    def measure(font_, cap_, emoji_h_):
        total = 0.0
        for is_emoji, run in _runs(text):
            if is_emoji:
                total += emoji_h_ * 0.86 + cap_ * 0.31
            else:
                total += font_.getlength(run)
        return total

    # kalau judul panjang, kecilkan sampai muat
    min_cap = max(14, round(cap_target * 0.25))
    target_cap = cap_target
    while target_cap > min_cap:
        font_size = round(target_cap / cap_ratio)
        font = ImageFont.truetype(str(anton), font_size)
        cap = _cap_height(font)
        if pad_x + measure(font, cap, cap * 0.9) <= max_x:
            break
        target_cap -= 2
    font_size = round(target_cap / cap_ratio)
    font = ImageFont.truetype(str(anton), font_size)
    cap = _cap_height(font)

    im = Image.new("RGB", (width, banner_h), "white")
    draw = ImageDraw.Draw(im)
    bbox = draw.textbbox((0, 0), "M", font=font, anchor="ls")
    baseline = center_y + (-bbox[1]) / 2.0

    x = float(pad_x)
    for is_emoji, run in _runs(text):
        if not is_emoji:
            draw.text((x, baseline), run, font=font, fill=(0, 0, 0), anchor="ls")
            x += font.getlength(run)
            continue
        if emoji_font is None:
            continue
        eh = max(8, round(cap * 0.9))
        em = Image.new("RGBA", (220, 220), (0, 0, 0, 0))
        ImageDraw.Draw(em).text(
            (110, 110), run, font=emoji_font, embedded_color=True, anchor="mm"
        )
        bbox = em.getbbox()
        if not bbox:
            continue
        em = em.crop(bbox)
        ew = max(1, round(em.width * eh / em.height))
        em = em.resize((ew, eh), Image.LANCZOS)
        if run and text and x > pad_x:
            x += cap * 0.31
        im.paste(em, (round(x), round(center_y - eh / 2)), em)
        x += ew

    out_path.parent.mkdir(parents=True, exist_ok=True)
    im.save(out_path)
    return out_path


# ------------------------------------------------------------------- hookbox


def _parse_hook(text: str) -> list[list[tuple[str, bool]]]:
    """
    Parse hook jadi baris -> segmen (teks, aksen?).

    `**kata**` = warna aksen (biru). `\\n` atau `|` = baris baru. Baris yang terlalu
    panjang di-wrap otomatis saat render.
    """
    text = text.replace("\\n", "\n").replace("|", "\n")
    lines: list[list[tuple[str, bool]]] = []
    for raw in text.split("\n"):
        raw = raw.strip()
        if not raw:
            continue
        segs: list[tuple[str, bool]] = []
        for part in re.split(r"(\*\*.*?\*\*)", raw):
            if not part:
                continue
            red = part.startswith("**") and part.endswith("**") and len(part) > 4
            body = part[2:-2] if red else part
            segs.append((body, red))
        if segs:
            lines.append(segs)
    return lines


def _line_width(font, segs: list[tuple[str, bool]]) -> float:
    return sum(font.getlength(t) for t, _ in segs)


def _wrap_line(font, segs: list[tuple[str, bool]], max_w: float):
    """Wrap satu baris jadi beberapa baris, warna per kata dipertahankan."""
    words: list[tuple[str, bool]] = [
        (piece, red) for text, red in segs for piece in text.split()
    ]
    lines: list[list[tuple[str, bool]]] = []
    cur: list[tuple[str, bool]] = []
    cur_w = 0.0
    space = font.getlength(" ")
    for word, red in words:
        w = font.getlength(word)
        add = w if not cur else space + w
        if cur and cur_w + add > max_w:
            lines.append(cur)
            cur = [(word, red)]
            cur_w = w
        else:
            if cur:
                cur.append((" ", False))
                cur_w += space
            cur.append((word, red))
            cur_w += w
    if cur:
        lines.append(cur)
    return lines or [[]]


def render_hookbox(
    hook: str,
    tag: str,
    width: int,
    height: int,
    out_path: Path,
    tag_color: tuple[int, int, int, int] = RED,
    style: str = "white",
) -> Path:
    """
    Render overlay kotak hook full-canvas (RGBA transparan).

    style="white": kotak putih, teks hitam, highlight merah (default).
    style="dark": kotak navy gelap semi-transparan, teks putih, highlight biru,
    border tipis biru — lebih menyatu dengan gameplay.
    """
    Image, ImageDraw, ImageFilter, _ = _require_pillow()
    parsed = _parse_hook(hook)
    if not parsed:
        raise SystemExit("hook kosong")

    base_size = max(10, round(width * HOOK_FONT_FRAC))
    box_w = round(width * HOOK_BOX_W_FRAC)
    box_x = (width - box_w) // 2
    box_top = round(height * HOOK_BOX_TOP_FRAC)
    pad_x = round(width * HOOK_PAD_X_FRAC)
    pad_y = round(width * HOOK_PAD_Y_FRAC)
    max_w = box_w - 2 * pad_x
    shadow_pad = max(10, round(width * 0.03))
    margin = shadow_pad * 2

    def layout(size_: int):
        """Wrap hook pada ukuran font tertentu; line-height ikut mengecil."""
        font_ = _inter(size_, 700)
        line_h_ = max(8, round(size_ * (HOOK_LH_FRAC / HOOK_FONT_FRAC)))
        lines_: list[list[tuple[str, bool]]] = []
        for segs in parsed:
            if _line_width(font_, segs) > max_w:
                lines_.extend(_wrap_line(font_, segs, max_w))
            else:
                lines_.append(segs)
        box_h_ = pad_y * 2 + len(lines_) * line_h_
        return font_, lines_, line_h_, box_h_

    size = base_size
    font, lines, line_h, box_h = layout(size)
    max_box_h = max(1, height - box_top - margin)
    while size > 10 and (
        any(_line_width(font, ln) > max_w for ln in lines) or box_h > max_box_h
    ):
        size -= 1
        font, lines, line_h, box_h = layout(size)

    # Hook ekstrem: naikkan kotak supaya tetap di dalam kanvas, lalu potong
    # baris terakhir hanya kalau benar-benar tidak muat setinggi apa pun.
    if box_h > max_box_h:
        box_top = max(margin, height - margin - box_h)
    if box_h > height - 2 * margin:
        max_lines = max(1, (height - 2 * margin - pad_y * 2) // max(1, line_h))
        lines = lines[:max_lines]
        box_h = pad_y * 2 + len(lines) * line_h
        box_top = max(margin, height - margin - box_h)

    radius = round(width * HOOK_RADIUS_FRAC)

    # layer kerja: shadow butuh ruang di luar kotak
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))

    shadow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle(
        (box_x + 2, box_top + 6, box_x + box_w + 2, box_top + box_h + 6),
        radius=radius,
        fill=(0, 0, 0, 90),
    )
    layer.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(shadow_pad / 2)))
    if style not in ("white", "dark"):
        raise SystemExit(f"hook style tidak dikenal: {style}")
    box_fill = WHITE if style == "white" else (8, 16, 28, 225)
    box_outline = None if style == "white" else (*BLUE[:3], 95)
    text_fill = BLACK if style == "white" else WHITE
    accent = RED if style == "white" else BLUE_LIGHT
    draw = ImageDraw.Draw(layer)
    draw.rounded_rectangle(
        (box_x, box_top, box_x + box_w, box_top + box_h),
        radius=radius,
        fill=box_fill,
        outline=box_outline,
        width=2 if box_outline else 1,
    )

    space = font.getlength(" ")
    for i, segs in enumerate(lines):
        y = box_top + pad_y + line_h * i + line_h / 2
        lw = _line_width(font, segs)
        x = box_x + (box_w - lw) / 2
        for text_, red in segs:
            if text_ == " ":
                x += space
                continue
            draw.text(
                (x, y),
                text_,
                font=font,
                fill=(accent if red else text_fill),
                anchor="lm",
            )
            x += font.getlength(text_)

    # tag biru di pojok kiri atas kotak
    tag = (tag or "").strip()
    if tag:
        tag_size = max(8, round(width * HOOK_TAG_FONT_FRAC))
        tag_font = _inter(tag_size, 700)
        tag_h = round(width * HOOK_TAG_H_FRAC)
        tag_pad_x = round(width * HOOK_TAG_PAD_X_FRAC)
        tag_w = round(tag_font.getlength(tag)) + tag_pad_x * 2
        tag_x = box_x - round(width * 0.021)
        tag_y = max(round(width * 0.008), box_top - round(width * 0.028))
        tag_r = round(width * HOOK_TAG_RADIUS_FRAC)
        tag_shadow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        ImageDraw.Draw(tag_shadow).rounded_rectangle(
            (tag_x + 1, tag_y + 3, tag_x + tag_w + 1, tag_y + tag_h + 3),
            radius=tag_r,
            fill=(0, 0, 0, 70),
        )
        layer.alpha_composite(
            tag_shadow.filter(ImageFilter.GaussianBlur(max(2, shadow_pad / 4)))
        )
        draw = ImageDraw.Draw(layer)
        draw.rounded_rectangle(
            (tag_x, tag_y, tag_x + tag_w, tag_y + tag_h),
            radius=tag_r,
            fill=tag_color,
        )
        draw.text(
            (tag_x + tag_w / 2, tag_y + tag_h / 2 + 1),
            tag,
            font=tag_font,
            fill=WHITE,
            anchor="mm",
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    layer.save(out_path)
    return out_path


# ---------------------------------------------------------------- public API


def build_overlay(
    template: Template,
    *,
    title: str = "",
    hook: str = "",
    tag: str = "",
    outdir: Path,
    hook_duration: float = 3.0,
    hook_style: str = "white",
) -> dict:
    """
    Render overlay template dan kembalikan metadata untuk export.

    Dict berisi path PNG, jenis, ukuran kanvas, dan geometri yang dipakai
    ffmpeg (tinggi banner / tinggi strip facecam / durasi hook).
    """
    # ffmpeg export berjalan dengan cwd=captions; path overlay harus absolut
    outdir = Path(outdir).resolve()
    if template.style == "banner":
        banner_h = round(template.height * BANNER_H_FRAC)
        text = " ".join(title.split())
        path = outdir / "titles" / f"banner-v{RENDER_VERSION}-{_slug(text)}.png"
        if not path.is_file():
            render_banner(text, template.width, banner_h, path)
        return {
            "kind": "banner",
            "path": path,
            "canvas": template.size,
            "banner_h": banner_h,
            "facecam_frac": BANNER_FACE_FRAC,
            "facecam_aspect": BANNER_FACE_ASPECT,
        }

    if template.style == "hookbox":
        cam_h = _even(round(template.height * HOOK_CAM_H_FRAC))
        key = _slug(f"v{RENDER_VERSION}\x00{hook}\x00{tag}\x00{hook_style}")
        path = outdir / "titles" / f"hookbox-v{RENDER_VERSION}-{key}.png"
        if not path.is_file():
            render_hookbox(
                hook, tag, template.width, template.height, path, style=hook_style
            )
        return {
            "kind": "hookbox",
            "path": path,
            "canvas": template.size,
            "cam_h": cam_h,
            "cam_bias": HOOK_CAM_BIAS,
            "hook_seconds": max(0.1, float(hook_duration)),
        }

    raise SystemExit(f"style template tidak dikenal: {template.style}")


def _thumb_wrap(font, text: str, max_w: float) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if current and font.getlength(candidate) > max_w:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines or [""]


def _thumb_fit(
    text: str,
    font_factory,
    max_w: float,
    max_h: float,
    max_size: int,
    max_lines: int = 3,
    min_size: int = 14,
):
    size = max(min_size, max_size)
    while True:
        font = font_factory(size)
        lines = _thumb_wrap(font, text, max_w)
        line_h = size * 1.12
        if len(lines) <= max_lines and len(lines) * line_h <= max_h:
            return font, lines
        if size <= min_size:
            limit = max(1, min(max_lines, int(max_h / line_h)))
            if len(lines) > limit:
                lines = lines[:limit]
                last = lines[-1].rstrip()
                while last and font.getlength(last + "…") > max_w:
                    if " " not in last:
                        break
                    last = last.rsplit(" ", 1)[0]
                lines[-1] = (last + "…") if last else "…"
            return font, lines
        size = max(min_size, size - 4)


def _thumb_gradient(width: int, height: int, start_frac: float, alpha: int):
    Image, ImageDraw, _, _ = _require_pillow()
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    start = int(height * start_frac)
    span = max(1, height - start)
    for y in range(start, height):
        value = int(alpha * (y - start) / span)
        draw.line([(0, y), (width, y)], fill=(0, 0, 0, value))
    return overlay


def render_thumbnail(
    frame: Path,
    text: str,
    width: int,
    height: int,
    out_path: Path,
    style: str = "impact",
) -> Path:
    """
    Render thumbnail dari satu frame klip.

    Gaya: impact (judul besar Anton), banner (bar putih atas), minimal
    (teks Inter kecil di bawah), boxed (kotak putih). Tanpa teks, frame
    tetap disimpan sebagai thumbnail bersih.
    """
    if style not in THUMBNAIL_STYLES:
        pilihan = ", ".join(THUMBNAIL_STYLES)
        raise SystemExit(f"thumbnail style tidak dikenal: {style} ({pilihan})")
    Image, ImageDraw, _, ImageFont = _require_pillow()
    from PIL import ImageOps

    base = ImageOps.fit(
        Image.open(frame).convert("RGB"), (width, height), Image.LANCZOS
    )
    text = " ".join((text or "").split())
    draw = ImageDraw.Draw(base)

    if style == "banner":
        bar_h = max(1, round(height * 0.17))
        if text:
            draw.rectangle((0, 0, width, bar_h), fill="white")
            font, lines = _thumb_fit(
                text.upper(),
                lambda size: ImageFont.truetype(
                    str(_font_path("Anton-Regular.ttf")), size
                ),
                width * 0.88,
                bar_h * 0.75,
                max(14, int(bar_h * 0.55)),
                2,
            )
            line_h = font.size * 1.12
            y = bar_h / 2 - (len(lines) - 1) * line_h / 2
            for line in lines:
                draw.text(
                    (width / 2, y),
                    line,
                    font=font,
                    fill="black",
                    anchor="mm",
                )
                y += line_h
    elif style == "impact":
        if text:
            base = Image.alpha_composite(
                base.convert("RGBA"),
                _thumb_gradient(width, height, 0.42, 205),
            ).convert("RGB")
            draw = ImageDraw.Draw(base)
            font, lines = _thumb_fit(
                text.upper(),
                lambda size: ImageFont.truetype(
                    str(_font_path("Anton-Regular.ttf")), size
                ),
                width * 0.88,
                height * 0.42,
                max(14, int(height * 0.14)),
                3,
            )
            line_h = font.size * 1.12
            total = len(lines) * line_h
            y = height - height * 0.07 - total + line_h / 2
            for line in lines:
                draw.text(
                    (width / 2, y),
                    line,
                    font=font,
                    fill=WHITE,
                    anchor="mm",
                    stroke_width=max(2, int(font.size * 0.055)),
                    stroke_fill=(0, 0, 0),
                )
                y += line_h
    elif style == "minimal":
        if text:
            base = Image.alpha_composite(
                base.convert("RGBA"),
                _thumb_gradient(width, height, 0.62, 170),
            ).convert("RGB")
            draw = ImageDraw.Draw(base)
            font, lines = _thumb_fit(
                text,
                lambda size: _inter(size, 600),
                width * 0.84,
                height * 0.24,
                max(14, int(height * 0.042)),
                4,
            )
            line_h = font.size * 1.2
            y = height - height * 0.08 - (len(lines) - 1) * line_h
            for line in lines:
                draw.text(
                    (width * 0.08, y),
                    line,
                    font=font,
                    fill=WHITE,
                    anchor="lm",
                    stroke_width=max(1, int(font.size * 0.035)),
                    stroke_fill=(0, 0, 0),
                )
                y += line_h
    elif style == "neon":
        if text:
            base = Image.alpha_composite(
                base.convert("RGBA"),
                _thumb_gradient(width, height, 0.38, 215),
            ).convert("RGB")
            draw = ImageDraw.Draw(base)
            font, lines = _thumb_fit(
                text.upper(),
                lambda size: ImageFont.truetype(
                    str(_font_path("Anton-Regular.ttf")), size
                ),
                width * 0.88,
                height * 0.42,
                max(14, int(height * 0.14)),
                3,
            )
            line_h = font.size * 1.12
            total = len(lines) * line_h
            y = height - height * 0.07 - total + line_h / 2
            for line in lines:
                draw.text(
                    (width / 2, y),
                    line,
                    font=font,
                    fill=WHITE,
                    anchor="mm",
                    stroke_width=max(3, int(font.size * 0.07)),
                    stroke_fill=BLUE_LIGHT,
                )
                y += line_h
    elif style == "boxed" and text:
        font, lines = _thumb_fit(
            text,
            lambda size: _inter(size, 700),
            width * 0.78,
            height * 0.24,
            max(14, int(height * 0.042)),
            4,
        )
        line_h = font.size * 1.2
        text_w = max(font.getlength(line) for line in lines)
        pad = max(12, int(width * 0.03))
        box_w = min(width * 0.9, text_w + pad * 2)
        box_h = len(lines) * line_h + pad * 2
        x = (width - box_w) / 2
        y = height - height * 0.08 - box_h
        draw.rounded_rectangle(
            (x, y, x + box_w, y + box_h),
            radius=max(8, int(width * 0.02)),
            fill=(255, 255, 255),
        )
        ty = y + pad + line_h / 2
        for line in lines:
            draw.text(
                (width / 2, ty),
                line,
                font=font,
                fill=(12, 12, 12),
                anchor="mm",
            )
            ty += line_h

    out_path.parent.mkdir(parents=True, exist_ok=True)
    base.save(out_path, quality=92)
    return out_path


def format_list() -> str:
    lines = ["Template tersedia:", ""]
    for t in list_templates():
        lines.append(f"  {t.key:9s} {t.name:14s} {t.width}x{t.height}")
        lines.append(f"            {t.description}")
        if t.preview:
            preview = Path(t.preview)
            if not preview.is_absolute():
                preview = Path(__file__).resolve().parent / preview
            lines.append(f"            preview: {preview}")
        lines.append("")
    return "\n".join(lines).rstrip()
