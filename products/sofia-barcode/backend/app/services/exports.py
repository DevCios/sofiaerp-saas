"""ZIP de imágenes, PDF de etiquetas y Excel."""
import io
import re
import threading
import zipfile
from contextlib import contextmanager
from typing import Literal

from openpyxl import Workbook
from openpyxl.styles import Font
from pydantic import BaseModel, Field, model_validator
from reportlab.lib.colors import HexColor
from reportlab.pdfgen.canvas import Canvas

from app.barcode_engine.render import MM, Layout, RenderOptions, draw_pdf, to_png, to_svg
from app.core.errors import AppError
from app.models import BarcodeItem

LIMITS = {"zip": 2000, "pdf": 5000, "xlsx": 50_000}
# Como mucho dos exportaciones pesadas a la vez, para no agotar el servidor
_slots = threading.BoundedSemaphore(2)

PAPERS = {"a4": (210.0, 297.0), "letter": (215.9, 279.4)}


class Sheet(BaseModel):
    """Hoja de etiquetas, en milímetros."""

    paper: Literal["a4", "letter", "custom"] = "a4"
    width: float = Field(210, ge=20, le=600)
    height: float = Field(297, ge=20, le=900)
    columns: int = Field(3, ge=1, le=20)
    rows: int = Field(8, ge=1, le=50)
    label_width: float = Field(63.5, ge=15, le=400)
    label_height: float = Field(33.9, ge=10, le=400)
    gap_x: float = Field(2.5, ge=0, le=50)
    gap_y: float = Field(0, ge=0, le=50)
    margin_left: float = Field(7.2, ge=0, le=100)
    margin_top: float = Field(13, ge=0, le=100)
    copies: int = Field(1, ge=1, le=100, description="Etiquetas por código")
    border: bool = False
    show_label: bool = True

    @model_validator(mode="after")
    def fits(self):
        if self.paper != "custom":
            self.width, self.height = PAPERS[self.paper]
        used_w = self.margin_left + self.columns * self.label_width + (self.columns - 1) * self.gap_x
        used_h = self.margin_top + self.rows * self.label_height + (self.rows - 1) * self.gap_y
        if used_w > self.width + 0.5 or used_h > self.height + 0.5:
            raise ValueError(f"Las etiquetas ocupan {used_w:.1f} × {used_h:.1f} mm y no caben en el papel.")
        return self


@contextmanager
def slot():
    if not _slots.acquire(timeout=30):
        raise AppError("Hay muchas exportaciones en curso. Vuelve a intentarlo.", 503, "servidor_ocupado")
    try:
        yield
    finally:
        _slots.release()


def check_size(kind: str, count: int) -> None:
    if count == 0:
        raise AppError("No hay códigos para exportar.", 422, "sin_datos")
    if count > LIMITS[kind]:
        raise AppError(f"Máximo {LIMITS[kind]:,} por archivo {kind.upper()}. Exporta por partes.", 422, "lote_grande")


def check_digit_formula(row: int) -> str:
    """La misma fórmula de la columna N del Excel original."""
    total = "+".join(f"MID(C{row},{i},1)*{1 if i % 2 else 3}" for i in range(1, 13))
    return f"=CEILING(({total}),10)-({total})"


def formula_excel(rows: list, prefix: str = "") -> bytes:
    """Excel con las columnas F1, F2, P, N y CODIGOS calculadas con fórmulas."""
    check_size("xlsx", len(rows))
    out = io.BytesIO()
    room = 12 - len(prefix)
    with slot():
        book = Workbook()
        sheet = book.active
        sheet.title = "GENERADOR DE CODIGOS DE BARRAS"[:31]
        sheet.append(["F1", "F2", "P", "N", "CODIGOS"])
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        for n, row in enumerate(rows, start=2):
            product = f"A{n}*B{n}"
            padded = f'TEXT({product},"{"0" * room}")'
            if prefix:
                p = f'=CONCATENATE("{prefix}",{padded})'
            elif row.correlative * row.factor < 10 ** 11:
                p = f"={padded}"
            else:
                p = f"={product}"
            sheet.append([row.correlative, row.factor, p, check_digit_formula(n), f"=CONCATENATE(C{n},D{n})"])
            sheet.cell(n, 2).number_format = sheet.cell(n, 3).number_format = "0"
        for column, width in zip("ABCDE", (8, 18, 18, 6, 20)):
            sheet.column_dimensions[column].width = width
        sheet.freeze_panes = "A2"
        help_sheet = book.create_sheet("Cómo se calcula")
        for line in (
            "F1: número correlativo.",
            "F2: factor o base. Se le quita el último dígito cuando F1 × F2 pasaría del espacio disponible.",
            "P: F1 × F2 (12 dígitos).",
            "N: dígito verificador EAN-13. Cada dígito de P se multiplica por 1 y 3 alternadamente, se suman,",
            "   y N es lo que falta para llegar al siguiente múltiplo de 10.",
            "CODIGOS: P seguido de N (13 dígitos).",
        ):
            help_sheet.append([line])
        help_sheet.column_dimensions["A"].width = 100
        book.save(out)
    return out.getvalue()


