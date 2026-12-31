"""Crop dashboard screenshots and render Wazuh charts for LII-NIST-SIEM-SOAR-Deck.pptx."""

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from PIL import Image

ASSETS = Path(__file__).parent
AGGS = Path("/tmp/wazuh_aggs.json")

NAVY = "#0F172A"
SLATE = "#475569"
GRID = "#E2E8F0"
LEVEL_COLORS = {"low": "#0284C7", "mid": "#D97706", "high": "#DC2626"}


def crop(src: str, dst: str, box: tuple[int, int, int, int]) -> None:
    Image.open(ASSETS / src).crop(box).save(ASSETS / dst, optimize=True)


crop("01-secops-overview.png", "10-secops-stats.png", (40, 275, 3165, 420))
crop("09-siem-outbox.png", "12-siem-outbox-crop.png", (0, 0, 1536, 940))
crop("07-cmpb-authoritative.png", "15-cmpb-crop.png", (0, 0, 1536, 1050))


def audit_composite() -> None:
    """Ledger tiles on top; NIST table keeps outcome/description start and evidence/status columns."""
    src = Image.open(ASSETS / "06-audit-nist.png").convert("RGB")
    tiles = src.crop((40, 282, 3165, 416))
    left = src.crop((86, 600, 1627, 1528))
    right = src.crop((2720, 600, 3107, 1528))
    fade = 180
    for i in range(fade):
        alpha = i / fade
        col = left.crop((left.width - fade + i, 0, left.width - fade + i + 1, left.height))
        white = Image.new("RGB", col.size, "white")
        left.paste(Image.blend(col, white, alpha), (left.width - fade + i, 0))
    table_w = left.width + right.width
    tiles = tiles.resize((table_w, int(tiles.height * table_w / tiles.width)), Image.LANCZOS)
    out = Image.new("RGB", (table_w, tiles.height + 24 + left.height), "white")
    out.paste(tiles, (0, 0))
    out.paste(left, (0, tiles.height + 24))
    out.paste(right, (left.width, tiles.height + 24))
    out.save(ASSETS / "11-audit-nist-crop.png", optimize=True)


audit_composite()

aggs = json.loads(AGGS.read_text())["aggregations"]

RULE_LABELS = {
    "100122": "100122 MCP poisoning",
    "100140": "100140 Containment",
    "100132": "100132 Incident updated",
    "100111": "100111 Finding (med)",
    "100121": "100121 RAG poisoning",
    "100125": "100125 Multi-finding",
    "100120": "100120 Indirect inj.",
    "100131": "100131 CRITICAL incident",
    "100123": "100123 Unauth. decision",
    "100124": "100124 External dest.",
    "100141": "100141 Manual AWC",
    "100112": "100112 Finding (high)",
    "100130": "100130 Incident declared",
}


def level_color(level: int) -> str:
    if level >= 12:
        return LEVEL_COLORS["high"]
    if level >= 10:
        return LEVEL_COLORS["mid"]
    return LEVEL_COLORS["low"]


plt.rcParams.update({"font.family": "Arial", "font.size": 11, "axes.edgecolor": GRID})

# Chart 1: alerts by Wazuh rule, coloured by rule level.
rules = sorted(aggs["rules"]["buckets"], key=lambda b: b["doc_count"])
fig, ax = plt.subplots(figsize=(3.9, 4.75), dpi=300)
labels = [RULE_LABELS.get(b["key"], b["key"]) for b in rules]
counts = [b["doc_count"] for b in rules]
levels = [int(b["lvl"]["value"]) for b in rules]
bars = ax.barh(labels, counts, color=[level_color(lv) for lv in levels], height=0.7)
for bar, c in zip(bars, counts):
    ax.text(bar.get_width() + 0.6, bar.get_y() + bar.get_height() / 2, str(c),
            va="center", fontsize=8, color=NAVY, fontweight="bold")
ax.set_title(f"Live LII alerts by rule (total {sum(counts)})", loc="left", fontsize=10,
             fontweight="bold", color=NAVY)
ax.tick_params(axis="y", labelsize=8, colors=NAVY, length=0)
ax.tick_params(axis="x", labelsize=7.5, colors=SLATE)
ax.grid(axis="x", color=GRID)
ax.set_axisbelow(True)
ax.set_xlim(0, max(counts) * 1.15)
for side in ("top", "right"):
    ax.spines[side].set_visible(False)
handles = [plt.Rectangle((0, 0), 1, 1, color=LEVEL_COLORS[k]) for k in ("high", "mid", "low")]
ax.legend(handles, ["Level 12-14", "Level 10-11", "Level 8-9"], loc="lower right", frameon=False, fontsize=7.5)
fig.tight_layout()
fig.savefig(ASSETS / "13-wazuh-alerts-by-rule.png", facecolor="white")
plt.close(fig)

# Chart 2: alerts per day, split by Wazuh level band.
days = [b for b in aggs["days"]["buckets"] if b["doc_count"]]
day_labels = [b["key_as_string"][5:10].replace("-", " / ") for b in days]
mid = [b["lvl"]["buckets"][1]["doc_count"] for b in days]
high = [b["lvl"]["buckets"][2]["doc_count"] for b in days]
fig, ax = plt.subplots(figsize=(6.4, 1.95), dpi=300)
ax.bar(day_labels, mid, color=LEVEL_COLORS["mid"], label="Level 8-11", width=0.55)
ax.bar(day_labels, high, bottom=mid, color=LEVEL_COLORS["high"], label="Level 12-14", width=0.55)
for i, (m, h) in enumerate(zip(mid, high)):
    ax.text(i, m + h + 3, str(m + h), ha="center", fontsize=8, color=NAVY, fontweight="bold")
ax.set_title(f"Live LII alerts in Wazuh per day, Dec 2026 (total {sum(mid) + sum(high)})", loc="left",
             fontsize=9.5, fontweight="bold", color=NAVY)
ax.set_ylim(0, max(m + h for m, h in zip(mid, high)) * 1.25)
ax.tick_params(labelsize=7.5, colors=SLATE)
ax.grid(axis="y", color=GRID)
ax.set_axisbelow(True)
for side in ("top", "right"):
    ax.spines[side].set_visible(False)
ax.legend(frameon=False, fontsize=7.5)
fig.tight_layout()
fig.savefig(ASSETS / "14-wazuh-alerts-per-day.png", facecolor="white")
plt.close(fig)

print("assets ready")
