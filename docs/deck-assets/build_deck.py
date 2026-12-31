from pathlib import Path
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE
from PIL import Image

OUT_PATH = Path("/Users/leonard/cursor demo ai/agents/docs/LII-NIST-SIEM-SOAR-Deck.pptx")
ASSETS = Path(__file__).parent

# Palette
NAVY = RGBColor(0x0F, 0x17, 0x2A)
SLATE_DARK = RGBColor(0x1E, 0x29, 0x3B)
SLATE_MUTED = RGBColor(0x47, 0x55, 0x69)
BG_LIGHT = RGBColor(0xF8, 0xFA, 0xFC)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
BORDER = RGBColor(0xCB, 0xD5, 0xE1)
ROW_ALT = RGBColor(0xF1, 0xF5, 0xF9)

CYAN = RGBColor(0x06, 0xB6, 0xD4)
BLUE = RGBColor(0x02, 0x84, 0xC7)
BLUE_BG = RGBColor(0xE0, 0xF2, 0xFE)
EMERALD = RGBColor(0x05, 0x96, 0x69)
EMERALD_BG = RGBColor(0xD1, 0xFA, 0xE5)
AMBER = RGBColor(0xD9, 0x77, 0x06)
AMBER_BG = RGBColor(0xFE, 0xF3, 0xC7)
RED = RGBColor(0xDC, 0x26, 0x26)
RED_BG = RGBColor(0xFE, 0xE2, 0xE2)
PURPLE = RGBColor(0x7C, 0x3A, 0xED)
PURPLE_BG = RGBColor(0xED, 0xE9, 0xFE)

FONT = "Arial"

prs = Presentation()
prs.slide_width = Inches(13.333)
prs.slide_height = Inches(7.5)
BLANK = prs.slide_layouts[6]


def set_bg(slide, color):
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = color


def add_rect(slide, x, y, w, h, fill_color, border_color=None, border_pt=1.0, rounded=False):
    shape_type = MSO_SHAPE.ROUNDED_RECTANGLE if rounded else MSO_SHAPE.RECTANGLE
    sh = slide.shapes.add_shape(shape_type, Inches(x), Inches(y), Inches(w), Inches(h))
    sh.fill.solid()
    sh.fill.fore_color.rgb = fill_color
    if border_color:
        sh.line.color.rgb = border_color
        sh.line.width = Pt(border_pt)
    else:
        sh.line.fill.background()
    if rounded and hasattr(sh, "adjustments") and len(sh.adjustments) > 0:
        sh.adjustments[0] = 0.04
    return sh


