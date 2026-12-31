"""Approximate PNG preview of the deck (shapes, pictures, wrapped text, tables) for layout QA."""

import io
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.util import Emu

DECK = Path("/Users/leonard/cursor demo ai/agents/docs/LII-NIST-SIEM-SOAR-Deck.pptx")
OUT = Path("/tmp/deck_preview")
DPI = 110
FONT_REG = "/System/Library/Fonts/Supplemental/Arial.ttf"
FONT_BOLD = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"

OUT.mkdir(exist_ok=True)
prs = Presentation(str(DECK))
W, H = int(prs.slide_width / 914400 * DPI), int(prs.slide_height / 914400 * DPI)
overflows = []


def px(emu):
    return int(Emu(emu).inches * DPI)


def font(size_pt, bold):
    return ImageFont.truetype(FONT_BOLD if bold else FONT_REG, max(1, int(size_pt * DPI / 72)))


def rgb(fill):
    try:
        if fill.type == 1:
            return "#" + str(fill.fore_color.rgb)
    except Exception:
        pass
    return None


def draw_text_frame(draw, tf, x, y, w, h, label):
    """Word-wrap every run of every paragraph; return the used height in pixels."""
    ml, mt = px(tf.margin_left), px(tf.margin_top)
    cx, cy = x + ml, y + mt
    max_w = w - ml - px(tf.margin_right)
    for para in tf.paragraphs:
        runs = [(r.text, r.font.size.pt if r.font.size else 12, bool(r.font.bold),
                 "#" + str(r.font.color.rgb) if r.font.color and r.font.color.type else "#000000")
                for r in para.runs]
        if not runs:
            cy += int(12 * DPI / 72 * 1.2)
            continue
        line_h = int(max(s for _, s, _, _ in runs) * DPI / 72 * 1.2)
        lx = cx
        for text, size, bold, color in runs:
            f = font(size, bold)
            for chunk in text.split("\n"):
                words = chunk.split(" ")
                for i, word in enumerate(words):
                    token = word + (" " if i < len(words) - 1 else "")
                    tw = draw.textlength(token, font=f)
                    if lx + tw > cx + max_w and lx > cx:
                        lx, cy = cx, cy + line_h
                    draw.text((lx, cy), token, font=f, fill=color)
                    lx += tw
                if chunk is not text.split("\n")[-1]:
                    lx, cy = cx, cy + line_h
        sa = para.space_after.pt if para.space_after is not None else 0
        cy += line_h + int(sa * DPI / 72)
    used = cy - y
    if used > h + 4:
        overflows.append(f"{label}: text needs {used / DPI:.2f}in, box {h / DPI:.2f}in")
    return used


for idx, slide in enumerate(prs.slides, 1):
    img = Image.new("RGB", (W, H), "#" + str(slide.background.fill.fore_color.rgb))
    draw = ImageDraw.Draw(img)
    for shp in slide.shapes:
        x, y, w, h = px(shp.left), px(shp.top), px(shp.width), px(shp.height)
        label = f"slide {idx} '{shp.name}'"
        if x < 0 or y < 0 or x + w > W + 1 or y + h > H + 1:
            overflows.append(f"{label}: outside slide bounds")
        if shp.shape_type == MSO_SHAPE_TYPE.PICTURE:
            pic = Image.open(io.BytesIO(shp.image.blob)).convert("RGB").resize((w, h), Image.LANCZOS)
            img.paste(pic, (x, y))
            continue
        if shp.has_text_frame and shp.shape_type == MSO_SHAPE_TYPE.TEXT_BOX:
            draw_text_frame(draw, shp.text_frame, x, y, w, h, label)
            continue
        if shp.has_table:
            tbl = shp.table
            cy = y
            for r_i, row in enumerate(tbl.rows):
                widths = [px(c.width) for c in tbl.columns]
                needed = px(row.height)
                cell_imgs = []
                for c_i, cell in enumerate(row.cells):
                    tmp = Image.new("RGB", (widths[c_i], H), rgb(cell.fill) or "white")
                    used = draw_text_frame(ImageDraw.Draw(tmp), cell.text_frame, 0, 0, widths[c_i], H, label)
                    needed = max(needed, used + px(cell.text_frame.margin_bottom))
                    cell_imgs.append(tmp)
                cx = x
                for c_i, tmp in enumerate(cell_imgs):
                    img.paste(tmp.crop((0, 0, widths[c_i], needed)), (cx, cy))
                    draw.rectangle([cx, cy, cx + widths[c_i], cy + needed], outline="#CBD5E1")
                    cx += widths[c_i]
                cy += needed
            if cy > y + h + 4:
                overflows.append(f"{label}: table grows to {(cy - y) / DPI:.2f}in (frame {h / DPI:.2f}in), bottom at {cy / DPI:.2f}in")
            continue
        fill = rgb(shp.fill) if hasattr(shp, "fill") else None
        outline = None
        try:
            if shp.line.fill.type == 1:
                outline = "#" + str(shp.line.color.rgb)
        except Exception:
            pass
        if fill or outline:
            draw.rectangle([x, y, x + w, y + h], fill=fill, outline=outline)
    img.save(OUT / f"slide-{idx:02d}.png")

print("\n".join(overflows) if overflows else "no overflow detected")
sys.exit(0)
