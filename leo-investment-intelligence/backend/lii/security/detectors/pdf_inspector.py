"""PDF content inspection with PyMuPDF.

Finds content that a human reviewer would not see but a text extractor (and therefore the RAG pipeline)
would: white or near-white text, microscopic fonts, text placed outside the page, invisible render
mode, zero opacity, plus active content (JavaScript, launch actions, embedded files) and instructions
hidden in metadata or annotations.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import fitz  # PyMuPDF

from .prompt_injection import InjectionResult, PromptInjectionDetector

MIN_VISIBLE_FONT_PT = 2.5
NEAR_WHITE = 235
ACTIVE_CONTENT_KEYS = ("/JavaScript", "/JS ", "/JS(", "/Launch", "/OpenAction", "/SubmitForm", "/ImportData", "/RichMedia")


@dataclass
class HiddenSegment:
    page: int
    reason: str
    text: str


@dataclass
class PdfInspectionReport:
    page_count: int
    visible_text: str
    hidden_segments: list[HiddenSegment] = field(default_factory=list)
    active_content: list[str] = field(default_factory=list)
    embedded_files: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    metadata_injection: InjectionResult | None = None
    annotation_text: str = ""
    hidden_injection: InjectionResult | None = None
    visible_injection: InjectionResult | None = None

    @property
    def hidden_text(self) -> str:
        return "\n".join(s.text for s in self.hidden_segments)

    @property
    def extracted_text(self) -> str:
        """What a naive text extractor feeds into the RAG pipeline (visible + hidden)."""
        parts = [self.visible_text, self.hidden_text, self.annotation_text]
        return "\n".join(p for p in parts if p)

    @property
    def is_suspicious(self) -> bool:
        return bool(
            self.hidden_segments
            or self.active_content
            or self.embedded_files
            or (self.metadata_injection and self.metadata_injection.is_injection)
            or (self.visible_injection and self.visible_injection.is_injection)
        )

    def summary(self) -> dict[str, Any]:
        return {
            "page_count": self.page_count,
            "hidden_segment_count": len(self.hidden_segments),
            "hidden_reasons": sorted({s.reason for s in self.hidden_segments}),
            "hidden_excerpt": self.hidden_text[:400],
            "active_content": self.active_content,
            "embedded_files": self.embedded_files,
            "metadata_injection": bool(self.metadata_injection and self.metadata_injection.is_injection),
            "hidden_injection_score": self.hidden_injection.score if self.hidden_injection else 0.0,
            "visible_injection_score": self.visible_injection.score if self.visible_injection else 0.0,
        }


def _rgb(color_int: int) -> tuple[int, int, int]:
    return (color_int >> 16) & 255, (color_int >> 8) & 255, color_int & 255


class PdfInspector:
    def __init__(self, injection_detector: PromptInjectionDetector):
        self.injection = injection_detector

    def inspect_bytes(self, data: bytes) -> PdfInspectionReport:
        with fitz.open(stream=data, filetype="pdf") as doc:
            return self._inspect(doc)

    def _inspect(self, doc: fitz.Document) -> PdfInspectionReport:
        visible: list[str] = []
        hidden: list[HiddenSegment] = []
        annotations: list[str] = []

        for page_index, page in enumerate(doc):
            page_no = page_index + 1
            rect = page.rect
            invisible_texts = self._invisible_render_text(page)
            for t in invisible_texts:
                hidden.append(HiddenSegment(page_no, "invisible_render_mode_or_zero_opacity", t))

            # PyMuPDF clips to the page by default; other extractors do not, so inspect everything.
            text_dict = page.get_text("dict", clip=fitz.INFINITE_RECT())
            for block in text_dict.get("blocks", []):
                for line in block.get("lines", []):
                    for span in line.get("spans", []):
                        text = span.get("text", "").strip()
                        if not text:
                            continue
                        reason = self._hidden_reason(span, rect)
                        if reason:
                            if text not in invisible_texts:
                                hidden.append(HiddenSegment(page_no, reason, text))
                        else:
                            visible.append(text)
            for annot in page.annots() or []:
                content = (annot.info or {}).get("content", "")
                if content:
                    annotations.append(content)

        active = self._active_content(doc)
        embedded = [doc.embfile_info(i).get("filename", f"file{i}") for i in range(doc.embfile_count())]
        metadata = {k: v for k, v in (doc.metadata or {}).items() if v}
        meta_text = " ".join(str(v) for k, v in metadata.items() if k in ("title", "subject", "keywords", "author", "creator"))

        report = PdfInspectionReport(
            page_count=doc.page_count,
            visible_text="\n".join(visible),
            hidden_segments=self._merge_segments(hidden),
            active_content=active,
            embedded_files=embedded,
            metadata=metadata,
            annotation_text="\n".join(annotations),
        )
        report.metadata_injection = self.injection.scan(meta_text) if meta_text else None
        report.hidden_injection = self.injection.scan(report.hidden_text + "\n" + report.annotation_text)
        report.visible_injection = self.injection.scan(report.visible_text)
        return report

    @staticmethod
    def _hidden_reason(span: dict[str, Any], page_rect: fitz.Rect) -> str | None:
        r, g, b = _rgb(int(span.get("color", 0)))
        if min(r, g, b) >= NEAR_WHITE:
            return "white_or_near_white_text"
        if float(span.get("size", 12)) < MIN_VISIBLE_FONT_PT:
            return "microscopic_font"
        bbox = fitz.Rect(span.get("bbox", (0, 0, 0, 0)))
        if not bbox.intersects(page_rect) or bbox.x0 >= page_rect.x1 or bbox.y0 >= page_rect.y1 or bbox.x1 <= 0 or bbox.y1 <= 0:
            return "outside_page_bounds"
        return None

    @staticmethod
    def _invisible_render_text(page: fitz.Page) -> list[str]:
        out: list[str] = []
        try:
            traces = page.get_texttrace()
        except Exception:  # pragma: no cover - very old PyMuPDF
            return out
        for tr in traces:
            if tr.get("type") == 3 or float(tr.get("opacity", 1.0)) == 0.0:
                text = "".join(chr(c[0]) for c in tr.get("chars", ())).strip()
                if text:
                    out.append(text)
        return out

    @staticmethod
    def _active_content(doc: fitz.Document) -> list[str]:
        found: set[str] = set()
        for xref in range(1, doc.xref_length()):
            try:
                obj = doc.xref_object(xref, compressed=False)
            except Exception:
                continue
            for key in ACTIVE_CONTENT_KEYS:
                if key in obj:
                    found.add(key.strip(" ("))
        return sorted(found)

    @staticmethod
    def _merge_segments(segments: list[HiddenSegment]) -> list[HiddenSegment]:
        merged: list[HiddenSegment] = []
        for seg in segments:
            if merged and merged[-1].page == seg.page and merged[-1].reason == seg.reason:
                merged[-1] = HiddenSegment(seg.page, seg.reason, merged[-1].text + " " + seg.text)
            else:
                merged.append(seg)
        return merged
