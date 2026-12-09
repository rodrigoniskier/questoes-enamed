"""Leitura e validação da planilha de correção da leitura óptica (abas "Correção" e "Respostas").

A planilha não é confiável: tudo é validado aqui. O CPF só é lido para gerar o código
pseudonimizado e nunca é guardado nem devolvido.
"""

import hashlib
import re
from decimal import ROUND_HALF_UP, Decimal
from io import BytesIO

from .resultados.pseudonimo import codigo_cpf, codigo_estudante, normalizar_matricula

LIMITE_BYTES = 5 * 1024 * 1024
MAX_LINHAS = 400
MAX_QUESTOES = 100
NOTA_MAXIMA = Decimal("3.0")


class PlanilhaInvalida(Exception):
    """Erro de estrutura que impede qualquer análise; a mensagem é mostrada ao usuário."""


def _texto(valor):
    return "" if valor is None else " ".join(str(valor).split())


def _inteiro(valor):
    try:
        return int(str(valor).strip())
    except (TypeError, ValueError):
        return None


def _linhas(workbook, aba):
    if aba not in workbook.sheetnames:
        raise PlanilhaInvalida(f"A aba “{aba}” não foi encontrada na planilha.")
    return [list(linha) for linha in workbook[aba].iter_rows(values_only=True)]


def _achar_cabecalho(linhas, aba):
    for indice, linha in enumerate(linhas):
        if _texto(linha[0] if linha else None) == "Página PDF":
            return indice
    raise PlanilhaInvalida(f"Cabeçalho “Página PDF” não encontrado na aba “{aba}”.")


def arredondar(valor):
    return valor.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def calcular(respostas, gabarito, anuladas, nota_maxima=NOTA_MAXIMA):
    """Marcadas, acertos e nota. Questão anulada vale acerto para todos, mesmo em branco.

    Os demais brancos ficam fora do cálculo: nota = máxima × acertos ÷ (marcadas válidas + anuladas).
    """
    marcadas = sum(1 for r in respostas if r != "-")
    no_calculo = acertos = 0
    for numero, (resposta, correta) in enumerate(zip(respostas, gabarito, strict=True), start=1):
        if numero in anuladas:
            no_calculo += 1
            acertos += 1
        elif resposta != "-":
            no_calculo += 1
            acertos += resposta == correta
    nota = arredondar(nota_maxima * acertos / no_calculo) if no_calculo else Decimal("0.00")
    return {"marcadas": marcadas, "no_calculo": no_calculo, "acertos": acertos, "nota": nota}


def pre_analise(conteudo):
    """Lê a planilha sem gravar nada. Devolve estrutura da prova e sugestão de questões anuladas."""
    if len(conteudo) > LIMITE_BYTES:
        raise PlanilhaInvalida("O arquivo excede 5 MB.")
    if not conteudo.startswith(b"PK"):
        raise PlanilhaInvalida("Envie a planilha no formato .xlsx.")
    from openpyxl import load_workbook

    try:
        workbook = load_workbook(BytesIO(conteudo), read_only=True, data_only=True)
        correcao = _linhas(workbook, "Correção")
        respostas = _linhas(workbook, "Respostas")
    except PlanilhaInvalida:
        raise
    except Exception:
        raise PlanilhaInvalida(
            "Não foi possível ler a planilha. Verifique se o arquivo está íntegro."
        ) from None

    cab_r = _achar_cabecalho(respostas, "Respostas")
    cabecalho = [_texto(c) for c in respostas[cab_r]]
    colunas_q = [i for i, nome in enumerate(cabecalho) if re.fullmatch(r"Q\d{2,3}", nome)]
    numeros = [int(cabecalho[i][1:]) for i in colunas_q]
    if not colunas_q or numeros != list(range(1, len(numeros) + 1)) or len(numeros) > MAX_QUESTOES:
        raise PlanilhaInvalida("As colunas de questões (Q01, Q02, …) estão ausentes ou fora de ordem.")
    n_questoes = len(numeros)
    rotulos = {_texto(linha[0]): linha for linha in respostas[:cab_r] if linha}
    if "Gabarito PDF" not in rotulos:
        raise PlanilhaInvalida("A linha “Gabarito PDF” não foi encontrada na aba “Respostas”.")
    linha_gab = rotulos["Gabarito PDF"]
    gabarito = "".join(_texto(linha_gab[i]).upper() or "?" for i in colunas_q)
    codigo_prova = _texto(linha_gab[1])
    if "?" in gabarito or not re.fullmatch(r"[A-Z]+", gabarito):
        raise PlanilhaInvalida("O gabarito está incompleto ou contém valores que não são letras.")
    if not re.fullmatch(r"[0-9A-Za-z-]{6,20}", codigo_prova):
        raise PlanilhaInvalida(
            "O código da prova (célula ao lado de “Gabarito PDF”) está ausente ou inválido."
        )
    situacao = rotulos.get("Situação")
    sugeridas = []
    if situacao:
        sugeridas = [
            n for n, i in zip(numeros, colunas_q, strict=True) if _texto(situacao[i]) not in ("", "Válida")
        ]

    cab_c = _achar_cabecalho(correcao, "Correção")
    nomes_c = {_texto(c): i for i, c in enumerate(correcao[cab_c])}
    for exigido in ("Nome no cartão", "Turma"):
        if exigido not in nomes_c:
            raise PlanilhaInvalida(f"A coluna “{exigido}” não foi encontrada na aba “Correção”.")
    dados_c = {}
    for linha in correcao[cab_c + 1 :]:
        pagina = _texto(linha[0] if linha else None)
        if pagina:
            dados_c[pagina] = linha
    linhas_r = []
    for linha in respostas[cab_r + 1 :]:
        pagina = _texto(linha[0] if linha else None)
        if pagina:
            linhas_r.append((pagina, linha))
    if not linhas_r:
        raise PlanilhaInvalida("Nenhum cartão de resposta foi encontrado.")
    if len(linhas_r) > MAX_LINHAS:
        raise PlanilhaInvalida(f"A planilha tem mais de {MAX_LINHAS} cartões.")
    turmas = {_texto(v[nomes_c["Turma"]]) for v in dados_c.values() if _texto(v[nomes_c["Turma"]])}
    return {
        "codigo_prova": codigo_prova.upper(),
        "n_questoes": n_questoes,
        "gabarito": gabarito,
        "sugeridas": sugeridas,
        "turmas": sorted(turmas),
        "n_cartoes": len(linhas_r),
        "_correcao": dados_c,
        "_respostas": linhas_r,
        "_colunas": (colunas_q, nomes_c, cabecalho),
        "arquivo_sha256": hashlib.sha256(conteudo).hexdigest(),
    }