def safe_name(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", text)[:48] or "codigo"


def images_zip(items: list[BarcodeItem], image: str, opts: RenderOptions) -> bytes:
    check_size("zip", len(items))
    out = io.BytesIO()
    with slot(), zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for n, item in enumerate(items, start=1):
            data = (to_png(item.format, item.code, opts) if image == "png"
                    else to_svg(item.format, item.code, opts))
            zf.writestr(f"{n:05d}_{safe_name(item.code)}.{image}", data)
    return out.getvalue()


def labels_pdf(items: list[BarcodeItem], sheet: Sheet, opts: RenderOptions) -> bytes:
    total = len(items) * sheet.copies
    check_size("pdf", total)
    out = io.BytesIO()
    per_page = sheet.columns * sheet.rows
    with slot():
        canvas = Canvas(out, pagesize=(sheet.width * MM, sheet.height * MM))
        canvas.setTitle("Etiquetas SOFIA BARCODE")
        n = 0
        for item in items:
            for _ in range(sheet.copies):
                if n and n % per_page == 0:
                    canvas.showPage()
                row, col = divmod(n % per_page, sheet.columns)
                x = sheet.margin_left + col * (sheet.label_width + sheet.gap_x)
                y = sheet.height - sheet.margin_top - (row + 1) * sheet.label_height - row * sheet.gap_y
                if sheet.border:
                    canvas.setStrokeColor(HexColor("#BBBBBB"))
                    canvas.setLineWidth(0.3)
                    canvas.rect(x * MM, y * MM, sheet.label_width * MM, sheet.label_height * MM)
                title_h = 4.0 if sheet.show_label and item.label else 0.0
                draw_pdf(canvas, item.format, item.code, opts, x + 1, y + 1,
                         sheet.label_width - 2, sheet.label_height - 2 - title_h)
                if title_h:
                    canvas.setFillColor(HexColor("#000000"))
                    canvas.setFont("Helvetica", 7)
                    text = item.label
                    while text and canvas.stringWidth(text, "Helvetica", 7) > (sheet.label_width - 3) * MM:
                        text = text[:-1]
                    canvas.drawCentredString((x + sheet.label_width / 2) * MM,
                                             (y + sheet.label_height - 3.4) * MM, text)
                n += 1
        canvas.save()
    return out.getvalue()


def single_pdf(item: BarcodeItem, opts: RenderOptions) -> bytes:
    lay = Layout(item.format, item.code, opts)
    w, h = (lay.height, lay.width) if opts.rotate in (90, 270) else (lay.width, lay.height)
    out = io.BytesIO()
    canvas = Canvas(out, pagesize=(w * MM, h * MM))
    draw_pdf(canvas, item.format, item.code, opts, 0, 0, w, h)
    canvas.save()
    return out.getvalue()


def excel(items: list[BarcodeItem]) -> bytes:
    check_size("xlsx", len(items))
    out = io.BytesIO()
    with slot():
        book = Workbook()
        sheet = book.active
        sheet.title = "Códigos"
        sheet.append(["Correlativo", "Código", "Formato", "Etiqueta", "Creado (UTC)"])
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        for item in items:
            sheet.append([item.correlative, None, item.format.upper(), None, item.created_at])
            row = sheet.max_row
            # Como texto: conserva ceros iniciales y nunca se interpreta como fórmula
            for column, value in ((2, item.code), (4, item.label)):
                cell = sheet.cell(row, column, value)
                cell.data_type = "s"
        for column, width in zip("ABCDE", (12, 26, 10, 32, 20)):
            sheet.column_dimensions[column].width = width
        book.save(out)
    return out.getvalue()
