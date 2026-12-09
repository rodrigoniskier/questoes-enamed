"""Desenha os gráficos do painel como PNG, no servidor, para entrar no PDF, no Word e no Excel.

Usa só o Pillow e a fonte Vera que acompanha o reportlab (cobre a acentuação do português).
O desenho segue a mesma especificação do painel (`graficos.py`): barras, linhas e dispersão, com
valores escritos, legenda e hachuras que não dependem só da cor.
"""

import math
import os
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

LARGURA = 1500
ESCALA = 2  # desenha em dobro e reduz, para suavizar as bordas
PALETA = ["#0072B2", "#E69F00", "#009E73", "#D55E00", "#CC79A7", "#56B4E9", "#8C8C00", "#444444"]
GRADE, TEXTO, EIXO = "#D9DEE3", "#142536", "#657789"


def _fonte(tamanho, negrito=False):
    import reportlab

    pasta = os.path.join(os.path.dirname(reportlab.__file__), "fonts")
    return ImageFont.truetype(os.path.join(pasta, "VeraBd.ttf" if negrito else "Vera.ttf"), tamanho * ESCALA)


def _fmt(valor, casas=None):
    if valor is None:
        return "—"
    if casas is None:
        casas = 0 if float(valor).is_integer() else 2
    return f"{valor:.{casas}f}".replace(".", ",")


def _quebrar(texto, fonte, largura, max_linhas=3):
    palavras, linhas, atual = str(texto).split(), [], ""
    for palavra in palavras:
        tentativa = f"{atual} {palavra}".strip()
        if fonte.getlength(tentativa) <= largura or not atual:
            atual = tentativa
        else:
            linhas.append(atual)
            atual = palavra
    linhas.append(atual)
    if len(linhas) > max_linhas:
        linhas = linhas[:max_linhas]
        linhas[-1] = linhas[-1][: max(1, len(linhas[-1]) - 1)] + "…"
    return linhas or [""]


def _escala_nice(minimo, maximo, alvo=5):
    """Limites e passo 'redondos' para o eixo de valores."""
    if maximo <= minimo:
        maximo = minimo + 1
    bruto = (maximo - minimo) / alvo
    potencia = 10 ** math.floor(math.log10(bruto))
    passo = next(m * potencia for m in (1, 2, 2.5, 5, 10) if m * potencia >= bruto)
    return minimo, math.ceil(round(maximo / passo, 9)) * passo, passo