def analisar(estrutura, *, anuladas, n_alternativas, nota_maxima=NOTA_MAXIMA):
    """Valida cada cartão e calcula notas. Devolve (linhas_validas, erros, avisos, resumo)."""
    gabarito, n = estrutura["gabarito"], estrutura["n_questoes"]
    colunas_q, nomes_c, cabecalho = estrutura["_colunas"]
    col_marcadas = cabecalho.index("Marcadas") if "Marcadas" in cabecalho else None
    validas_letras = set("ABCDE"[:n_alternativas])
    erros, avisos, linhas, vistos = [], [], [], {}
    if any(not 1 <= a <= n for a in anuladas):
        raise PlanilhaInvalida(f"As questões anuladas devem estar entre 1 e {n}.")
    if set(gabarito) - validas_letras:
        raise PlanilhaInvalida("O gabarito usa letras fora das alternativas informadas.")
    divergencias = 0
    for pagina, linha in estrutura["_respostas"]:
        rotulo = f"Cartão {pagina}"
        origem = estrutura["_correcao"].get(pagina)
        if origem is None:
            erros.append(f"{rotulo}: não consta na aba “Correção”.")
            continue
        nome = _texto(origem[nomes_c["Nome no cartão"]])
        if not nome:
            erros.append(f"{rotulo}: nome ausente.")
            continue
        respostas = "".join((_texto(linha[i]).upper() or "-") for i in colunas_q)
        if len(respostas) != n or set(respostas) - validas_letras - {"-"}:
            erros.append(f"{rotulo}: há resposta fora das alternativas válidas.")
            continue
        cpf, rgm_bruto = (
            origem[nomes_c["CPF"]] if "CPF" in nomes_c else None,
            (origem[nomes_c["RGM"]] if "RGM" in nomes_c else None),
        )
        rgm = None
        if _texto(rgm_bruto):
            try:
                rgm = normalizar_matricula(re.sub(r"\.0$", "", _texto(rgm_bruto)))
            except ValueError:
                erros.append(f"{rotulo}: RGM inválido.")
                continue
        try:
            codigo = codigo_cpf(cpf) if _texto(cpf) else None
        except ValueError:
            erros.append(f"{rotulo}: CPF inválido.")
            continue
        if codigo is None:
            if rgm is None:
                erros.append(f"{rotulo}: sem CPF nem RGM para identificar o estudante.")
                continue
            codigo = codigo_estudante(rgm)
        if codigo in vistos:
            erros.append(f"{rotulo}: mesmo estudante do cartão {vistos[codigo]}.")
            continue
        vistos[codigo] = pagina
        conta = calcular(respostas, gabarito, set(anuladas), nota_maxima)
        marcadas_planilha = (
            _inteiro(linha[col_marcadas]) if col_marcadas is not None and col_marcadas < len(linha) else None
        )
        if marcadas_planilha is not None and marcadas_planilha != conta["marcadas"]:
            divergencias += 1
            avisos.append(
                f"{rotulo}: marcadas na planilha ({marcadas_planilha}) ≠ calculadas ({conta['marcadas']})."
            )
        linhas.append(
            {
                "pagina": pagina,
                "nome": nome,
                "codigo": codigo,
                "rgm": rgm,
                "respostas": respostas,
                "marcadas": conta["marcadas"],
                "acertos": conta["acertos"],
                "nota": str(conta["nota"]),
            }
        )
    notas = [Decimal(item["nota"]) for item in linhas]
    resumo = {
        "cartoes": len(estrutura["_respostas"]),
        "validos": len(linhas),
        "erros": len(erros),
        "divergencias": divergencias,
        "media": str(arredondar(sum(notas) / len(notas))) if notas else None,
        "anuladas": sorted(anuladas),
    }
    return linhas, erros, avisos, resumo
