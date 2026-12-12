"""Dibujo de códigos en PNG, SVG y PDF a partir del patrón de módulos."""
import io
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel, Field, model_validator
from reportlab.lib.colors import HexColor
from reportlab.pdfgen.canvas import Canvas

from app.barcode_engine.formats import BarcodeError, get_format, modules

HEX = r"^#[0-9a-fA-F]{6}$"
MAX_PIXELS = 12_000_000


class RenderOptions(BaseModel):
    """Medidas en milímetros."""

    module_mm: float = Field(0.33, ge=0.19, le=1.5, description="Ancho de la barra más fina")
    height_mm: float = Field(22.0, ge=5, le=150)
    quiet_mm: float | None = Field(None, ge=0, le=30, description="Margen lateral; nunca menor que el mínimo")
    margin_mm: float = Field(2.0, ge=0, le=30)
    dpi: int = Field(300, ge=96, le=1200)
    color: str = Field("#000000", pattern=HEX)
    background: str = Field("#FFFFFF", pattern=HEX)
    show_text: bool = True
    text_pt: float = Field(9.0, ge=4, le=36)
    rotate: int = Field(0)

    @model_validator(mode="after")
    def check(self):
        if self.rotate not in (0, 90, 180, 270):
            raise ValueError("La orientación debe ser 0, 90, 180 o 270 grados.")
        def lum(c: str) -> float:
            def ch(v: int) -> float:
                s = v / 255
                return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4
            r, g, b = (ch(int(c[i:i + 2], 16)) for i in (1, 3, 5))
            return 0.2126 * r + 0.7152 * g + 0.0722 * b
        # Un lector necesita barras oscuras sobre fondo claro
        if (lum(self.background) + 0.05) / (lum(self.color) + 0.05) < 4:
            raise ValueError("Contraste insuficiente: usa barras oscuras sobre un fondo claro.")
        return self


class Layout:
    """Geometría en milímetros, común a los tres formatos de salida."""

    def __init__(self, key: str, code: str, opts: RenderOptions):
        fmt = get_format(key)
        self.pattern = modules(key, code)
        m = opts.module_mm
        self.quiet = max(opts.quiet_mm or 0, fmt.quiet_modules * m)
        self.text_h = opts.text_pt * 25.4 / 72 * 1.25 if opts.show_text else 0
        self.width = len(self.pattern) * m + 2 * self.quiet
        self.height = opts.height_mm + self.text_h + 2 * opts.margin_mm
        self.bar_top = opts.margin_mm
        self.bar_h = opts.height_mm
        self.code = code

    def bars(self, module: float):
        """(x, ancho) de cada barra, en unidades de módulo."""
        x = 0
        n = len(self.pattern)
        while x < n:
            if self.pattern[x] == "1":
                w = 1
                while x + w < n and self.pattern[x + w] == "1":
                    w += 1
                yield x * module, w * module
                x += w
            else:
                x += 1


def _font(px: int):
    for path in ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
                 str(Path(__file__).with_name("font.ttf"))):
        if Path(path).exists():
            return ImageFont.truetype(path, px)
    return ImageFont.load_default(px)


def to_png(key: str, code: str, opts: RenderOptions) -> bytes:
    lay = Layout(key, code, opts)
    ppmm = opts.dpi / 25.4
    # Módulo de un número entero de píxeles: barras nítidas en impresoras térmicas
    mod_px = max(1, round(opts.module_mm * ppmm))
    quiet_px = max(round(lay.quiet * ppmm), get_format(key).quiet_modules * mod_px)
    width = len(lay.pattern) * mod_px + 2 * quiet_px
    height = round(lay.height * ppmm)
    if width * height > MAX_PIXELS:
        raise BarcodeError("La imagen sería demasiado grande; reduce la resolución o las medidas.")
    img = Image.new("RGB", (width, height), opts.background)
    draw = ImageDraw.Draw(img)
    top = round(lay.bar_top * ppmm)
    bottom = top + round(lay.bar_h * ppmm) - 1
    for x, w in lay.bars(mod_px):
        draw.rectangle([quiet_px + x, top, quiet_px + x + w - 1, bottom], fill=opts.color)
    if opts.show_text:
        font = _font(max(8, round(opts.text_pt * opts.dpi / 72)))
        draw.text((width / 2, bottom + 1 + lay.text_h * ppmm / 2), code, font=font, fill=opts.color, anchor="mm")
    if opts.rotate:
        img = img.rotate(-opts.rotate, expand=True)
    out = io.BytesIO()
    img.save(out, "PNG", dpi=(opts.dpi, opts.dpi))
    return out.getvalue()