def _hachura(img, caixa, indice, cor):
    """Padrão por série (liso, diagonais, pontilhado, verticais) para impressão em preto e branco."""
    x0, y0, x1, y1 = (int(v) for v in caixa)
    if x1 - x0 < 3 or y1 - y0 < 3 or indice % 4 == 0:
        return
    camada = Image.new("RGBA", (x1 - x0, y1 - y0), (0, 0, 0, 0))
    d = ImageDraw.Draw(camada)
    claro = (255, 255, 255, 150)
    passo = 12 * ESCALA
    largura_x, altura_y = camada.size
    if indice % 4 == 1:
        for k in range(-altura_y, largura_x, passo):
            d.line([(k, altura_y), (k + altura_y, 0)], fill=claro, width=3)
    elif indice % 4 == 2:
        for k in range(0, largura_x + altura_y, passo):
            d.line([(k, 0), (k - altura_y, altura_y)], fill=claro, width=3)
    else:
        for x in range(passo // 2, largura_x, passo):
            for y in range(passo // 2, altura_y, passo):
                d.ellipse([x - 2, y - 2, x + 2, y + 2], fill=claro)
    img.paste(camada, (x0, y0), camada)


def _legenda(d, series, x, y, largura, fonte, tipo):
    """Desenha a legenda em linhas e devolve a altura usada."""
    cursor_x, cursor_y, altura_linha = x, y, 30 * ESCALA
    for i, nome in enumerate(series):
        cor = (PALETA[0] if i == 0 else PALETA[3]) if tipo == "dispersao" else PALETA[i % len(PALETA)]
        w = fonte.getlength(nome) + 44 * ESCALA
        if cursor_x + w > x + largura and cursor_x > x:
            cursor_x, cursor_y = x, cursor_y + altura_linha
        if tipo == "dispersao" and i == 1:
            d.polygon(
                [
                    (cursor_x + 10 * ESCALA, cursor_y + 4 * ESCALA),
                    (cursor_x + 20 * ESCALA, cursor_y + 20 * ESCALA),
                    (cursor_x, cursor_y + 20 * ESCALA),
                ],
                fill=cor,
            )
        elif tipo == "dispersao":
            d.ellipse(
                [cursor_x, cursor_y + 4 * ESCALA, cursor_x + 16 * ESCALA, cursor_y + 20 * ESCALA], fill=cor
            )
        else:
            d.rectangle(
                [cursor_x, cursor_y + 4 * ESCALA, cursor_x + 18 * ESCALA, cursor_y + 20 * ESCALA], fill=cor
            )
        d.text((cursor_x + 26 * ESCALA, cursor_y), nome, font=fonte, fill=TEXTO)
        cursor_x += w
    return cursor_y + altura_linha - y


def _valores(spec):
    return [v for s in spec["series"] for v in s.get("valores", []) if v is not None]


def _limites(spec):
    eixo = spec["eixo"]
    dados = _valores(spec)
    minimo = eixo.get("min", 0)
    maximo = eixo.get("max")
    if maximo is None:
        maximo = (max(dados) if dados else 1) * 1.08
    return _escala_nice(minimo, maximo)


def _casas_passo(passo):
    return 0 if float(passo).is_integer() else (1 if round(passo * 10) == passo * 10 else 2)


def _barras(spec):
    fn, fb = _fonte(18), _fonte(21, True)
    rotulos, series = spec["rotulos"], spec["series"]
    horizontal = spec["horizontal"]
    minimo, maximo, passo = _limites(spec)
    casas = _casas_passo(passo)
    n, ns = len(rotulos), len(series)
    titulo_eixo = spec["eixo"].get("titulo", "")
    margem_dir = 40 * ESCALA
    # dimensionamento
    if horizontal:
        largura_rotulo = min(max((fn.getlength(r) for r in rotulos), default=0), 430 * ESCALA)
        esquerda = largura_rotulo + 30 * ESCALA
        linha_h = max(46 * ESCALA, (ns * 24 + 18) * ESCALA)
        area_h = max(linha_h * n, 220 * ESCALA)
        topo = 20 * ESCALA
        baixo = 78 * ESCALA
    else:
        esquerda = 90 * ESCALA
        area_h = 460 * ESCALA
        area_w_prev = LARGURA * ESCALA - esquerda - margem_dir
        cat_w = area_w_prev / max(n, 1)
        linhas_rotulo = max((len(_quebrar(r, fn, cat_w - 10 * ESCALA)) for r in rotulos), default=1)
        topo = 20 * ESCALA
        baixo = (linhas_rotulo * 26 + 56) * ESCALA
    largura_total = LARGURA * ESCALA
    legenda_h = 0
    if ns > 1:
        tmp = Image.new("RGB", (10, 10))
        legenda_h = (
            _legenda(
                ImageDraw.Draw(tmp),
                [s["nome"] for s in series],
                0,
                0,
                largura_total - 2 * 30 * ESCALA,
                fn,
                "barras",
            )
            + 10 * ESCALA
        )
    altura_total = int(topo + legenda_h + area_h + baixo)
    img = Image.new("RGB", (largura_total, altura_total), "white")
    d = ImageDraw.Draw(img)
    if ns > 1:
        _legenda(d, [s["nome"] for s in series], 30 * ESCALA, topo, largura_total - 60 * ESCALA, fn, "barras")
    y0 = topo + legenda_h
    x0, x1 = esquerda, largura_total - margem_dir
    y1 = y0 + area_h
    passos = int(round((maximo - minimo) / passo)) if passo else 1
    rotulo_valor = lambda v: _fmt(v, casas)  # noqa: E731
    mostrar_valores = n * ns <= 40

    def pos(v):
        return (v - minimo) / (maximo - minimo)

    for k in range(passos + 1):
        v = minimo + k * passo
        if horizontal:
            x = x0 + pos(v) * (x1 - x0)
            d.line([(x, y0), (x, y1)], fill=GRADE, width=ESCALA)
            texto = rotulo_valor(v)
            d.text((x - fn.getlength(texto) / 2, y1 + 8 * ESCALA), texto, font=fn, fill=EIXO)
        else:
            y = y1 - pos(v) * (y1 - y0)
            d.line([(x0, y), (x1, y)], fill=GRADE, width=ESCALA)
            texto = rotulo_valor(v)
            d.text((x0 - 10 * ESCALA - fn.getlength(texto), y - 11 * ESCALA), texto, font=fn, fill=EIXO)
    d.line([(x0, y0), (x0, y1)], fill=EIXO, width=ESCALA)
    d.line([(x0, y1), (x1, y1)], fill=EIXO, width=ESCALA)
    for i, rotulo in enumerate(rotulos):
        if horizontal:
            faixa = (y1 - y0) / n
            ini = y0 + i * faixa
            grupo_h = faixa * 0.78
            barra_h = grupo_h / ns
            for j, serie in enumerate(series):
                v = serie["valores"][i]
                if v is None:
                    continue
                by0 = ini + (faixa - grupo_h) / 2 + j * barra_h
                bx1 = x0 + pos(max(v, minimo)) * (x1 - x0)
                cor = PALETA[j % len(PALETA)]
                d.rectangle([x0, by0, bx1, by0 + barra_h - 2 * ESCALA], fill=cor)
                _hachura(img, (x0, by0, bx1, by0 + barra_h - 2 * ESCALA), j, cor)
                if mostrar_valores:
                    d.text((bx1 + 6 * ESCALA, by0 + barra_h / 2 - 11 * ESCALA), _fmt(v), font=fn, fill=TEXTO)
            linhas = _quebrar(rotulo, fn, esquerda - 40 * ESCALA, 2)
            ty = ini + faixa / 2 - len(linhas) * 13 * ESCALA
            for ln, linha in enumerate(linhas):
                d.text(
                    (x0 - 12 * ESCALA - fn.getlength(linha), ty + ln * 26 * ESCALA),
                    linha,
                    font=fn,
                    fill=TEXTO,
                )
        else:
            faixa = (x1 - x0) / n
            ini = x0 + i * faixa
            grupo_w = faixa * 0.78
            barra_w = grupo_w / ns
            for j, serie in enumerate(series):
                v = serie["valores"][i]
                if v is None:
                    continue
                bx0 = ini + (faixa - grupo_w) / 2 + j * barra_w
                by0 = y1 - pos(max(v, minimo)) * (y1 - y0)
                cor = PALETA[j % len(PALETA)]
                d.rectangle([bx0, by0, bx0 + barra_w - 2 * ESCALA, y1], fill=cor)
                _hachura(img, (bx0, by0, bx0 + barra_w - 2 * ESCALA, y1), j, cor)
                if mostrar_valores:
                    texto = _fmt(v)
                    d.text(
                        (bx0 + barra_w / 2 - fn.getlength(texto) / 2, by0 - 26 * ESCALA),
                        texto,
                        font=fn,
                        fill=TEXTO,
                    )
            for ln, linha in enumerate(_quebrar(rotulo, fn, faixa - 10 * ESCALA)):
                d.text(
                    (ini + faixa / 2 - fn.getlength(linha) / 2, y1 + 10 * ESCALA + ln * 26 * ESCALA),
                    linha,
                    font=fn,
                    fill=TEXTO,
                )
    if titulo_eixo:
        if horizontal:
            d.text(
                ((x0 + x1) / 2 - fb.getlength(titulo_eixo) / 2, y1 + 38 * ESCALA),
                titulo_eixo,
                font=fb,
                fill=TEXTO,
            )
        else:
            _texto_vertical(img, titulo_eixo, fb, 14 * ESCALA, (y0 + y1) / 2)
    return img


def _texto_vertical(img, texto, fonte, x, y_centro):
    largura = int(fonte.getlength(texto)) + 8
    faixa = Image.new("RGBA", (largura, 30 * ESCALA), (255, 255, 255, 0))
    ImageDraw.Draw(faixa).text((4, 0), texto, font=fonte, fill=TEXTO)
    girada = faixa.rotate(90, expand=True)
    img.paste(girada, (int(x), int(y_centro - girada.size[1] / 2)), girada)


def _linhas(spec):
    fn, fb = _fonte(18), _fonte(21, True)
    rotulos, series = spec["rotulos"], spec["series"]
    minimo, maximo, passo = _limites(spec)
    casas = _casas_passo(passo)
    n = len(rotulos)
    esquerda, direita, topo = 100 * ESCALA, 40 * ESCALA, 20 * ESCALA
    area_h, baixo = 460 * ESCALA, 80 * ESCALA
    largura_total = LARGURA * ESCALA
    tmp = Image.new("RGB", (10, 10))
    legenda_h = (
        _legenda(
            ImageDraw.Draw(tmp), [s["nome"] for s in series], 0, 0, largura_total - 60 * ESCALA, fn, "linhas"
        )
        + 10 * ESCALA
    )
    img = Image.new("RGB", (largura_total, int(topo + legenda_h + area_h + baixo)), "white")
    d = ImageDraw.Draw(img)
    _legenda(d, [s["nome"] for s in series], 30 * ESCALA, topo, largura_total - 60 * ESCALA, fn, "linhas")
    y0 = topo + legenda_h
    y1 = y0 + area_h
    x0, x1 = esquerda, largura_total - direita

    def py(v):
        return y1 - (v - minimo) / (maximo - minimo) * (y1 - y0)

    def px(i):
        return x0 + (x1 - x0) * (0.5 if n == 1 else 0.04 + 0.92 * i / (n - 1))

    for k in range(int(round((maximo - minimo) / passo)) + 1):
        v = minimo + k * passo
        d.line([(x0, py(v)), (x1, py(v))], fill=GRADE, width=ESCALA)
        texto = _fmt(v, casas)
        d.text((x0 - 10 * ESCALA - fn.getlength(texto), py(v) - 11 * ESCALA), texto, font=fn, fill=EIXO)
    d.line([(x0, y0), (x0, y1)], fill=EIXO, width=ESCALA)
    d.line([(x0, y1), (x1, y1)], fill=EIXO, width=ESCALA)
    for i, rotulo in enumerate(rotulos):
        d.text((px(i) - fn.getlength(str(rotulo)) / 2, y1 + 10 * ESCALA), str(rotulo), font=fn, fill=TEXTO)
    tracos = [(), (14, 8), (4, 6), (16, 6, 4, 6)]
    for j, serie in enumerate(series):
        cor = PALETA[j % len(PALETA)]
        pontos = [(px(i), py(v)) for i, v in enumerate(serie["valores"]) if v is not None]
        padrao = tracos[j % len(tracos)]
        for (xa, ya), (xb, yb) in zip(pontos, pontos[1:], strict=False):
            _segmento(d, xa, ya, xb, yb, cor, padrao)
        for xp, yp in pontos:
            r = 6 * ESCALA
            if j % 2 == 0:
                d.ellipse([xp - r, yp - r, xp + r, yp + r], fill=cor)
            else:
                d.polygon([(xp, yp - r), (xp + r, yp + r), (xp - r, yp + r)], fill=cor)
    if spec["eixo"].get("titulo"):
        _texto_vertical(img, spec["eixo"]["titulo"], fb, 14 * ESCALA, (y0 + y1) / 2)
    return img


def _segmento(d, xa, ya, xb, yb, cor, padrao):
    largura = 3 * ESCALA
    if not padrao:
        d.line([(xa, ya), (xb, yb)], fill=cor, width=largura)
        return
    comprimento = math.hypot(xb - xa, yb - ya)
    if comprimento == 0:
        return
    ux, uy = (xb - xa) / comprimento, (yb - ya) / comprimento
    posicao, i = 0.0, 0
    while posicao < comprimento:
        passo = padrao[i % len(padrao)] * ESCALA
        if i % 2 == 0:
            fim = min(posicao + passo, comprimento)
            d.line(
                [(xa + ux * posicao, ya + uy * posicao), (xa + ux * fim, ya + uy * fim)],
                fill=cor,
                width=largura,
            )
        posicao += passo
        i += 1


def _dispersao(spec):
    fn, fb = _fonte(18), _fonte(21, True)
    series = spec["series"]
    ex, ey = spec["eixo"]["x"], spec["eixo"]
    esquerda, direita, topo = 100 * ESCALA, 40 * ESCALA, 20 * ESCALA
    area_h, baixo = 560 * ESCALA, 90 * ESCALA
    largura_total = LARGURA * ESCALA
    tmp = Image.new("RGB", (10, 10))
    legenda_h = (
        _legenda(
            ImageDraw.Draw(tmp),
            [s["nome"] for s in series],
            0,
            0,
            largura_total - 60 * ESCALA,
            fn,
            "dispersao",
        )
        + 10 * ESCALA
    )
    img = Image.new("RGB", (largura_total, int(topo + legenda_h + area_h + baixo)), "white")
    d = ImageDraw.Draw(img)
    _legenda(d, [s["nome"] for s in series], 30 * ESCALA, topo, largura_total - 60 * ESCALA, fn, "dispersao")
    y0 = topo + legenda_h
    y1 = y0 + area_h
    x0, x1 = esquerda, largura_total - direita

    def px(v):
        return x0 + (v - ex["min"]) / (ex["max"] - ex["min"]) * (x1 - x0)

    def py(v):
        return y1 - (v - ey["min"]) / (ey["max"] - ey["min"]) * (y1 - y0)

    for k in range(11):
        v = ex["min"] + k * (ex["max"] - ex["min"]) / 10
        d.line([(px(v), y0), (px(v), y1)], fill=GRADE, width=ESCALA)
        texto = _fmt(v, 1)
        d.text((px(v) - fn.getlength(texto) / 2, y1 + 8 * ESCALA), texto, font=fn, fill=EIXO)
    for k in range(11):
        v = ey["min"] + k * (ey["max"] - ey["min"]) / 10
        d.line([(x0, py(v)), (x1, py(v))], fill=GRADE, width=ESCALA)
        texto = _fmt(v, 1)
        d.text((x0 - 10 * ESCALA - fn.getlength(texto), py(v) - 11 * ESCALA), texto, font=fn, fill=EIXO)
    d.line([(x0, py(0)), (x1, py(0))], fill=EIXO, width=2 * ESCALA)
    d.line([(x0, y0), (x0, y1)], fill=EIXO, width=ESCALA)
    d.line([(x0, y1), (x1, y1)], fill=EIXO, width=ESCALA)
    for j, serie in enumerate(series):
        cor = PALETA[0] if j == 0 else PALETA[3]
        for ponto in serie["pontos"]:
            xp, yp = px(ponto["x"]), py(ponto["y"])
            r = 8 * ESCALA
            if j == 0:
                d.ellipse([xp - r, yp - r, xp + r, yp + r], fill=cor)
            else:
                d.polygon([(xp, yp - r), (xp + r, yp + r), (xp - r, yp + r)], fill=cor)
        if j == 1 and len(serie["pontos"]) <= 25:
            for ponto in serie["pontos"]:
                d.text(
                    (px(ponto["x"]) + 10 * ESCALA, py(ponto["y"]) - 22 * ESCALA),
                    ponto["rotulo"],
                    font=fn,
                    fill=TEXTO,
                )
    d.text(
        ((x0 + x1) / 2 - fb.getlength(ex["titulo"]) / 2, y1 + 44 * ESCALA), ex["titulo"], font=fb, fill=TEXTO
    )
    _texto_vertical(img, ey["titulo"], fb, 14 * ESCALA, (y0 + y1) / 2)
    return img


DESENHISTAS = {"barras": _barras, "linhas": _linhas, "dispersao": _dispersao}


def desenhar(spec):
    """PNG (bytes) do gráfico descrito por `spec` (mesmo formato do painel)."""
    if spec["tipo"] not in DESENHISTAS or (spec["tipo"] != "dispersao" and not spec["rotulos"]):
        raise ValueError("Gráfico sem dados para desenhar.")
    imagem = DESENHISTAS[spec["tipo"]](spec)
    final = imagem.resize((imagem.width // ESCALA, imagem.height // ESCALA), Image.LANCZOS)
    buffer = BytesIO()
    final.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()
