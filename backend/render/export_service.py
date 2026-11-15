"""Shared page-export service.

Two entry points over the same renderer:
- export_pages_to_bytes: in-memory PDF/ZIP (used by POST /api/render/export)
- export_pages: writes files under data/exports and returns download URLs
  (used by POST /api/agent/export)

PDF pages are sized 1 image px = 1 pt, i.e. the page's own width/height.

P1-8 streaming: pages are rendered ONE at a time and fed through sink
objects (PNG dir / PDF canvas / ZIP entries) — peak memory is a single
page image (~138MB RGBA at scale 8) instead of every page at once, which
mattered once books got long and exports got print-resolution.
"""
import io
import zipfile
from pathlib import Path
from typing import Callable, List, Optional
from PIL import Image
from . import render_page

# Maximum viewer compatibility: embed images FlateDecode-only (no ASCII85
# layer). Some PDF viewers render A85+Flate filter arrays as blank pages.
from reportlab import rl_config as _rl_config
from reportlab.pdfgen import canvas as rl_canvas
_rl_config.useA85 = 0


def _stamp_page_number(img: Image.Image, index: int, scale: float) -> None:
    """Number one page bottom-center; page 1 (the cover) stays unnumbered."""
    from PIL import ImageDraw
    from .fonts import get_font
    if index == 0:
        return
    d = ImageDraw.Draw(img)
    fs = max(10, int(14 * scale))
    font = get_font(fs)
    label = str(index + 1)
    w = font.getlength(label)
    d.text(((img.width - w) / 2, img.height - fs * 1.8), label,
           font=font, fill=(102, 102, 102, 255))


def _stamp_page_numbers(images: List[Image.Image], scale: float) -> None:
    for i, img in enumerate(images):
        _stamp_page_number(img, i, scale)


def _iter_rendered(pages: List[dict], scale: float, resolve,
                   page_numbers: bool = False):
    """Render pages lazily, one PIL image at a time. The generator drops its
    own reference after each yield so the image is collectable before the
    next page is rendered."""
    for i, page in enumerate(pages):
        img = render_page(page, scale, resolve)
        if page_numbers:
            _stamp_page_number(img, i, scale)
        yield i, img
        img = None


class _PdfSink:
    """Accumulates pages into a reportlab canvas (compressed streams stay
    small; the raw RGBA pixel buffer is released after each showPage)."""

    def __init__(self):
        self._buf = io.BytesIO()
        self._canvas = None

    def feed(self, index: int, img: Image.Image,
             page_size: "tuple[float, float]") -> None:
        from reportlab.lib.utils import ImageReader
        w, h = page_size
        if self._canvas is None:
            self._canvas = rl_canvas.Canvas(self._buf, pagesize=(w, h))
        else:
            self._canvas.setPageSize((w, h))
        self._canvas.drawImage(ImageReader(img), 0, 0, width=w, height=h)
        self._canvas.showPage()

    def finish(self) -> bytes:
        self._canvas.save()
        return self._buf.getvalue()


class _ZipSink:
    def __init__(self):
        self._buf = io.BytesIO()
        self._zf = zipfile.ZipFile(self._buf, "w", zipfile.ZIP_DEFLATED)

    def feed(self, index: int, img: Image.Image,
             page_size: "tuple[float, float]") -> None:
        b = io.BytesIO()
        img.save(b, format="PNG")
        self._zf.writestr(f"page_{index + 1:03d}.png", b.getvalue())

    def finish(self) -> bytes:
        self._zf.close()
        return self._buf.getvalue()


def _run_export(pages: List[dict], scale: float, resolve,
                page_numbers: bool,
                sinks: List) -> None:
    """Single pass over the pages; every sink sees every rendered page.
    The consumer releases its reference before pulling the next page so at
    most one raw bitmap stays alive (the generator holds none across its
    own yield)."""
    for i, img in _iter_rendered(pages, scale, resolve, page_numbers):
        page = pages[i]
        size = (page.get("width", 600), page.get("height", 900))
        for sink in sinks:
            sink.feed(i, img, size)
        del img


def export_pages_to_bytes(pages: List[dict], fmt: str, scale: float,
                          resolve, page_numbers: bool = False) -> dict:
    """fmt ∈ pdf|zip|both → {"pdf": bytes|None, "zip": bytes|None}."""
    if fmt not in ("pdf", "zip", "both"):
        raise ValueError(f"unknown export format: {fmt}")
    pdf_sink = _PdfSink() if fmt in ("pdf", "both") else None
    zip_sink = _ZipSink() if fmt in ("zip", "both") else None
    sinks = [s for s in (pdf_sink, zip_sink) if s is not None]
    _run_export(pages, scale, resolve, page_numbers, sinks)
    return {"pdf": pdf_sink.finish() if pdf_sink else None,
            "zip": zip_sink.finish() if zip_sink else None}


def export_pages(pages: List[dict], fmt: str, scale: float, resolve,
                 out_dir: Path, base_name: str,
                 page_numbers: bool = False) -> dict:
    """Render + write PNGs/PDF/ZIP; returns paths and /api/export/download URLs."""
    out_dir.mkdir(parents=True, exist_ok=True)

    png_dir = out_dir / f"{base_name}_pages"
    png_dir.mkdir(exist_ok=True)

    class _PngDirSink:
        def feed(self, index: int, img: Image.Image, page_size) -> None:
            img.save(png_dir / f"page_{index + 1:03d}.png", format="PNG")

    pdf_sink = _PdfSink() if fmt in ("pdf", "both") else None
    zip_sink = _ZipSink() if fmt in ("zip", "both") else None
    sinks: List = [_PngDirSink()]
    if pdf_sink is not None:
        sinks.append(pdf_sink)
    if zip_sink is not None:
        sinks.append(zip_sink)
    _run_export(pages, scale, resolve, page_numbers, sinks)

    result: dict = {"pages_dir": str(png_dir)}
    exports_parent = out_dir
    if pdf_sink is not None:
        pdf_path = exports_parent / f"{base_name}.pdf"
        pdf_path.write_bytes(pdf_sink.finish())
        result["pdf"] = {"path": str(pdf_path),
                         "url": f"/api/export/download/{pdf_path.name}"}
    if zip_sink is not None:
        zip_path = exports_parent / f"{base_name}.zip"
        zip_path.write_bytes(zip_sink.finish())
        result["zip"] = {"path": str(zip_path),
                         "url": f"/api/export/download/{zip_path.name}"}
    return result
