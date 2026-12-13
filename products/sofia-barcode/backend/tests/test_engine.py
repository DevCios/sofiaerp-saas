import io
import shutil
import subprocess
import os
from types import SimpleNamespace

import pytest
from PIL import Image

from app.barcode_engine.formats import FORMATS, BarcodeError, gtin_check_digit, normalize
from app.barcode_engine.formula import generate, segments
from app.barcode_engine.render import RenderOptions, to_png, to_svg
from app.services.exports import Sheet, formula_excel, labels_pdf

SAMPLES = {"ean13": "750103131130", "ean8": "9638507", "upca": "03600029145", "itf14": "1001234500001",
           "code128": "SOFIA-2026/a", "code39": "SOFIA 39", "codabar": "A12345B"}


def test_check_digits_known_values():
    assert normalize("ean13", "400638133393") == "4006381333931"
    assert normalize("ean8", "9638507") == "96385074"
    assert normalize("upca", "03600029145") == "036000291452"
    assert normalize("itf14", "1001234500001") == "1001234500001" + gtin_check_digit("1001234500001")


@pytest.mark.parametrize("key,value", [("ean13", "123"), ("ean13", "4006381333932"), ("ean8", "abcdefg"),
                                       ("code39", "ñ"), ("codabar", "12A34"), ("code128", ""), ("qr", "1")])
def test_invalid_input_is_rejected(key, value):
    with pytest.raises(BarcodeError):
        normalize(key, value)


# Los 472 códigos del Excel, comprobados sin publicar el archivo
EXCEL_SEGMENTS = [{"factor": 300002222222, "from": 1, "to": 3}, {"factor": 30000222222, "from": 4, "to": 33},
                  {"factor": 3000022222, "from": 34, "to": 333}, {"factor": 300002222, "from": 334, "to": 472}]


def test_formula_reproduces_the_excel():
    rows = generate(1, 472, 300002222222)
    assert segments(rows) == EXCEL_SEGMENTS
    assert [r.code for r in rows[:5]] == ["3000022222227", "6000044444444", "9000066666661",
                                          "1200008888887", "1500011111102"]
    assert all(len(r.code) == 13 for r in rows)
    assert len({r.code for r in rows}) == 472


@pytest.mark.skipif(not os.getenv("EXCEL_REFERENCIA"), reason="EXCEL_REFERENCIA no definido")
def test_formula_against_the_original_file():
    from openpyxl import load_workbook

    sheet = load_workbook(os.environ["EXCEL_REFERENCIA"], data_only=True).active
    expected = [str(r[4]) for r in sheet.iter_rows(min_row=2, values_only=True) if r[4]]
    assert [r.code for r in generate(1, len(expected), 300002222222)] == expected


def test_formula_never_truncates_silently():
    with pytest.raises(BarcodeError, match="supera"):
        generate(1, 10, 300002222222, auto_adjust=False)
    with pytest.raises(BarcodeError, match="menos de 12"):
        generate(1, 1, 5)
    assert generate(1, 1, 5, pad_zeros=True)[0].code.startswith("000000000005")
    assert generate(1, 2, 10**8, prefix="775")[0].code.startswith("775")


@pytest.mark.parametrize("key", list(FORMATS))
@pytest.mark.parametrize("rotate", [0, 90])
def test_images_can_be_read_by_a_scanner(key, rotate):
    pyzbar = pytest.importorskip("pyzbar.pyzbar")
    code = normalize(key, SAMPLES[key])
    img = Image.open(io.BytesIO(to_png(key, code, RenderOptions(rotate=rotate))))
    found = [d.data.decode() for d in pyzbar.decode(img)]
    assert found, f"{key}: el lector no encontró el código"
    read = found[0]
    if key == "upca" and len(read) == 13:
        read = read[1:]  # zbar informa UPC-A como EAN-13 con cero inicial
    assert read == code


def test_svg_and_contrast():
    svg = to_svg("ean13", "4006381333931", RenderOptions())
    assert svg.startswith("<svg") and "4006381333931" in svg
    with pytest.raises(ValueError):
        RenderOptions(color="#EEEEEE")


@pytest.mark.skipif(not shutil.which("pdftoppm"), reason="pdftoppm no instalado")
@pytest.mark.parametrize("key", list(FORMATS))
def test_printed_labels_can_be_read(key, tmp_path):
    """Se rasteriza la hoja A4 a 300 dpi, como la imprimiría una impresora, y se lee con zbar."""
    pyzbar = pytest.importorskip("pyzbar.pyzbar")
    code = normalize(key, SAMPLES[key])
    item = SimpleNamespace(format=key, code=code, label="Producto de prueba")
    (tmp_path / "hoja.pdf").write_bytes(labels_pdf([item], Sheet(), RenderOptions()))
    subprocess.run(["pdftoppm", "-r", "300", "-png", "-singlefile", "hoja.pdf", "hoja"], cwd=tmp_path, check=True)
    found = [d.data.decode() for d in pyzbar.decode(Image.open(tmp_path / "hoja.png"))]
    assert found, f"{key}: no se pudo leer la etiqueta impresa"
    assert found[0].lstrip("0") == code.lstrip("0")


@pytest.mark.skipif(not os.getenv("EXCEL_REFERENCIA"), reason="EXCEL_REFERENCIA no definido")
def test_exported_excel_has_the_original_formulas():
    from openpyxl import load_workbook

    original = load_workbook(os.environ["EXCEL_REFERENCIA"]).active
    exported = load_workbook(io.BytesIO(formula_excel(generate(1, 472, 300002222222)))).worksheets[0]
    assert [[c.value for c in r] for r in exported.iter_rows()] == [[c.value for c in r] for r in original.iter_rows()]
