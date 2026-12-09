"""Gera xlsx, docx e pdf a partir do relatório montado em `relatorio.montar`."""

import re
from io import BytesIO
from xml.sax.saxutils import escape

from .relatorio import Dec

FORMATOS = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
}


def _texto(valor):
    """Texto para docx/pdf: números com vírgula decimal; vazio para None."""
    if valor is None:
        return ""
    if isinstance(valor, Dec):
        return f"{valor:.{valor.casas}f}".replace(".", ",")
    if isinstance(valor, float):
        return f"{valor:.2f}".replace(".", ",")
    return str(valor)


def _seguro(valor):
    """Evita que Excel/Calc executem como fórmula um texto que comece com =, +, -, @."""
    if isinstance(valor, str) and valor[:1] in "=+-@\t\r":
        return "'" + valor
    return valor


# ---------------------------------------------------------------- xlsx
def _nome_aba(titulo, usados):
    base = re.sub(r"[\[\]:*?/\\]", " ", titulo).strip()[:28] or "Seção"
    nome, n = base, 2
    while nome.casefold() in usados:
        nome = f"{base[:25]} {n}"
        n += 1
    usados.add(nome.casefold())
    return nome


def gerar_xlsx(rel):
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as ExcelImage
    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    capa = wb.active
    capa.title = "Capa"
    usados = {"capa"}
    capa.append([rel["titulo"]])
    capa["A1"].font = Font(bold=True, size=14)
    capa.append([f"Gerado em {rel['gerado_em']}"])
    capa.append([rel["aviso"]])
    capa.append([])
    capa.append(
        ["Seções incluídas" + (" (relatório completo)" if rel["completo"] else " (relatório parcial)")]
    )
    capa["A5"].font = Font(bold=True)
    for secao in rel["secoes"]:
        capa.append([secao["titulo"]])
    capa.column_dimensions["A"].width = 90
    for secao in rel["secoes"]:
        ws = wb.create_sheet(_nome_aba(secao["titulo"], usados))
        ws.append([secao["titulo"]])
        ws["A1"].font = Font(bold=True, size=13)
        for nota in secao["notas"]:
            ws.append([_seguro(nota)])
        larguras = {}
        for imagem in secao.get("imagens", []):
            ws.append([])
            ws.append([imagem["titulo"]])
            ws.cell(ws.max_row, 1).font = Font(bold=True)
            figura = ExcelImage(BytesIO(imagem["png"]))
            figura.width, figura.height = 900, round(900 * figura.height / figura.width)
            ws.add_image(figura, f"A{ws.max_row + 1}")
            ws.append([imagem["descricao"]])
            for _ in range(figura.height // 20 + 1):
                ws.append([])
        for tabela in secao["tabelas"]:
            ws.append([])
            ws.append([tabela["titulo"]])
            ws.cell(ws.max_row, 1).font = Font(bold=True)
            ws.append([_seguro(c) for c in tabela["colunas"]])
            for celula in ws[ws.max_row]:
                celula.font = Font(bold=True)
                celula.alignment = Alignment(wrap_text=True, vertical="top")
            for linha in tabela["linhas"]:
                ws.append([_seguro(v) if not isinstance(v, Dec) else float(v) for v in linha])
                for coluna, valor in enumerate(linha, start=1):
                    celula = ws.cell(ws.max_row, coluna)
                    if isinstance(valor, Dec):
                        celula.number_format = "0" if valor.casas == 0 else "0." + "0" * valor.casas
                    celula.alignment = Alignment(wrap_text=True, vertical="top")
            for linha in [tabela["colunas"], *tabela["linhas"]]:
                for coluna, valor in enumerate(linha, start=1):
                    larguras[coluna] = max(larguras.get(coluna, 8), min(len(_texto(valor)) + 2, 60))
        for coluna, largura in larguras.items():
            ws.column_dimensions[get_column_letter(coluna)].width = largura
        ws.column_dimensions["A"].width = max(ws.column_dimensions["A"].width or 0, 24)
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


# ---------------------------------------------------------------- docx
def gerar_docx(rel):
    from docx import Document
    from docx.enum.section import WD_ORIENT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    doc = Document()
    secao_pagina = doc.sections[0]
    secao_pagina.orientation = WD_ORIENT.LANDSCAPE
    secao_pagina.page_width, secao_pagina.page_height = Cm(29.7), Cm(21.0)
    for lado in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(secao_pagina, lado, Cm(1.8))
    doc.styles["Normal"].font.size = Pt(10)
    doc.core_properties.title = rel["titulo"]
    doc.add_heading(rel["titulo"], level=0)
    doc.add_paragraph(f"Gerado em {rel['gerado_em']}. {rel['aviso']}")
    doc.add_paragraph(
        "Seções: "
        + "; ".join(s["titulo"] for s in rel["secoes"])
        + ("." if rel["completo"] else " (relatório parcial).")
    )
    for secao in rel["secoes"]:
        doc.add_heading(secao["titulo"], level=1)
        for nota in secao["notas"]:
            doc.add_paragraph(nota)
        for imagem in secao.get("imagens", []):
            doc.add_heading(imagem["titulo"], level=2).paragraph_format.keep_with_next = True
            doc.add_paragraph(imagem["descricao"]).paragraph_format.keep_with_next = True
            figura = doc.add_picture(BytesIO(imagem["png"]), width=Cm(24))
            figura._inline.docPr.set("descr", f"{imagem['titulo']}. {imagem['descricao']}")
        for tabela in secao["tabelas"]:
            doc.add_heading(tabela["titulo"], level=2)
            ncols = len(tabela["colunas"])
            t = doc.add_table(rows=1, cols=ncols)
            t.style = "Table Grid"
            for i, titulo in enumerate(tabela["colunas"]):
                celula = t.rows[0].cells[i]
                celula.text = ""
                run = celula.paragraphs[0].add_run(str(titulo))
                run.bold = True
                run.font.size = Pt(8.5)
            cabecalho = t.rows[0]._tr.get_or_add_trPr()
            repetir = OxmlElement("w:tblHeader")
            repetir.set(qn("w:val"), "true")
            cabecalho.append(repetir)
            for linha in tabela["linhas"]:
                celulas = t.add_row().cells
                for i, valor in enumerate(linha):
                    celulas[i].text = ""
                    celulas[i].paragraphs[0].add_run(_texto(valor)).font.size = Pt(8.5)
    buffer = BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


# ---------------------------------------------------------------- pdf
def gerar_pdf(rel):
    from PIL import Image as PILImage
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import (
        Image,
        KeepTogether,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    buffer = BytesIO()
    pagina = landscape(A4)
    doc = SimpleDocTemplate(
        buffer,
        pagesize=pagina,
        leftMargin=1.5 * cm,
        rightMargin=1.5 * cm,
        topMargin=1.5 * cm,
        bottomMargin=1.5 * cm,
        title=rel["titulo"],
        author="Sistema de gestão da qualidade da avaliação",
    )
    estilos = getSampleStyleSheet()
    celula = ParagraphStyle("celula", parent=estilos["BodyText"], fontSize=7.5, leading=9)
    celula_negrito = ParagraphStyle("celula_n", parent=celula, fontName="Helvetica-Bold")
    largura_util = pagina[0] - 3 * cm

    def p(texto, estilo):
        return Paragraph(escape(str(texto)), estilo)

    def peso(coluna):
        return min(max(max((len(_texto(v)) for v in coluna), default=6), 6), 48)

    historia = [
        p(rel["titulo"], estilos["Title"]),
        p(f"Gerado em {rel['gerado_em']}. {rel['aviso']}", estilos["BodyText"]),
        p(
            "Seções: "
            + "; ".join(s["titulo"] for s in rel["secoes"])
            + ("." if rel["completo"] else " (relatório parcial)."),
            estilos["BodyText"],
        ),
    ]
    for secao in rel["secoes"]:
        historia.append(Spacer(1, 10))
        historia.append(p(secao["titulo"], estilos["Heading1"]))
        for nota in secao["notas"]:
            historia.append(p(nota, estilos["BodyText"]))
        for imagem in secao.get("imagens", []):
            with PILImage.open(BytesIO(imagem["png"])) as aberta:
                larg_px, alt_px = aberta.size
            altura_max = pagina[1] - 4.5 * cm
            largura_img = min(largura_util, altura_max * larg_px / alt_px)
            figura = Image(BytesIO(imagem["png"]), width=largura_img, height=largura_img * alt_px / larg_px)
            historia.append(
                KeepTogether(
                    [
                        Spacer(1, 4),
                        p(imagem["titulo"], estilos["Heading3"]),
                        p(imagem["descricao"], estilos["BodyText"]),
                        figura,
                    ]
                )
            )
        for tabela in secao["tabelas"]:
            historia.append(Spacer(1, 4))
            historia.append(p(tabela["titulo"], estilos["Heading3"]))
            linhas = [[p(c, celula_negrito) for c in tabela["colunas"]]]
            for linha in tabela["linhas"]:
                linhas.append([p(_texto(v), celula) for v in linha])
            colunas = list(zip(*([tabela["colunas"], *tabela["linhas"]]), strict=True))
            pesos = [peso(c) for c in colunas]
            larguras = [largura_util * x / sum(pesos) for x in pesos]
            t = Table(linhas, colWidths=larguras, repeatRows=1)
            t.setStyle(
                TableStyle(
                    [
                        ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                        ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ]
                )
            )
            historia.append(t)

    def rodape(canvas, documento):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.drawString(1.5 * cm, 0.8 * cm, f"{rel['semestre']} — dados agregados")
        canvas.drawRightString(pagina[0] - 1.5 * cm, 0.8 * cm, f"Página {documento.page}")
        canvas.restoreState()

    doc.build(historia, onFirstPage=rodape, onLaterPages=rodape)
    return buffer.getvalue()


GERADORES = {"xlsx": gerar_xlsx, "docx": gerar_docx, "pdf": gerar_pdf}
