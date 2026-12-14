"""Contact sheet kandidat: tiga frame per klip untuk review cepat."""

from __future__ import annotations

import tempfile
from pathlib import Path

from media import make_poster
from selection import Clip


def build_contact_sheet(
    src: Path,
    clips: list[Clip],
    out: Path,
    cols: int = 3,
    thumb_w: int = 384,
    fractions: tuple[float, ...] = (0.25, 0.5, 0.75),
) -> Path | None:
    """Susun frame awal/tengah/akhir tiap kandidat jadi satu JPEG.

    Frame diambil dari sumber (atau proxy 240p saat mode URL), jadi review
    bisa dilakukan sebelum encode dan tanpa mengunduh video penuh.
    """
    if not clips:
        return None
    from PIL import Image, ImageDraw, ImageFont, ImageOps

    cell_h = int(thumb_w * 9 / 16)
    margin = 24
    gap = 12
    label_h = 34
    cols = max(1, cols)
    per_clip = list(fractions) or [0.5]
    rows = (len(per_clip) + cols - 1) // cols
    width = margin * 2 + cols * thumb_w + (cols - 1) * gap
    height = margin * 2 + len(clips) * (label_h + rows * (cell_h + gap))
    sheet = Image.new("RGB", (width, height), (18, 18, 22))
    draw = ImageDraw.Draw(sheet)
    font_path = (
        Path(__file__).resolve().parent / "assets" / "fonts" / "Inter[opsz,wght].ttf"
    )
    try:
        font = ImageFont.truetype(str(font_path), 20)
    except OSError:
        font = ImageFont.load_default()

    with tempfile.TemporaryDirectory(prefix="clip-sheet-") as folder:
        tmp = Path(folder)
        y = margin
        for index, clip in enumerate(clips, 1):
            label = (
                f"#{index:02d}  {clip.start:7.1f}s–{clip.end:7.1f}s"
                f"  ({clip.duration:4.1f}s)  skor {clip.score:.2f}"
            )
            draw.text((margin, y + 4), label, fill=(235, 235, 240), font=font)
            y += label_h
            for slot, frac in enumerate(per_clip):
                row, col = divmod(slot, cols)
                x = margin + col * (thumb_w + gap)
                ty = y + row * (cell_h + gap)
                frame = tmp / f"{index:02d}-{slot}.jpg"
                at = clip.start + clip.duration * min(max(frac, 0.0), 1.0)
                made = make_poster(src, at, frame)
                if made is not None:
                    with Image.open(made) as img:
                        fitted = ImageOps.fit(img.convert("RGB"), (thumb_w, cell_h))
                        sheet.paste(fitted, (x, ty))
                else:
                    draw.rectangle((x, ty, x + thumb_w, ty + cell_h), fill=(40, 40, 46))
                    draw.text(
                        (x + 12, ty + 12),
                        f"frame gagal @ {at:.1f}s",
                        fill=(180, 180, 190),
                        font=font,
                    )
            y += rows * (cell_h + gap)

    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, quality=90)
    return out