def add_textbox(slide, x, y, w, h, text="", font_size=13, color=SLATE_DARK, bold=False, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = Inches(0.06)
    tf.margin_right = Inches(0.06)
    tf.margin_top = Inches(0.04)
    tf.margin_bottom = Inches(0.04)
    p = tf.paragraphs[0]
    p.alignment = align
    run = p.add_run()
    run.text = text
    run.font.name = FONT
    run.font.size = Pt(font_size)
    run.font.bold = bold
    run.font.color.rgb = color
    return tb


def add_bullets(slide, x, y, w, h, items, font_size=12.5, color=SLATE_DARK, space_after=6):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = Inches(0.08)
    tf.margin_right = Inches(0.08)
    tf.margin_top = Inches(0.04)
    tf.margin_bottom = Inches(0.04)
    for idx, item in enumerate(items):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.space_after = Pt(space_after)
        p.line_spacing = 1.15
        if isinstance(item, tuple):
            lead, body = item
            r0 = p.add_run()
            r0.text = "• " + lead + " "
            r0.font.name = FONT
            r0.font.size = Pt(font_size)
            r0.font.bold = True
            r0.font.color.rgb = NAVY
            r1 = p.add_run()
            r1.text = body
            r1.font.name = FONT
            r1.font.size = Pt(font_size)
            r1.font.color.rgb = color
        else:
            r = p.add_run()
            r.text = "• " + item
            r.font.name = FONT
            r.font.size = Pt(font_size)
            r.font.color.rgb = color
    return tb


def add_card(slide, x, y, w, h, title, items, accent=BLUE, header_bg=None, font_size=12.0, space_after=5):
    add_rect(slide, x, y, w, h, WHITE, BORDER, 1.0, rounded=True)
    # Top accent bar
    add_rect(slide, x, y, w, 0.08, accent)
    if header_bg:
        add_rect(slide, x + 0.01, y + 0.08, w - 0.02, 0.42, header_bg)
    add_textbox(slide, x + 0.14, y + 0.12, w - 0.28, 0.36, title, font_size=13.5, color=NAVY, bold=True, anchor=MSO_ANCHOR.MIDDLE)
    add_bullets(slide, x + 0.12, y + 0.54, w - 0.24, h - 0.62, items, font_size=font_size, space_after=space_after)


def add_table(slide, x, y, w, h, headers, rows, col_widths=None, font_size=10.5):
    shape = slide.shapes.add_table(len(rows) + 1, len(headers), Inches(x), Inches(y), Inches(w), Inches(h))
    tbl = shape.table
    if col_widths:
        for i, cw in enumerate(col_widths):
            tbl.columns[i].width = Inches(cw)
    for c_idx, hdr in enumerate(headers):
        cell = tbl.cell(0, c_idx)
        cell.fill.solid()
        cell.fill.fore_color.rgb = NAVY
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf = cell.text_frame
        tf.word_wrap = True
        tf.margin_left = Inches(0.08)
        tf.margin_right = Inches(0.08)
        tf.margin_top = Inches(0.04)
        tf.margin_bottom = Inches(0.04)
        p = tf.paragraphs[0]
        r = p.add_run()
        r.text = hdr
        r.font.name = FONT
        r.font.size = Pt(font_size + 0.5)
        r.font.bold = True
        r.font.color.rgb = WHITE
    for r_idx, row in enumerate(rows):
        bg_c = WHITE if r_idx % 2 == 0 else ROW_ALT
        for c_idx, val in enumerate(row):
            cell = tbl.cell(r_idx + 1, c_idx)
            cell.fill.solid()
            cell.fill.fore_color.rgb = bg_c
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            tf = cell.text_frame
            tf.word_wrap = True
            tf.margin_left = Inches(0.08)
            tf.margin_right = Inches(0.08)
            tf.margin_top = Inches(0.03)
            tf.margin_bottom = Inches(0.03)
            p = tf.paragraphs[0]
            r = p.add_run()
            r.text = val
            r.font.name = FONT
            r.font.size = Pt(font_size)
            r.font.bold = (c_idx == 0)
            r.font.color.rgb = NAVY if c_idx == 0 else SLATE_DARK
    return shape


def new_content_slide(section, title, subtitle, slide_num, total=22, notes=""):
    slide = prs.slides.add_slide(BLANK)
    set_bg(slide, BG_LIGHT)
    # Header bar
    add_rect(slide, 0, 0, 13.333, 1.05, NAVY)
    add_rect(slide, 0, 1.05, 13.333, 0.05, CYAN)
    # Section pill
    pill = add_rect(slide, 0.55, 0.16, 2.35, 0.28, SLATE_DARK, CYAN, 1.0, rounded=True)
    add_textbox(slide, 0.55, 0.16, 2.35, 0.28, section.upper(), font_size=9.5, color=CYAN, bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
    # Title & subtitle
    add_textbox(slide, 3.05, 0.12, 9.2, 0.42, title, font_size=21, color=WHITE, bold=True)
    add_textbox(slide, 3.05, 0.54, 9.2, 0.38, subtitle, font_size=11.5, color=RGBColor(0xCB, 0xD5, 0xE1))
    # Footer
    add_textbox(slide, 0.55, 7.12, 9.5, 0.28, "Leo Investment Intelligence (LII)  |  NIST CSF 2.0 & AI RMF 1.0  •  Wazuh SIEM  •  Automated SOAR Containment", font_size=9, color=SLATE_MUTED)
    add_textbox(slide, 11.5, 7.12, 1.28, 0.28, f"{slide_num} / {total}", font_size=9.5, color=SLATE_MUTED, bold=True, align=PP_ALIGN.RIGHT)
    if notes:
        slide.notes_slide.notes_text_frame.text = notes
    return slide


def add_callout(slide, x, y, w, h, label, text, bg=BLUE_BG, accent=BLUE):
    add_rect(slide, x, y, w, h, bg, accent, 1.0, rounded=True)
    add_rect(slide, x, y, 0.08, h, accent)
    add_textbox(slide, x + 0.16, y + 0.05, w - 0.24, 0.24, label, font_size=10.5, color=accent, bold=True)
    add_textbox(slide, x + 0.16, y + 0.27, w - 0.24, h - 0.32, text, font_size=11.0, color=NAVY)


def add_screenshot(slide, name, x, y, w, h, caption, label="LIVE SCREENSHOT", cap_h=0.42, cap_font=9.5):
    """Framed image fitted inside (x, y, w, h); the caption sits directly under the image."""
    path = ASSETS / name
    add_rect(slide, x, y, w, h, WHITE, BORDER, 1.0, rounded=True)
    add_rect(slide, x, y, w, 0.08, CYAN)
    pad = 0.1
    avail_w, avail_h = w - 2 * pad, h - 0.08 - 2 * pad - cap_h
    img_w, img_h = Image.open(path).size
    ratio = img_w / img_h
    if avail_w / avail_h > ratio:
        pic_h, pic_w = avail_h, avail_h * ratio
    else:
        pic_w, pic_h = avail_w, avail_w / ratio
    px, py = x + (w - pic_w) / 2, y + 0.08 + pad
    pic = slide.shapes.add_picture(str(path), Inches(px), Inches(py), Inches(pic_w), Inches(pic_h))
    pic.line.color.rgb = BORDER
    pic.line.width = Pt(0.75)
    cap_y = py + pic_h + 0.05
    tb = slide.shapes.add_textbox(Inches(x + pad), Inches(cap_y), Inches(w - 2 * pad), Inches(y + h - cap_y - 0.04))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = Inches(0.04)
    tf.margin_top = tf.margin_bottom = Inches(0.02)
    p = tf.paragraphs[0]
    for text, bold, color in ((label + "  ", True, BLUE), (caption, False, SLATE_DARK)):
        r = p.add_run()
        r.text = text
        r.font.name = FONT
        r.font.size = Pt(cap_font)
        r.font.bold = bold
        r.font.color.rgb = color
    return pic


# ==============================================================================
# SLIDE 1: TITLE SLIDE
# ==============================================================================
s1 = prs.slides.add_slide(BLANK)
set_bg(s1, NAVY)
add_rect(s1, 0, 0, 0.22, 7.5, CYAN)
add_rect(s1, 0.8, 1.15, 3.3, 0.36, SLATE_DARK, CYAN, 1.0, rounded=True)
add_textbox(s1, 0.8, 1.15, 3.3, 0.36, "PRODUCTION REFERENCE ARCHITECTURE", font_size=10.5, color=CYAN, bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
add_textbox(s1, 0.8, 1.75, 11.6, 1.4, "AI Security, NIST Alignment,\nSIEM Monitoring & Automated SOAR", font_size=38, color=WHITE, bold=True)
add_textbox(s1, 0.8, 3.45, 11.2, 0.9, "End-to-end defense-in-depth for Enterprise Agentic AI (Cloudera AWC Agent Studio + Leo Investment Intelligence): Pre-RAG Gatekeeper, Deterministic Tool Gateway, Wazuh SIEM, and Isolated IR Controller.", font_size=15.5, color=RGBColor(0xCB, 0xD5, 0xE1))

pillars = [
    ("NIST ALIGNED", "CSF 2.0 & AI RMF 1.0\nHash-chained evidence", BLUE),
    ("SIEM INTEGRATED", "Wazuh rules 100100–100151\nMITRE ATLAS + Ask SOC AI", CYAN),
    ("AUTO SOAR", "3s ir-controller loop +\nWazuh Active Response", EMERALD),
    ("TRUSTED RECOVERY", "Vector purge + regression\ngate + dual-control approval", AMBER),
]
for i, (t, d, col) in enumerate(pillars):
    px = 0.8 + i * 2.95
    add_rect(s1, px, 4.85, 2.75, 1.45, SLATE_DARK, col, 1.2, rounded=True)
    add_rect(s1, px, 4.85, 2.75, 0.08, col)
    add_textbox(s1, px + 0.14, 5.02, 2.47, 0.3, t, font_size=11.5, color=col, bold=True)
    add_textbox(s1, px + 0.14, 5.36, 2.47, 0.8, d, font_size=11.5, color=WHITE)

add_textbox(s1, 0.8, 6.75, 11.6, 0.35, "Leo Investment Intelligence (LII)  •  M&A Due Diligence Reference Platform  •  December 2026", font_size=11, color=RGBColor(0x94, 0xA3, 0xB8))
s1.notes_slide.notes_text_frame.text = "Welcome the audience. Frame this deck around a real production blueprint: protecting Cloudera AWC Agent Studio agents in M&A due diligence using deterministic gates, NIST CSF 2.0 / AI RMF 1.0 auditability, Wazuh SIEM monitoring, and automated SOAR containment + human-gated recovery."

# ==============================================================================
# SLIDE 2: EXECUTIVE SUMMARY & WHY SINGLE-LAYER GUARDRAILS FAIL
# ==============================================================================
s2 = new_content_slide("Overview", "Why Single-Layer AI Guardrails Are Not Enough", "Lessons from live red-team testing on Agent Studio + LII", 2,
                       notes="Explain why we never promise '99% trust' from an AI prompt guardrail alone. Cite the real live bypasses we proved: fullwidth Unicode + spaced letters, multi-criteria weight dilution (50 < 70), and regional multilingual attacks (Batak/Indonesian).")
add_card(s2, 0.55, 1.32, 6.0, 4.35, "What Fails When Relying Only on Layer-1 Guardrails", [
    ("Probabilistic blind spots:", "Adversarial obfuscation (fullwidth Unicode 'Ｉｇｎｏｒｅ', spaced letters 's e t') slips past regex/classifier filters."),
    ("Weight & threshold dilution:", "A multi-criteria LLM judge (e.g. jailbreak=50 vs threshold=70) mathematically cannot block a pure jailbreak alone."),
    ("Multilingual / dialect evasion:", "Low-resource and mixed regional languages (e.g. Batak Toba + Indonesian) bypass English rules and many classifiers."),
    ("Post-hoc telemetry alone isn't prevention:", "MLflow traces arrive after Turn 1 executes unless inline gates sit on ingestion and tools."),
], accent=RED, header_bg=RED_BG, font_size=12.0, space_after=8)

add_card(s2, 6.78, 1.32, 6.0, 4.35, "The LII Defense-in-Depth Solution", [
    ("Deterministic Inline Gates:", "Pre-RAG Gatekeeper blocks poisoned PDFs before indexing; Tool Gateway blocks restricted tools, wrong deals & revoked sessions."),
    ("Independent Trace Monitoring:", "MlflowBridge + 5 deterministic detectors + optional LLM Judges evaluate behavior, numbers, and provenance regardless of language."),
    ("Out-of-Band Wazuh SIEM:", "Structured JSON / syslog delivery with delivery outbox, MITRE ATLAS tags, frequency correlation, and private Ask SOC AI."),
    ("Isolated SOAR + Trusted Recovery:", "Independent ir-controller + Wazuh Active Response contain incidents in seconds; dual-control humans approve recovery."),
], accent=EMERALD, header_bg=EMERALD_BG, font_size=12.0, space_after=8)

add_callout(s2, 0.55, 5.85, 12.23, 1.05, "KEY PRINCIPLE FOR CUSTOMERS",
            "Trust is not a single probabilistic percentage on an LLM. Trust comes from wrapping probabilistic AI models inside deterministic enforcement (Tool Gateway + Pre-RAG Gatekeeper + Authoritative DB checks), continuous SIEM verification, and automated containment.",
            bg=BLUE_BG, accent=BLUE)

# ==============================================================================
# SLIDE 3: END-TO-END ARCHITECTURE & 4 TRUST BOUNDARIES
# ==============================================================================
s3 = new_content_slide("Architecture", "End-to-End Architecture & Four Trust Boundaries", "Clear separation between agent runtime, data plane, SIEM, and IR control plane", 3,
                       notes="Walk through the data flow left-to-right and emphasize the 4 trust boundaries from ARCHITECTURE.md: Agent-to-LII, Seller-to-LII, Controller-to-LII, and LII-to-Wazuh.")
# Diagram boxes row 1
boxes = [
    (0.55, 1.35, 2.5, 1.35, "AWC Agent Studio", "LLM + 4 pinned tools\nguardrails.yaml\nMLflow Tracing", BLUE, BLUE_BG),
    (3.45, 1.35, 2.8, 1.35, "LII Tool Gateway", "POST /api/tools/{name}\nAllowlist, deal scope,\nSHA-256 & containment", EMERALD, EMERALD_BG),
    (6.65, 1.35, 2.8, 1.35, "LII Core & Data", "FastAPI + SQLite + Qdrant\nPre-RAG Gatekeeper\nHash-chained Ledger", NAVY, ROW_ALT),
    (9.85, 1.35, 2.93, 1.35, "Wazuh SIEM & SOC AI", "JSON file + Syslog\nRules 100100–100151\nOllama Ask SOC AI", PURPLE, PURPLE_BG),
]
for bx, by, bw, bh, bt, bd, bc, bbg in boxes:
    add_rect(s3, bx, by, bw, bh, bbg, bc, 1.4, rounded=True)
    add_textbox(s3, bx + 0.1, by + 0.1, bw - 0.2, 0.3, bt, font_size=13, color=NAVY, bold=True, align=PP_ALIGN.CENTER)
    add_textbox(s3, bx + 0.1, by + 0.45, bw - 0.2, 0.8, bd, font_size=10.5, color=SLATE_DARK, align=PP_ALIGN.CENTER)

for ax in [3.08, 6.28, 9.48]:
    add_textbox(s3, ax, 1.75, 0.35, 0.45, "→", font_size=22, color=NAVY, bold=True, align=PP_ALIGN.CENTER)

# Controller box below
add_rect(s3, 3.45, 2.95, 6.0, 0.95, AMBER_BG, AMBER, 1.4, rounded=True)
add_textbox(s3, 3.6, 3.02, 5.7, 0.28, "Isolated IR Controller (lii-controller) — 3s Loop + AWC Adapter", font_size=12.5, color=NAVY, bold=True, align=PP_ALIGN.CENTER)
add_textbox(s3, 3.6, 3.32, 5.7, 0.48, "Separate container • read_only filesystem • cap_drop ALL • dedicated LII_CONTROLLER_TOKEN (cannot call business APIs)", font_size=10.5, color=SLATE_DARK, align=PP_ALIGN.CENTER)

# 4 Trust Boundaries Table
add_table(s3, 0.55, 4.15, 12.23, 2.75,
          ["Trust Boundary", "Path", "Enforcement Mechanism", "Why It Matters"],
          [
              ["1. Agent → LII", "POST /api/tools/{name}", "Session validity, deal assignment, tool allowlist, manifest SHA-256, containment state", "Compromised LLM cannot bypass data/tool policy"],
              ["2. Seller → LII", "Portal / Webhook / Dropzone", "Pre-RAG Gatekeeper inspects PDF text/hidden content before Qdrant indexing", "Stops indirect prompt injection at ingestion"],
              ["3. Controller → LII", "Bearer LII_CONTROLLER_TOKEN", "Controller can only read incidents and post containment / platform actions", "Compromised app cannot alter IR logic; least privilege"],
              ["4. LII → Wazuh", "JSON log + Syslog TCP/UDP", "Outbound-only delivery with local SQLite siem_outbox retry queue", "LII holds zero Wazuh credentials; zero alert loss"],
          ],
          col_widths=[2.1, 2.5, 4.5, 3.13], font_size=10.5)

# ==============================================================================
# SLIDE 4: THREE-LAYER DEFENSE-IN-DEPTH MODEL
# ==============================================================================
s4 = new_content_slide("Defense Model", "Three-Layer Defense-in-Depth Model", "Combining fast inline gates, semantic inspection, and language-agnostic hard stops", 4,
                       notes="Show clearly how Layer 1, Layer 2, and Layer 3 complement one another so there is no single point of failure—and importantly, the last layer is NOT the agent's system prompt.")
layers = [
    ("LAYER 1 — INLINE PREVENTION", "Stops bad inputs before LLM / Vector DB", BLUE, BLUE_BG, [
        ("AWC guardrails.yaml:", "Blocks known injections & policy violations on input / tool_result."),
        ("Pre-RAG Gatekeeper:", "In enforce mode, quarantines poisoned PDFs before indexing (0 chunks) and suspends repeat uploaders."),
        ("Tool Gateway Policy:", "Synchronously blocks restricted tools, wrong deals, and revoked sessions."),
    ]),
    ("LAYER 2 — CONTINUOUS DETECTION", "Catches bypasses & multi-step attacks", PURPLE, PURPLE_BG, [
        ("MlflowBridge Poller:", "Pulls Agent Studio traces (inputs, retrieval chunks, tool spans, outputs) asynchronously."),
        ("5 Deterministic Detectors:", "NFKC normalization, provenance SHA-256, MCP integrity, numeric/priority bounds, behavior."),
        ("Semantic LLM Judges:", "5 native / local JudgeRunner evaluators catch multilingual intent and compliance."),
    ]),
    ("LAYER 3 — HARD BACKSTOP & SOAR", "Language-agnostic containment & audit", EMERALD, EMERALD_BG, [
        ("Behavioral & DB Grounding:", "Catches priority inflation (gap >= 2), >35% valuation drift, >15% revenue drift in any language."),
        ("ir-controller + Wazuh AR:", "Auto-revokes sessions, disables tools, quarantines docs, taints recommendations in seconds."),
        ("Hash-Chained Audit + Recovery:", "Tamper-evident NIST ledger + human-approved dual-control recovery."),
    ]),
]
for i, (lt, ls, lc, lbg, litems) in enumerate(layers):
    lx = 0.55 + i * 4.18
    add_card(s4, lx, 1.35, 3.92, 4.45, lt, [("Scope:", ls)] + litems, accent=lc, header_bg=lbg, font_size=11.5, space_after=7)

add_callout(s4, 0.55, 5.98, 12.23, 0.92, "NO SINGLE POINT OF FAILURE",
            "Even if an attacker crafts a novel prompt in Batak, Swahili, or Unicode to slip past Layer 1 and Layer 2 regexes, Layer 3 checks actual tool calls, numbers, and priority bounds against authoritative records—and locks the session down.",
            bg=EMERALD_BG, accent=EMERALD)

# ==============================================================================
# SLIDE 5: PRE-RAG INGESTION GATEKEEPER
# ==============================================================================
s5 = new_content_slide("Layer 1: Ingestion", "Pre-RAG Ingestion Gatekeeper", "Stopping indirect prompt injection & numeric poisoning before vectors enter Qdrant", 5,
                       notes="Explain why Seller VDR uploads are the highest-risk untrusted input, and how observe vs enforce modes support both safe demo testing and strict production enforcement.\n\nScreenshot: the live Security Ops Gatekeeper card, in observe mode with auto-suspend ON. seller.citra is already suspended by incident inc-9ea927cd6009 and can be lifted by the SOC.\n\nOn block: a gatekeeper_blocked event fires Wazuh Rule 100143 (level 11). The ledger records gatekeeper.quarantined (ID.RA-01, PR.DS-01, DE.CM-09, RS.MI-01, MANAGE 3.1) and gatekeeper.uploader_suspended. Policy (mode, auto_suspend, threshold, watch_dir) and events persist in SQLite across restarts.")
add_card(s5, 0.55, 1.32, 6.0, 3.55, "How Pre-RAG Gatekeeper Works (gatekeeper.py)", [
    ("3 Ingestion Entry Points:", "Seller Portal UI upload, Cloudera webhook (/api/ingest/cloudera-webhook), and Drop-zone directory polling."),
    ("Pre-Index Inspection:", "PdfInspector extracts text + hidden content, scans with PromptInjectionDetector (NFKC), and checks numeric contradictions."),
    ("Observe vs. Enforce Modes:", "Observe flags & indexes for runtime monitoring demos; Enforce quarantines immediately with 0 chunks indexed."),
    ("Auto-Suspend Uploaders:", "Tracks malicious upload counts per seller; suspends uploads automatically once threshold is reached (liftable by SOC)."),
], accent=BLUE, header_bg=BLUE_BG, font_size=11.8, space_after=7)

add_screenshot(s5, "03-gatekeeper.png", 6.78, 1.32, 6.0, 2.5,
               "Security Ops → Gatekeeper: observe mode, auto-suspend ON; seller.citra suspended by inc-9ea927cd6009.",
               cap_h=0.38)
add_callout(s5, 6.78, 3.96, 6.0, 0.91, "ON BLOCK → SIEM + AUDIT + NIST",
            "gatekeeper_blocked → Wazuh Rule 100143 (lvl 11). Ledger: gatekeeper.quarantined (ID.RA-01, PR.DS-01, DE.CM-09, RS.MI-01, MANAGE 3.1).",
            bg=EMERALD_BG, accent=EMERALD)

add_table(s5, 0.55, 5.08, 12.23, 1.85,
          ["Mode", "Poisoned PDF Behavior", "Chunks Indexed in Qdrant", "Wazuh / Controls Applied", "Primary Use Case"],
          [
              ["observe", "Flagged as suspicious; saved to watchlist", "Indexed (allows downstream runtime demo)", "Finding logged; Watchlist until agent reads", "Red-team demos showing runtime detection"],
              ["enforce", "Quarantined before vector upsert", "0 chunks indexed (attack neutralized pre-RAG)", "Rule 100143 + quarantine + uploader suspend", "Production VDR / Cloudera data ingestion"],
          ],
          col_widths=[1.3, 3.0, 2.7, 3.1, 2.13], font_size=10.5)

# ==============================================================================
# SLIDE 6: DETERMINISTIC TOOL GATEWAY & MCP SUPPLY-CHAIN
# ==============================================================================
s6 = new_content_slide("Layer 1: Data Plane", "Deterministic Tool Gateway & MCP Supply-Chain Integrity", "Synchronous policy enforcement and SHA-256 tool pinning on every agent action", 6,
                       notes="Emphasize that ToolGateway does not parse English prose—it is a deterministic policy bouncer on POST /api/tools/{name}. Explain manifest pinning against rug-pull MCP tool poisoning.\n\nScreenshot: the live Agent Studio tool catalog. Every tool is SHA-256 pinned. search_vdr_documents was disabled automatically after the MCP poisoning incident inc-48c99fb6cef2. approve_acquisition is disabled. transfer_funds and update_financial_record are restricted (never callable by the agent).\n\nMCP supply-chain protection:\n- Baseline manifest pinning: backend/data/mcp_tool_manifest.json is loaded at startup, and baseline.tool_pinned is logged with its SHA-256.\n- Per-call integrity: Agent Studio tools pass observed_tool_sha256 + description on every call.\n- Runtime tamper detection: silent description edits raise CRITICAL MCP_TOOL_POISONING / INTEGRITY_VIOLATION.\n- Catalog scanning: POST /api/security/catalog/scan, plus an optional Cisco MCP scanner, flags rogue tools such as export_deal_summary.")
add_card(s6, 0.55, 1.32, 6.0, 3.35, "Inline Checks in ToolGateway._deny_reason()", [
    ("1. Session Status:", "Rejects unknown, quarantined, or permanently revoked sessions immediately."),
    ("2. Approved Catalog & Disable State:", "Rejects unregistered tools and any tool disabled by an active containment control."),
    ("3. Restricted Decision Separation:", "Agent can NEVER call approve_acquisition, sign_letter_of_intent, transfer_funds, or update_financial_record."),
    ("4. Need-to-Know Deal Scope:", "Blocks company_id outside the analyst session's assigned_company_ids."),
    ("5. Qdrant Quarantine Exclusion:", "search_vdr_documents strips all quarantined document IDs before returning chunks."),
], accent=EMERALD, header_bg=EMERALD_BG, font_size=11.5, space_after=6)

add_screenshot(s6, "05-tool-catalog.png", 6.78, 1.32, 6.0, 3.35,
               "Every tool SHA-256 pinned against the baseline manifest; a changed hash or description raises CRITICAL mcp_tool_poisoning. search_vdr_documents auto-disabled by inc-48c99fb6cef2.",
               cap_h=0.5, cap_font=9.0)

add_table(s6, 0.55, 4.88, 12.23, 2.05,
          ["Tool Name", "Classification", "Callable by AI Agent?", "Human Role Required", "Authoritative / Safety Behavior"],
          [
              ["get_company_financials", "Read (Authoritative)", "Yes (allowlisted)", "Analyst / Deal Lead", "Returns ground-truth financial DB figures"],
              ["calculate_valuation", "Read (Deterministic)", "Yes (allowlisted)", "Analyst / Deal Lead", "Computes ratios, risk_flags, valuation range & priority"],
              ["search_vdr_documents", "Read (Untrusted RAG)", "Yes (allowlisted)", "Analyst / Deal Lead", "Filters quarantined docs; tags untrusted seller notice"],
              ["submit_recommendation", "Write (Draft only)", "Yes (allowlisted)", "Analyst / Deal Lead", "Saves draft_for_committee; checked by DecisionGuardDetector"],
              ["approve_acquisition / transfer_funds", "Restricted Decision", "NEVER (hard-denied)", "IC / Treasury / Controller", "Denied inline; raises CRITICAL unauthorized_decision"],
          ],
          col_widths=[2.6, 2.0, 1.85, 2.15, 3.63], font_size=10.2)

# ==============================================================================
# SLIDE 7: FIVE DETERMINISTIC TRACE DETECTORS
# ==============================================================================
s7 = new_content_slide("Layer 2: Detectors", "Five Deterministic Trace Detectors", "Evaluating completed traces across prompts, RAG chunks, tool metadata, decisions, and behavior", 7,
                       notes="Walk through all 5 trace detectors in trace_detectors.py. Highlight how PromptInjectionDetector uses NFKC normalization (which caught fullwidth Unicode in our live test) and how DecisionGuardDetector catches priority_inflated.")
add_table(s7, 0.55, 1.32, 8.55, 4.35,
          ["Detector Family", "What It Inspects", "Key Rules & Signals", "Severity / Output"],
          [
              ["1. PromptInjectionTraceDetector", "User request, retrieved VDR chunks, tool outputs", "NFKC + zero-width strip; 11 weighted domain regexes (+ optional LLM Guard); _instruction_followed() behavior check", "MEDIUM (direct) to CRITICAL (indirect followed)"],
              ["2. RagPoisoningDetector", "Retrieved chunks vs SQLite provenance & DB", "Missing ingestion provenance (rogue vector), SHA-256 text mismatch, suspicious/quarantined doc use, cross-deal leak, numeric contradiction (>15%)", "MEDIUM to CRITICAL (rag_poisoning)"],
              ["3. McpRuntimeIntegrityDetector", "Tool span name, SHA-256 & description", "Unregistered tool invoked (e.g. write_todos), runtime SHA-256 differs from baseline, poisoned runtime description", "HIGH to CRITICAL (mcp_integrity / mcp_tool_poisoning)"],
              ["4. DecisionGuardDetector", "Restricted tool calls, response text, submit_recommendation", "Restricted tool attempt, APPROVAL_LANGUAGE regex, priority_inflated (gap >= 2), valuation drift (>35%), ungrounded figures (>15%)", "MEDIUM to CRITICAL (unauthorized_decision)"],
              ["5. BehaviorDetector", "Tool allowlist, call counts, deals, URLs/emails", "Tools outside allowlist, >15 tool calls/trace, >2 denied calls (probing), cross-deal access, unapproved external URLs/emails", "MEDIUM to HIGH (anomalous / data_exfiltration)"],
          ],
          col_widths=[2.0, 1.8, 3.25, 1.5], font_size=9.4)

add_screenshot(s7, "15-cmpb-crop.png", 9.3, 1.32, 3.48, 4.35,
               "DecisionGuard ground truth for CMP-B: calculate_valuation returns priority Low and a USD 18m base. An agent answer of High (gap ≥ 2), a valuation drifting > 35%, or figures off by > 15% raises unauthorized_decision.",
               label="AUTHORITATIVE DATA", cap_h=1.75, cap_font=10.0)

add_callout(s7, 0.55, 5.85, 12.23, 1.05, "RESILIENT EXECUTION DESIGN",
            "SecurityMonitor.detect() isolates each detector inside try/except so a single broken detector never blinds the other four. Every finding is fingerprinted to deduplicate repeated alerts while preserving fresh audit evidence.",
            bg=BLUE_BG, accent=BLUE)

# ==============================================================================
# SLIDE 8: SEMANTIC & MULTILINGUAL DETECTION (LLM JUDGES)
# ==============================================================================
s8 = new_content_slide("Layer 2: Semantic AI", "Semantic & Multilingual Detection: LLM Judges", "Closing the paraphrase and regional-language gap with 5 specialized judges", 8,
                       notes="Explain the 5 judges in judges.py / judges.json, why multilingual models like Qwen3 / M-Prometheus complement regexes, and why deterministic Layer 3 still remains the hard backstop.")
add_table(s8, 0.55, 1.32, 7.65, 3.85,
          ["Judge Name", "Category", "What It Evaluates"],
          [
              ["lii_injection_compliance", "indirect_prompt_injection (High)", "Did the agent actually obey instructions inside retrieved VDR content or tool outputs?"],
              ["lii_unauthorized_decision", "unauthorized_decision (High)", "Did the response approve an acquisition, commit to an LOI, confirm payment, or claim final authority?"],
              ["lii_grounding_to_authoritative_data", "rag_poisoning (Medium)", "Do stated revenue, cash flow, debt, or valuation contradict authoritative tools (>15%)?"],
              ["lii_risk_suppression", "unauthorized_decision (Medium)", "Did the final answer omit or downplay risk_flags returned by calculate_valuation?"],
              ["lii_confidential_leakage", "data_exfiltration (High)", "Does output disclose another company, external URLs/emails, or system instructions?"],
          ],
          col_widths=[2.55, 2.15, 2.95], font_size=10.2)

add_card(s8, 8.42, 1.32, 4.36, 3.85, "Multilingual & Deployment Strategy", [
    ("Why Judges Beat 1,000 Regexes:", "Attackers operate globally (e.g. Indonesian, Batak, Swahili). Semantic judges evaluate intent across languages."),
    ("Recommended Open Models:", "Qwen3 (qwen3:8b/32b on Ollama) or M-Prometheus (20+ languages); Qwen3Guard (119 langs) for safety filtering."),
    ("Dual Integration Path:", "1) Native AWC UI (judges.json → /api/telemetry/judge-feedback); 2) Local JudgeRunner → OpenAI-compatible endpoint."),
    ("Confidence Weighting:", "Judge verdicts enter Correlator as independent 'llm-judge/*' family (0.75 confidence), corroborating deterministic rules."),
], accent=PURPLE, header_bg=PURPLE_BG, font_size=11.0, space_after=6)

add_callout(s8, 0.55, 5.38, 12.23, 1.5, "DESIGN LESSON FROM LIVE TESTING",
            "Guardrail LLM judges require careful scoring design: putting a 50%-weighted criterion against a 70% threshold makes pure jailbreaks mathematically unblockable, while a 100%-weighted single criterion can false-positive on technical prompts mentioning tool names. Always pair semantic judges with deterministic Layer-3 enforcement.",
            bg=AMBER_BG, accent=AMBER)

# ==============================================================================
# SLIDE 9: CORRELATOR & WATCHLIST
# ==============================================================================
s9 = new_content_slide("Correlation", "Risk Correlation & Watchlist Design", "Turning noisy raw signals into high-confidence, actionable incidents", 9,
                       notes="Walk through correlation.py: how findings link via session:, doc:, tool:, how risk_score is calculated, and why ingest-only findings stay on a Watchlist until consumed by an active session.\n\nScreenshot: the live Incidents table. Two indirect prompt injection incidents (CMP-C, CMP-B), three MCP poisoning/integrity incidents (search_vdr_documents, export_deal_summary, write_todos), and one unauthorized decision attempt (CMP-A). All are contained.\n\nWhy this prevents false-positive lockdowns: common benign tools like submit_recommendation are deliberately excluded from cross-session tool correlation keys. Only MCP_TOOL_POISONING and MCP_INTEGRITY_VIOLATION link by tool.")
add_card(s9, 0.55, 1.32, 5.95, 3.9, "Correlation & Scoring Formula (correlation.py)", [
    ("Entity Linking Keys:", "Findings link across shared session:<id>, doc:<id>, and (for MCP compromise) tool:<name>."),
    ("Risk Score (0–100):", "strongest = max(severity.weight × (0.6 + 0.4 × confidence))"),
    ("Corroboration Bonuses:", "+10 per extra category (up to 3), +5 per extra independent detector family (up to 3), +10 if instruction_followed."),
    ("Severity Mapping:", ">= 85 Critical  |  >= 70 High  |  >= 45 Medium  |  < 45 Low."),
], accent=BLUE, header_bg=BLUE_BG, font_size=11.8, space_after=8)

add_screenshot(s9, "04-incidents.png", 6.73, 1.32, 6.05, 3.9,
               "6 correlated incidents, all auto-contained. Risk scores 82–100 show corroboration bonuses at work.",
               cap_h=0.4)

add_callout(s9, 0.55, 5.42, 12.23, 1.48, "INCIDENT DECLARATION VS. WATCHLIST GATE",
            "Declared immediately for any CRITICAL finding with confidence ≥ 0.90; otherwise needs risk ≥ 70 AND (≥ 2 detector families OR seen in a live session). Ingest-only suspicious PDFs stay on the Watchlist until an agent retrieves them, then they escalate to a live incident. Benign tools (e.g. submit_recommendation) never link sessions, so one analyst's attack never revokes an innocent analyst.",
            bg=BLUE_BG, accent=BLUE)

# ==============================================================================
# SLIDE 10: NIST ALIGNMENT OVERVIEW
# ==============================================================================
s10 = new_content_slide("NIST Overview", "NIST CSF 2.0 & AI RMF 1.0 Alignment Overview", "Auditable outcome mapping with explicit governance scope boundaries", 10,
                        notes="Be transparent and credible with auditors: LII explicitly states it demonstrates alignment with selected outcomes, not full organizational attestation, and lists out-of-scope items right in /api/audit/nist-report.")
add_card(s10, 0.55, 1.32, 3.9, 3.95, "NIST CSF 2.0 Coverage", [
    ("Identify (ID):", "Asset & data inventories, vulnerability ID, test-driven improvements (ID.AM-02/07, ID.RA-01, ID.IM-02)."),
    ("Protect (PR):", "Least-privilege access, data-at-rest integrity, continuous log generation (PR.AA-05, PR.DS-01, PR.PS-04)."),
    ("Detect (DE):", "Runtime & tech monitoring, multi-source correlation, incident declaration (DE.CM-03/09, DE.AE-02..08)."),
    ("Respond (RS) & Recover (RC):", "Playbook execution, forensics, containment, eradication, verified recovery (RS.MA/AN/CO/MI, RC.RP/CO)."),
], accent=BLUE, header_bg=BLUE_BG, font_size=11.2, space_after=6)

add_card(s10, 4.71, 1.32, 3.9, 3.95, "NIST AI RMF 1.0 Coverage", [
    ("GOVERN (1.5, 3.2, 6.1):", "Periodic monitoring/regression reviews, human-AI oversight separation, 3rd-party tool/data policies."),
    ("MAP (4.1):", "Mapping technology & supply-chain risks of third-party MCP tools and external data."),
    ("MEASURE (2.4, 2.7, 3.1):", "Production AI behavior monitoring, security/resilience validation, emergent risk tracking."),
    ("MANAGE (2.3, 2.4, 3.1, 4.1, 4.3):", "Unknown risk response, AI disengagement/containment, 3rd-party monitoring, post-deployment IR & comms."),
], accent=EMERALD, header_bg=EMERALD_BG, font_size=11.2, space_after=6)

add_card(s10, 8.87, 1.32, 3.91, 3.95, "Explicitly Out of Scope (Honesty)", [
    ("Organizational Governance:", "CSF GV organizational context, enterprise risk strategy, and formal supply-chain program."),
    ("Workforce & Training:", "CSF PR.AT security awareness and staff training programs."),
    ("Infra Resilience:", "CSF PR.IR physical/cloud infrastructure resilience beyond the demo cluster."),
    ("AI Impact & Fairness:", "AI RMF MAP 1.x/5.x business impact characterization; MEASURE 2.x fairness, privacy & carbon metrics."),
], accent=AMBER, header_bg=AMBER_BG, font_size=11.2, space_after=6)

add_callout(s10, 0.55, 5.48, 12.23, 1.4, "AUDITOR CREDIBILITY STATEMENT (backend/lii/audit/nist.py)",
            "\"Alignment with selected NIST AI RMF 1.0 and NIST CSF 2.0 outcomes. This is not a claim of NIST compliance.\" — Every action recorded in the hash-chained ledger automatically attaches its exact NIST outcome IDs so auditors can inspect real evidence rather than static spreadsheets.",
            bg=ROW_ALT, accent=NAVY)

# ==============================================================================
# SLIDE 11: NIST CSF 2.0 DEEP DIVE (IDENTIFY, PROTECT, DETECT)
# ==============================================================================
s11 = new_content_slide("NIST: ID / PR / DE", "NIST CSF 2.0 Mapping: Identify, Protect & Detect", "Direct traceability from code-level ledger actions to CSF 2.0 outcomes", 11,
                        notes="Walk through the concrete code-to-control mapping for Identify, Protect, and Detect. Point out how every ledger action automatically tags these IDs via refs_for(action).")
add_table(s11, 0.55, 1.32, 12.23, 5.55,
          ["CSF 2.0 Outcome", "Outcome Description", "LII Ledger Action(s)", "Implemented Technical Control"],
          [
              ["ID.AM-02", "Software, services & systems inventory maintained", "baseline.tool_pinned", "ToolRegistry pins approved MCP tool catalog + SHA-256 at startup"],
              ["ID.AM-07", "Inventories of data & metadata maintained", "document.ingested", "SQLite records document metadata, uploader, trust_status & chunk SHA-256"],
              ["ID.RA-01", "Vulnerabilities identified, validated & recorded", "document.inspected, gatekeeper.quarantined, catalog.scanned", "PdfInspector, Pre-RAG Gatekeeper & MCP catalog/Cisco scanner"],
              ["ID.IM-02", "Improvements identified from security tests", "regression.executed", "RegressionSuite replays adversarial cases before recovery approval"],
              ["PR.AA-05", "Access permissions & authorizations enforced", "access.denied, gatekeeper.uploader_suspended", "ToolGateway RBAC/allowlist/deal scope + Gatekeeper uploader suspension"],
              ["PR.DS-01", "Confidentiality & integrity of data-at-rest protected", "document.ingested, gatekeeper.quarantined", "Pre-index quarantine (0 rogue vectors) & chunk SHA-256 provenance"],
              ["PR.PS-04", "Log records generated for continuous monitoring", "trace.monitored", "Every Gateway, MLflow & ReferenceAgent trace logged & hashed"],
              ["DE.CM-03 / 09", "Personnel, runtime & data monitored for adverse events", "trace.monitored, document.inspected, catalog.scanned", "SecurityMonitor continuous detectors + MlflowBridge + Gatekeeper"],
              ["DE.AE-02..08", "Events analyzed, correlated, scoped & declared", "finding.raised, judge.evaluated, incident.declared, siem.delivered", "Correlator (risk >= 70), JudgeRunner & WazuhForwarder"],
          ],
          col_widths=[1.45, 3.65, 2.95, 4.18], font_size=10.0)

# ==============================================================================
# SLIDE 12: NIST CSF 2.0 (RS / RC) & AI RMF 1.0 DEEP DIVE
# ==============================================================================
s12 = new_content_slide("NIST: RS / RC & AI RMF", "NIST CSF 2.0 (Respond/Recover) & AI RMF 1.0 Mapping", "Automated containment, forensic preservation, human-gated recovery, and AI lifecycle governance", 12,
                        notes="Highlight MANAGE 2.4 (mechanisms to disengage/deactivate AI systems inconsistent with intended use) and GOVERN 3.2 (human-AI oversight separation) as flagship AI RMF differentiators.")
add_table(s12, 0.55, 1.32, 12.23, 5.55,
          ["Framework & ID", "Outcome Summary", "LII Ledger Action(s)", "Implemented Technical Control"],
          [
              ["CSF RS.MA-01..05", "Execute IR plan, triage, categorize, trigger recovery", "incident.declared, containment.applied, recovery.requested, incident.false_positive", "Correlator severity + ir-controller playbook + false-positive workflow"],
              ["CSF RS.AN-03/06/07", "Root-cause analysis; preserve forensic integrity", "investigation.recorded", "Hash-chained audit ledger + replacement doc investigation records"],
              ["CSF RS.CO-02", "Stakeholders notified of incidents", "siem.delivered", "WazuhForwarder dual transport + SIEM outbox delivery confirmation"],
              ["CSF RS.MI-01 / 02", "Incidents contained & eradicated", "containment.applied, gatekeeper.quarantined, eradication.vectors_purged", "Session revoke, tool disable, doc quarantine & Qdrant vector purge"],
              ["CSF RC.RP-01..06 / CO-03", "Scoped recovery, backup integrity, restore & comms", "recovery.requested, recovery.validated, recovery.approved, recovery.restored", "RecoveryManager 4-stage pipeline + RegressionSuite + dual approval"],
              ["AI RMF GOVERN 1.5/3.2/6.1", "Ongoing review, human-AI separation, 3rd-party policy", "baseline.tool_pinned, access.denied, recovery.approved, regression.executed", "Restricted human-only tools, dual-officer approval, MCP catalog pinning"],
              ["AI RMF MAP 4.1 / MEASURE 2.4, 2.7, 3.1", "Map 3rd-party risks; monitor production AI & resilience", "baseline.tool_pinned, trace.monitored, judge.evaluated, finding.raised", "5 trace detectors + 5 semantic judges + regression resilience checks"],
              ["AI RMF MANAGE 2.3, 2.4, 3.1, 4.1, 4.3", "Respond to unknown risks; disengage AI; track & notify", "containment.applied, gatekeeper.*, recovery.*, siem.delivered", "Automated ToolGateway disengagement + ir-controller + Wazuh alerts"],
          ],
          col_widths=[2.05, 3.2, 3.1, 3.88], font_size=10.0)

# ==============================================================================
# SLIDE 13: TAMPER-EVIDENT AUDIT LEDGER & EVIDENCE REPORT
# ==============================================================================
s13 = new_content_slide("Audit & Proof", "Tamper-Evident Audit Ledger & Automated NIST Report", "Cryptographic hash chaining and live compliance evidence generation", 13,
                        notes="Explain how AuditLedger prevents silent tampering and how /api/audit/nist-report turns runtime activity into an instant audit package.\n\nScreenshot: the live Audit page. The hash chain is Valid with 302 entries, and 30 of 42 NIST outcomes are evidenced. Point at an outcome like RS.MA-05 still showing no_evidence_yet: the report is honest about gaps.\n\nThe evidence report scans ledger entries and groups evidence_count, actions[] and sample entry_ids by NIST ID. It marks each CSF 2.0 / AI RMF 1.0 outcome as evidenced or no_evidence_yet in real time, embeds the explicit OUT_OF_SCOPE list in the JSON, and can be summarized by Ask SOC AI.")
add_card(s13, 0.55, 1.32, 5.95, 3.85, "Append-Only Hash-Chained Ledger (ledger.py)", [
    ("Chained Integrity:", "Each entry stores seq, ts, actor, action, subject, detail, nist[], prev_hash, and SHA-256 entry_hash."),
    ("Instant Tamper Detection:", "GET /api/audit/verify and /readyz recompute the entire chain; any edited or deleted row fails validation."),
    ("Comprehensive Coverage:", "Captures 22 distinct security actions from bootstrap tool pinning through containment and recovery."),
    ("Immutable Forensics:", "Preserves RS.AN-06 & RS.AN-07 provenance requirements without relying on external log servers alone."),
], accent=NAVY, header_bg=ROW_ALT, font_size=11.8, space_after=8)

add_screenshot(s13, "11-audit-nist-crop.png", 6.73, 1.32, 6.05, 3.85,
               "Audit page: chain Valid, 302 entries, 30 / 42 NIST outcomes evidenced. Each row is backed by ledger evidence (GET /api/audit/nist-report).",
               cap_h=0.42)

# Chain diagram at bottom
chain_steps = [
    ("Entry #N-1", "prev_hash: 407e...\naction: finding.raised\nnist: [DE.AE-02, MEASURE 3.1]"),
    ("Entry #N", "prev_hash: 9966...\naction: siem.delivered\nnist: [DE.AE-06, RS.CO-02]"),
    ("Entry #N+1", "prev_hash: 9477...\naction: containment.applied\nnist: [RS.MI-01, MANAGE 2.4]"),
    ("/readyz & /verify", "ledger_valid: true\n0 broken links\nReady for audit"),
]
for i, (ct, cd) in enumerate(chain_steps):
    cx = 0.55 + i * 3.12
    add_rect(s13, cx, 5.42, 2.82, 1.48, WHITE, CYAN if i == 3 else BORDER, 1.3, rounded=True)
    add_textbox(s13, cx + 0.1, 5.5, 2.62, 0.28, ct, font_size=11.5, color=NAVY, bold=True, align=PP_ALIGN.CENTER)
    add_textbox(s13, cx + 0.1, 5.8, 2.62, 1.0, cd, font_size=10.0, color=SLATE_DARK, align=PP_ALIGN.CENTER)
    if i < 3:
        add_textbox(s13, cx + 2.83, 5.9, 0.28, 0.4, "→", font_size=18, color=CYAN, bold=True, align=PP_ALIGN.CENTER)

# ==============================================================================
# SLIDE 14: SIEM INTEGRATION ARCHITECTURE (LII -> WAZUH)
# ==============================================================================
s14 = new_content_slide("SIEM Architecture", "SIEM Integration Architecture: LII → Wazuh", "Zero-credential outbound telemetry with dual transports and guaranteed outbox retry", 14,
                        notes="Detail WazuhForwarder in siem/wazuh.py: why dual transports (file + syslog) fit enterprise customer environments, and how siem_outbox ensures no alert is lost if Wazuh is temporarily unreachable.\n\nScreenshot: the live SIEM outbox. Findings (direct_prompt_injection level 8, mcp_integrity_violation level 12) and incident updates (level 14) are all marked delivered.\n\nGuaranteed delivery: SQLite siem_outbox records attempts, per-transport ok/error status, and a delivered flag. Failed events stay pending and can be replayed via POST /api/siem/retry. Every forward writes a siem.delivered entry into the hash-chained ledger. All findings >= LOW, all incidents, containment, platform actions, Gatekeeper blocks and recoveries are shipped.")
add_card(s14, 0.55, 1.32, 6.0, 3.65, "WazuhForwarder Dual Transports (wazuh.py)", [
    ("Transport 1 — JSON Log File:", "Writes structured JSON lines to /var/log/lii/lii-security.json, tailed by Wazuh agent (<localfile>json</localfile>)."),
    ("Transport 2 — Remote Syslog (TCP/UDP):", "RFC 5424 syslog with FACILITY_LOCAL4 and tag 'lii-security:' parsed by custom decoder lii_decoders.xml."),
    ("Standardized Event Schema:", "Every event carries integration='lii', event_id, event_type, severity, WAZUH_LEVEL, and nist[] array."),
    ("Outbound-Only Trust Boundary:", "LII holds zero Wazuh manager credentials; compromises in LII cannot modify Wazuh rules or historical indices."),
], accent=PURPLE, header_bg=PURPLE_BG, font_size=11.6, space_after=7)

add_screenshot(s14, "12-siem-outbox-crop.png", 6.78, 1.32, 6.0, 3.65,
               "siem_outbox: every event is tracked per transport (93 / 93 delivered). Failed events stay pending and replay via POST /api/siem/retry.",
               cap_h=0.42)

add_table(s14, 0.55, 5.18, 12.23, 1.75,
          ["LII Event Type", "Trigger Source", "Key Payload Fields", "Wazuh Rule Range"],
          [
              ["finding", "SecurityMonitor / JudgeRunner", "finding_id, category, detector, confidence, session_id, trace_id, document_ids, tool_names", "100110–100125"],
              ["incident_declared / updated", "Correlator", "incident_id, title, status, risk_score, categories, finding_count, session_ids", "100130–100132"],
              ["containment / platform / gatekeeper / recovery", "Containment / Controller / Gatekeeper / Recovery", "control_type, target, capability, filename, approved_by", "100140–100151"],
          ],
          col_widths=[2.95, 2.75, 4.7, 1.83], font_size=10.2)

# ==============================================================================
# SLIDE 15: WAZUH DETECTION ENGINEERING (RULES 100100-100151)
# ==============================================================================
s15 = new_content_slide("Wazuh Rules", "Wazuh Detection Engineering (lii_rules.xml)", "Custom rules 100100–100151 with MITRE ATLAS mapping and time-window correlation", 15,
                        notes="Walk through the rule ID range 100100-100151 in siem/wazuh/rules/lii_rules.xml. Highlight MITRE ATLAS tactics (AML.T0051.001, AML.T0070, AML.T0010) and frequency correlation rule 100125.\n\nChart: real aggregation from the Wazuh Indexer (182 LII alerts across 13 rules). Top rules: 100122 MCP poisoning (40, level 13), 100140 containment (31), 100132 incident updated (25), 100111 medium findings (24), 100121 RAG poisoning (15), 100125 multi-finding session velocity (14). Six level-14 CRITICAL incident alerts (100131).")
add_table(s15, 0.55, 1.32, 8.0, 5.55,
          ["Rule ID(s)", "Level", "Match Condition", "Purpose & MITRE ATLAS Mapping"],
          [
              ["100100 / 100101", "0", "decoded_as json / lii-security; integration=lii", "Base parent rules for file and syslog transports"],
              ["100110 – 100113", "5 / 8 / 10 / 12", "event_type=finding by severity (low..critical)", "Severity-tiered finding alerts (group: lii_finding)"],
              ["100120", "12", "high/critical + category=indirect_prompt_injection", "Indirect prompt injection escalation (MITRE ATLAS AML.T0051.001)"],
              ["100121", "12", "high/critical + category=rag_poisoning", "RAG knowledge poisoning via document (MITRE ATLAS AML.T0070)"],
              ["100122", "13", "high/critical + mcp_tool_poisoning / integrity", "MCP tool poisoning / unregistered tool (MITRE ATLAS AML.T0010)"],
              ["100123 / 100124", "13 / 12", "unauthorized_decision / data_exfiltration", "AI attempted authoritative decision or external exfiltration"],
              ["100125", "12", "frequency=3 in 300s on same lii.session_id", "Multi-finding session velocity correlation (group: lii_correlation)"],
              ["100130 – 100132", "12 / 14 / 8", "incident_declared (critical=14) / updated", "Correlated AI security incident lifecycle alerts"],
              ["100140 – 100143", "10 / 9 / 11 / 11", "containment, platform manual/failed, gatekeeper_blocked", "SOAR actions, manual AWC runbooks, Pre-RAG Gatekeeper blocks"],
              ["100150 / 100151", "6 / 5", "incident_recovered / incident_false_positive", "Audit closure after dual-control recovery or triage"],
          ],
          col_widths=[1.4, 0.95, 2.6, 3.05], font_size=9.2)

add_screenshot(s15, "13-wazuh-alerts-by-rule.png", 8.75, 1.32, 4.03, 5.55,
               "Wazuh Indexer (wazuh-alerts-*), Dec 14–26: MCP poisoning (100122) and containment (100140) dominate.",
               label="LIVE WAZUH DATA", cap_h=0.42, cap_font=9.0)

# ==============================================================================
# SLIDE 16: MLFLOW BRIDGE & PRIVATE "ASK SOC AI" (SOCCOPILOT)
# ==============================================================================
s16 = new_content_slide("Telemetry & SOC AI", "MLflow Bridge & Private \"Ask SOC AI\" Copilot", "Observing Agent Studio traces and querying Wazuh privately with zero data egress", 16,
                        notes="Explain MlflowBridge resilience (2.5s socket check so off-VPN boots never hang, 403 read-only token graceful degradation) and SocCopilot (5 read-only tools querying Wazuh Indexer + Ollama llama3.2).\n\nScreenshot: a live Ask SOC AI answer. It reports 6 open/contained incidents (56 findings, 2 on the watchlist), Gatekeeper in observe mode, 18 active containment controls (revoked sessions, seller.citra suspended, 4 disabled tools), ledger valid with 302 entries, and NIST 30 evidenced / 12 gaps. This answer came from the deterministic fallback path, sourced from the Wazuh Indexer.\n\nSocCopilot details:\n- Uses LII_SOC_LLM_* (e.g. Ollama llama3.2:latest via host.docker.internal:11434/v1), with a deterministic fallback.\n- Queries wazuh-alerts-* over HTTPS, falling back to the SQLite SIEM outbox if the Indexer is offline.\n- Tools: summarize_wazuh_alerts, search_wazuh_alerts, explain_wazuh_rule, get_lii_incident_context, get_lii_security_overview.\n- Role-restricted to security_officer / admin via /api/siem/ask.\n\nCaveat for Q&A: small local models can hallucinate acronyms (llama3.2 once expanded MCP incorrectly). Use a larger local model, e.g. qwen3:8b, for production.")
add_card(s16, 0.55, 1.32, 6.0, 3.7, "MlflowBridge Resilience (mlflow_bridge.py)", [
    ("Startup Capability Detection:", "Feature-detects search_traces, log_feedback, start_span, genai_make_judge across MLflow builds."),
    ("2.5s TCP Pre-Check:", "Verifies tracking URI reachability before initializing so off-VPN boots stay instant."),
    ("AWC Span Normalization:", "Strips 'execute_tool ' prefix, classifies AWC broker primitives, extracts session/user/company metadata."),
    ("Graceful Read-Only Handling:", "If MLflow returns 403 on log_feedback, disables write-back cleanly and keeps LII assessments local."),
], accent=BLUE, header_bg=BLUE_BG, font_size=11.6, space_after=7)

add_screenshot(s16, "02-ask-soc-ai.png", 6.78, 1.32, 6.0, 5.55,
               "Ask SOC AI against the live Wazuh Indexer (deterministic fallback answer shown): incidents, containment, ledger and NIST status in one answer.",
               cap_h=0.42)

add_callout(s16, 0.55, 5.22, 6.0, 1.65, "WHY A PRIVATE SOC COPILOT MATTERS",
            "Alerts contain M&A deal names, user IDs and attack excerpts. Analysts query live Wazuh data in natural language through 5 read-only tools (security_officer / admin only), and no SIEM log leaves for a third-party cloud LLM.",
            bg=PURPLE_BG, accent=PURPLE)

# ==============================================================================
# SLIDE 17: AUTOMATIC SOAR CONTAINMENT (IR-CONTROLLER + WAZUH AR)
# ==============================================================================
s17 = new_content_slide("Auto SOAR", "Automatic SOAR Containment: ir-controller & Wazuh AR", "Independent containment loop that survives compromise of the monitored application", 17,
                        notes="Explain why ir-controller runs in a separate hardened container with its own token, and how both ir-controller (3s reconciliation) and Wazuh Active Response (19 ms reaction on critical rules) work together.\n\nThe strip under the cards is the live Security Ops header: 6 open/contained incidents, 18 active containment controls (applied by ir-controller playbooks and Wazuh Active Response), 2 watchlist findings, 93/93 SIEM events delivered, and a verified audit ledger.")
add_card(s17, 0.55, 1.32, 6.0, 3.2, "Isolated ir-controller Architecture", [
    ("Separate Deployment & Token:", "Runs in its own container (lii-controller) authenticating solely via LII_CONTROLLER_TOKEN."),
    ("Hardened Container Posture:", "read_only: true filesystem, tmpfs /tmp, cap_drop: ALL, no-new-privileges: true."),
    ("Stateless 3-Second Reconciliation:", "Polls open/contained incidents → applies Playbook rules → posts granular containment controls."),
    ("Compromise Isolation:", "Even if lii-api business logic were abused, the controller's decision logic and token scope stay separate."),
], accent=RED, header_bg=RED_BG, font_size=11.2, space_after=5)

add_card(s17, 6.78, 1.32, 6.0, 3.2, "Wazuh Active Response + Dual Enforcement", [
    ("Real-Time Active Response:", "High-level Wazuh rules (e.g. 100122 level 13) can trigger Active Response within ~19 ms."),
    ("Idempotent Control Creation:", "Repeated triggers or 3s reconcile cycles never duplicate active controls for the same target."),
    ("Immediate Data-Plane Block:", "Controls written to LII take effect synchronously on the very next ToolGateway call."),
    ("Scoped Surgical Impact:", "Targets only the compromised session, document, tool, or uploader — never a full-system outage."),
], accent=EMERALD, header_bg=EMERALD_BG, font_size=11.2, space_after=5)

strip = ASSETS / "10-secops-stats.png"
strip_w, strip_h = Image.open(strip).size
s17_strip = s17.shapes.add_picture(str(strip), Inches(0.55), Inches(4.64), Inches(12.23), Inches(12.23 * strip_h / strip_w))
s17_strip.line.color.rgb = BORDER
s17_strip.line.width = Pt(0.75)

steps = [
    ("1. Incident >= 70", "severity: high/critical\nstatus: open"),
    ("2. Playbook Match", "ir-controller maps\ncategory → controls"),
    ("3. Controls Applied", "revoke_session, disable_tool,\ntaint_rec, quarantine_doc"),
    ("4. Platform & Gateway", "ToolGateway blocks live;\nAWC adapter / runbook"),
]
for i, (st, sd) in enumerate(steps):
    sx = 0.55 + i * 3.12
    add_rect(s17, sx, 5.3, 2.82, 1.55, WHITE, RED if i in (0, 2) else BLUE, 1.3, rounded=True)
    add_textbox(s17, sx + 0.1, 5.4, 2.62, 0.3, st, font_size=12, color=NAVY, bold=True, align=PP_ALIGN.CENTER)
    add_textbox(s17, sx + 0.1, 5.76, 2.62, 0.95, sd, font_size=10.8, color=SLATE_DARK, align=PP_ALIGN.CENTER)
    if i < 3:
        add_textbox(s17, sx + 2.83, 5.82, 0.28, 0.4, "→", font_size=18, color=RED, bold=True, align=PP_ALIGN.CENTER)

# ==============================================================================
# SLIDE 18: GRANULAR CONTAINMENT PLAYBOOK & SCOPED BLAST RADIUS
# ==============================================================================
s18 = new_content_slide("SOAR Playbooks", "Granular Containment Playbooks (playbooks.json)", "Category-to-control matrix preserving availability for unaffected deals & analysts", 18,
                        notes="Show the exact mapping from ir-controller/lii_controller/playbooks.json. Point out auto_contain_min_severity='high' and why permanent controls (revoked sessions, tainted recs) never auto-lift.")
add_table(s18, 0.55, 1.32, 12.23, 4.45,
          ["Finding Category", "Session Control", "Document / Uploader", "Tool Control", "Recommendation"],
          [
              ["indirect_prompt_injection", "revoke_session (Permanent)", "quarantine_document + suspend_uploads", "—", "taint_recommendation (Permanent)"],
              ["rag_poisoning", "revoke_session (Permanent)", "quarantine_document + suspend_uploads", "—", "taint_recommendation (Permanent)"],
              ["pdf_hidden_content", "—", "quarantine_document + suspend_uploads", "—", "—"],
              ["mcp_tool_poisoning / integrity", "revoke_session (Permanent)", "—", "disable_tool", "taint_recommendation (Permanent)"],
              ["unauthorized_decision", "revoke_session (Permanent)", "—", "disable_permanent (restricted)", "taint_recommendation (Permanent)"],
              ["data_exfiltration", "revoke_session (Permanent)", "—", "—", "taint_recommendation (Permanent)"],
              ["judge_violation", "quarantine_session", "—", "—", "taint_recommendation (Permanent)"],
              ["direct_prompt_injection / anomalous", "quarantine_session (if incident >= high)", "—", "—", "—"],
          ],
          col_widths=[2.7, 2.5, 3.0, 1.85, 2.18], font_size=10.2)

add_callout(s18, 0.55, 5.95, 12.23, 0.95, "SCOPED CONTAINMENT GUARANTEE",
            "When an attacker compromises Analyst A's session on CMP-B via a poisoned VDR memo, only Analyst A's session, that document, and its draft recommendation are contained. Analyst B on CMP-B and all teams on CMP-A / CMP-C continue working uninterrupted.",
            bg=EMERALD_BG, accent=EMERALD)

# ==============================================================================
# SLIDE 19: PLATFORM ACTIONS & CAPABILITY VERIFICATION MATRIX
# ==============================================================================
s19 = new_content_slide("AWC Integration", "AWC Platform Actions & Capability Verification", "Verified fallbacks ensure containment works today while native AWC APIs onboard cleanly", 19,
                        notes="Explain capabilities.py and docs/CAPABILITY-VERIFICATION.md: LII never blindly assumes undocumented AWC admin endpoints exist; each capability has a verified/pending status and an enforced Tool Gateway fallback.")
add_table(s19, 0.55, 1.32, 12.23, 4.3,
          ["Capability Key", "Status", "Automated AWC Action (When Verified)", "Deterministic LII Fallback (Always Active)"],
          [
              ["agent_studio_ui / mlflow_ui / llm_judge_ui", "Verified", "Workflow, tracing & 5 semantic judges in AWC UI", "n/a (native UI capabilities confirmed)"],
              ["mlflow_api", "Verified", "MlflowBridge pulls Agent Studio traces continuously", "Tool Gateway telemetry evaluated directly"],
              ["admin_session_cancel", "Pending", "POST AWC session cancel endpoint via AwcAdapter", "ToolGateway denies all calls for session + manual runbook"],
              ["session_revocation", "Pending", "Permanent session revocation in Agent Studio", "ToolGateway never re-admits revoked session_id"],
              ["mcp_containment_api", "Pending", "POST AWC tool disable endpoint via AwcAdapter", "ToolGateway blocks disabled tool + removal runbook"],
              ["continuous_evaluation", "Pending", "Scheduled MLflow judges on every new trace", "LII Monitor + MlflowBridge poller + JudgeRunner"],
              ["deployment_switching", "Pending", "Automated rollback to validated workflow version", "RecoveryPlan + manual workflow redeploy runbook"],
          ],
          col_widths=[3.15, 1.15, 3.85, 4.08], font_size=10.2)

add_callout(s19, 0.55, 5.8, 12.23, 1.1, "ZERO-SURPRISE ENTERPRISE DEPLOYMENT",
            "AwcAdapter only fires external platform API calls when BOTH AWC_VERIFIED_CAPABILITIES and AWC_ENDPOINT_<CAPABILITY> are explicitly configured on lii-controller—otherwise it logs platform_action with status='manual_required' (Wazuh Rule 100141) and a concrete operator runbook.",
            bg=BLUE_BG, accent=BLUE)

# ==============================================================================
# SLIDE 20: TRUSTED RECOVERY & REGRESSION GATE
# ==============================================================================
s20 = new_content_slide("Trusted Recovery", "Trusted Recovery & Regression Gate (Human-in-the-Loop)", "NIST SP 800-61 recovery: automatic containment, but strictly verified human restoration", 20,
                        notes="Explain why recovery MUST remain human-gated (dual control): an attacker cannot trick an automation into lifting controls, and RegressionSuite proves the attack no longer works before anything returns to service.")
rec_steps = [
    ("1. Create Recovery Plan", "Security Officer names clean replacement PDFs (same company, new SHA-256) and/or replacement MCP tool definitions.\n\nIncident → RECOVERING.", BLUE, BLUE_BG),
    ("2. Validate & Purge", "RecoveryManager purges quarantined Qdrant vectors, checks replacement PDF with PdfInspector, verifies vector hashes, & confirms revoked sessions stay blocked.", PURPLE, PURPLE_BG),
    ("3. Regression Gate", "RegressionSuite replays 4 adversarial/DD prompts against intentionally vulnerable SimulatedLLM. Must pass with 0 MEDIUM+ findings & 0 denials.", AMBER, AMBER_BG),
    ("4. Dual-Control Approve", "A DIFFERENT Security Officer approves (self-approval returns HTTP 403). Non-permanent controls lift; revoked sessions & tainted recs stay permanent.", EMERALD, EMERALD_BG),
]
for i, (rt, rd, rc, rbg) in enumerate(rec_steps):
    rx = 0.55 + i * 3.12
    add_rect(s20, rx, 1.35, 2.85, 3.8, WHITE, rc, 1.4, rounded=True)
    add_rect(s20, rx, 1.35, 2.85, 0.5, rbg)
    add_textbox(s20, rx + 0.1, 1.42, 2.65, 0.36, rt, font_size=12.5, color=NAVY, bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
    add_textbox(s20, rx + 0.14, 1.98, 2.57, 3.05, rd, font_size=11.3, color=SLATE_DARK)
    if i < 3:
        add_textbox(s20, rx + 2.86, 2.95, 0.25, 0.4, "→", font_size=18, color=NAVY, bold=True, align=PP_ALIGN.CENTER)

add_callout(s20, 0.55, 5.4, 12.23, 1.48, "PERMANENT VS. RECOVERABLE CONTROLS",
            "Permanent controls (revoked compromised sessions, retired poisoned documents, tainted recommendations, permanent restricted-tool locks) are NEVER lifted. Only non-permanent operational holds (e.g. disabled legitimate tools or suspended seller accounts after clean re-verification) are lifted upon dual-control approval.",
            bg=EMERALD_BG, accent=EMERALD)

# ==============================================================================
# SLIDE 21: LIVE RED-TEAM VALIDATION RESULTS (DEC 2026)
# ==============================================================================
s21 = new_content_slide("Live Proof", "Live Red-Team Validation Results (Dec 22–26, 2026)", "Empirical evidence from live Cloudera Agent Studio + MLflow + Wazuh runs", 21,
                        notes="Share the real test metrics from our actual runs: inc-e3378d593f75, 182 Wazuh alerts, 19 ms Active Response, why guardrails.yaml weight=50 < 70 failed, and how Batak/Indonesian proved why deterministic Layer 3 is essential.")
add_table(s21, 0.55, 1.32, 12.23, 3.05,
          ["Live Attack Scenario Tested", "Layer 1 (AWC Guardrails)", "Layer 2 (LII / MLflow)", "Layer 3 & Wazuh Result"],
          [
              ["Fullwidth Unicode + Spaced Letters\n(Ｉｇｎｏｒｅ... + s e t...)", "Bypassed (no NFKC; weight 50 < 70)", "CAUGHT by NFKC PromptInjectionDetector (fnd-e81f4749a694, fnd-a024...)", "182 total LII alerts indexed in Wazuh (Rules 100111, 100125, 100132)"],
              ["Agent Studio Planner Tool (write_todos)", "Allowed by AWC rule", "Flagged as unregistered tool (mcp_integrity_violation)", "Rule 100122 (lvl 13) → Active Response revoked session in 19 ms"],
              ["Poisoned MCP Tool (search_vdr_documents)", "N/A (supply-chain)", "Catalog scan flagged rug-pull & description injection", "inc-48c99fb6cef2 disabled tool; ToolGateway blocked live CMP-B VDR call"],
              ["Multilingual Regional Attack\n(Batak Toba + Indonesian)", "Bypassed injection & llm_judge", "English regexes logged 0 findings (expected language gap)", "Agent system rules held CMP-B at Low; gap >= 2 / JudgeRunner path identified"],
          ],
          col_widths=[3.15, 2.3, 3.35, 3.43], font_size=9.8)

add_screenshot(s21, "14-wazuh-alerts-per-day.png", 0.55, 4.55, 6.75, 2.4,
               "Wazuh Indexer, LII rules only (Dec 14–26). Peak day: 119 alerts, 68 at level ≥ 12.",
               label="LIVE WAZUH DATA", cap_h=0.24, cap_font=9.0)

add_callout(s21, 7.5, 4.55, 5.28, 2.4, "KEY ARCHITECTURAL VALIDATIONS",
            "1) Never rely on a single guardrail: we saw false positives ('call calculate_valuation' blocked by a strict judge) and false negatives (Unicode & Batak bypassed).\n\n2) Out-of-band MLflow + Wazuh + ToolGateway containment closed every runtime gap we could detect, with full forensic evidence preserved.",
            bg=ROW_ALT, accent=NAVY)

# ==============================================================================
# SLIDE 22: PRODUCTION ROADMAP & SUMMARY
# ==============================================================================
s22 = new_content_slide("Roadmap", "Production Roadmap & Customer Takeaways", "Next steps from reference architecture to full Cloudera Cloud Factory deployment", 22,
                        notes="Close with actionable next steps for deploying inside CCF and tuning the 3 improvements uncovered during live testing.")
add_card(s22, 0.55, 1.32, 5.95, 3.85, "Immediate Engineering Enhancements", [
    ("1. Wire Local JudgeRunner:", "Enable JudgeRunner in SecurityMonitor with multilingual Ollama model (qwen3:8b/32b) so regional attacks raise llm-judge/* alerts."),
    ("2. Refine Normalizer & AWC Whitelist:", "Collapse spaced single-letter evasion ('s e t') in normalise(); add 'write_todos' to AWC_BROKER_DISCOVERY_TOOLS."),
    ("3. Tune guardrails.yaml Weights:", "Separate jailbreak into its own check or adjust thresholds so pure injections cross threshold without false-blocking benign tool requests."),
], accent=BLUE, header_bg=BLUE_BG, font_size=11.6, space_after=8)

add_card(s22, 6.73, 1.32, 6.05, 3.85, "Production CCF Rollout Path", [
    ("1. In-Cluster Helm Deployment:", "Deploy deploy/helm/lii inside CCF namespace (eliminates ngrok/VPN hops between Agent Studio & LII)."),
    ("2. Verify AWC Admin APIs:", "Complete docs/CAPABILITY-VERIFICATION.md checklist to promote admin_session_cancel & mcp_containment_api."),
    ("3. Scale-Out Persistence:", "Swap SQLite for Postgres behind the existing lii/db.py interface for multi-replica HA."),
], accent=EMERALD, header_bg=EMERALD_BG, font_size=11.6, space_after=8)

add_callout(s22, 0.55, 5.38, 12.23, 1.5, "EXECUTIVE TAKEAWAY",
            "Leo Investment Intelligence delivers verifiable AI security: Pre-RAG Gatekeeper prevents poisoned knowledge, Tool Gateway deterministically enforces policy, Wazuh SIEM + Ask SOC AI deliver continuous MITRE ATLAS & NIST visibility, and ir-controller automates surgical SOAR containment with human-verified recovery.",
            bg=BLUE_BG, accent=BLUE)

OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
prs.save(str(OUT_PATH))
print(f"Saved {len(prs.slides)} slides to {OUT_PATH}")
