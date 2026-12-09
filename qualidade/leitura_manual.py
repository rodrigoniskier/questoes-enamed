"""Leitura de planilhas de notas corrigidas à mão (colunas Turma, Nome, Nota)."""

import hashlib
import re
from decimal import Decimal, InvalidOperation
from io import BytesIO

from .leitura import LIMITE_BYTES, NOTA_MAXIMA, PlanilhaInvalida, _texto
from .resultados.pseudonimo import normalizar_nome

MAX_LINHAS = 500


def _nota(valor, nota_maxima=NOTA_MAXIMA):
    if valor is None or _texto(valor) == "":
        return None
    texto = _texto(valor).replace(",", ".")
    if not re.fullmatch(r"\d{1,2}(\.\d{1,3})?", texto):
        raise ValueError
    try:
        nota = Decimal(texto)
    except InvalidOperation:
        raise ValueError from None
    if not Decimal("0") <= nota <= nota_maxima:
        raise ValueError
    return nota.quantize(Decimal("0.01"))


def ler(conteudo, nota_maxima=NOTA_MAXIMA):
    """Devolve (linhas, erros, sha256). Cada linha: turma, nome, nota. Não grava nada."""
    if len(conteudo) > LIMITE_BYTES:
        raise PlanilhaInvalida("O arquivo excede 5 MB.")
    if not conteudo.startswith(b"PK"):
        raise PlanilhaInvalida("Envie a planilha no formato .xlsx.")
    from openpyxl import load_workbook

    try:
        workbook = load_workbook(BytesIO(conteudo), read_only=True, data_only=True)
        linhas = [list(r) for r in workbook[workbook.sheetnames[0]].iter_rows(values_only=True)]
    except Exception:
        raise PlanilhaInvalida(
            "Não foi possível ler a planilha. Verifique se o arquivo está íntegro."
        ) from None
    cab = next(
        (i for i, r in enumerate(linhas) if {"nome", "nota"} <= {_texto(c).casefold() for c in r}), None
    )
    if cab is None:
        raise PlanilhaInvalida("Não encontrei o cabeçalho com as colunas “Nome” e “Nota”.")
    cols = {_texto(c).casefold(): i for i, c in enumerate(linhas[cab])}
    erros, saida, vistos = [], [], set()
    for numero, linha in enumerate(linhas[cab + 1 :], start=cab + 2):
        nome = _texto(linha[cols["nome"]] if cols["nome"] < len(linha) else None)
        bruto = linha[cols["nota"]] if cols["nota"] < len(linha) else None
        if not nome and _texto(bruto) == "":
            continue
        turma = _texto(linha[cols["turma"]]) if "turma" in cols and cols["turma"] < len(linha) else ""
        rotulo = f"Linha {numero}"
        if len(normalizar_nome(nome)) < 5:
            erros.append(f"{rotulo}: nome ausente ou curto demais.")
            continue
        try:
            nota = _nota(bruto, nota_maxima)
        except ValueError:
            nota = None
        if nota is None:
            erros.append(f"{rotulo}: nota ausente ou fora do intervalo de 0 a {nota_maxima}.")
            continue
        chave = (turma, normalizar_nome(nome))
        if chave in vistos:
            erros.append(f"{rotulo}: estudante repetido na planilha.")
            continue
        vistos.add(chave)
        saida.append({"turma": turma[:10], "nome": nome, "nota": str(nota)})
    if not saida and not erros:
        raise PlanilhaInvalida("Nenhuma nota encontrada na planilha.")
    if len(saida) + len(erros) > MAX_LINHAS:
        raise PlanilhaInvalida(f"A planilha tem mais de {MAX_LINHAS} linhas.")
    return saida, erros, hashlib.sha256(conteudo).hexdigest()