def to_sample_png(key: str, code: str, opts: RenderOptions) -> bytes:
    """Muestra para la vista previa: una banda central impide que un lector la use."""
    sample = opts.model_copy(update={"dpi": 150, "rotate": 0})
    img = Image.open(io.BytesIO(to_png(key, code, sample))).convert("RGB")
    draw = ImageDraw.Draw(img)
    w, h = img.size
    half = max(14, round(w * 0.07))
    draw.rectangle([w // 2 - half, 0, w // 2 + half, h], fill="#FFFFFF", outline="#B91C1C")
    stamp = Image.new("RGBA", (h, half * 2), (0, 0, 0, 0))
    ImageDraw.Draw(stamp).text((h / 2, half), "MUESTRA", font=_font(max(12, half)), fill="#B91C1C", anchor="mm")
    stamp = stamp.rotate(90, expand=True)
    img.paste(stamp, (w // 2 - half, 0), stamp)
    if opts.rotate:
        img = img.rotate(-opts.rotate, expand=True)
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def to_svg(key: str, code: str, opts: RenderOptions) -> str:
    lay = Layout(key, code, opts)
    w, h = lay.width, lay.height
    rects = "".join(
        f'<rect x="{lay.quiet + x:.4f}" y="{lay.bar_top:.4f}" width="{bw:.4f}" height="{lay.bar_h:.4f}"/>'
        for x, bw in lay.bars(opts.module_mm)
    )
    text = ""
    if opts.show_text:
        size = opts.text_pt * 25.4 / 72
        text = (f'<text x="{w / 2:.4f}" y="{lay.bar_top + lay.bar_h + size:.4f}" font-family="monospace" '
                f'font-size="{size:.4f}" text-anchor="middle">{escape(code)}</text>')
    transform = {0: "", 90: f"translate({h:.4f} 0) rotate(90)", 180: f"translate({w:.4f} {h:.4f}) rotate(180)",
                 270: f"translate(0 {w:.4f}) rotate(270)"}[opts.rotate]
    ow, oh = (h, w) if opts.rotate in (90, 270) else (w, h)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{ow:.3f}mm" height="{oh:.3f}mm" '
            f'viewBox="0 0 {ow:.4f} {oh:.4f}" shape-rendering="crispEdges">'
            f'<rect width="100%" height="100%" fill="{opts.background}"/>'
            f'<g fill="{opts.color}" transform="{transform}">{rects}{text}</g></svg>')


MM = 72 / 25.4


def draw_pdf(canvas: Canvas, key: str, code: str, opts: RenderOptions,
             x_mm: float, y_mm: float, box_w: float, box_h: float) -> None:
    """Dibuja el código centrado en una etiqueta (origen abajo a la izquierda), en vectorial."""
    lay = Layout(key, code, opts)
    w, h = (lay.height, lay.width) if opts.rotate in (90, 270) else (lay.width, lay.height)
    scale = min(1.0, box_w / w, box_h / h)
    if scale * opts.module_mm < 0.19:
        raise BarcodeError(
            f"La etiqueta de {box_w:g} × {box_h:g} mm es demasiado pequeña para el código {code}."
        )
    canvas.saveState()
    canvas.translate((x_mm + box_w / 2) * MM, (y_mm + box_h / 2) * MM)
    canvas.scale(scale, scale)
    canvas.rotate(-opts.rotate)
    canvas.translate(-lay.width * MM / 2, -lay.height * MM / 2)
    canvas.setFillColor(HexColor(opts.background))
    canvas.rect(0, 0, lay.width * MM, lay.height * MM, stroke=0, fill=1)
    canvas.setFillColor(HexColor(opts.color))
    bar_y = (lay.height - lay.bar_top - lay.bar_h) * MM
    for x, bw in lay.bars(opts.module_mm):
        canvas.rect((lay.quiet + x) * MM, bar_y, bw * MM, lay.bar_h * MM, stroke=0, fill=1)
    if opts.show_text:
        canvas.setFont("Courier", opts.text_pt)
        canvas.drawCentredString(lay.width * MM / 2, bar_y - opts.text_pt, code)
    canvas.restoreState()
