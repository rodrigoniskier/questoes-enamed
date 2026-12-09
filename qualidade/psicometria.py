"""Psicometria clássica por questão (dificuldade, discriminação, distratores) e confiabilidade (KR-20).

Convenção: respostas em branco contam como não acerto; questões anuladas ficam fora de tudo.
Funções puras sobre listas, sem acesso a banco, para facilitar os testes.
"""

from math import sqrt

GRUPO_EXTREMO = 0.27
LIMITE_DISTRATOR_POUCO_ESCOLHIDO = 5.0
CLASSES = ("Extremamente difícil", "Difícil", "Média", "Fácil", "Extremamente fácil")


def _pearson(x, y):
    n = len(x)
    if n < 2:
        return None
    mx, my = sum(x) / n, sum(y) / n
    sxx = sum((a - mx) ** 2 for a in x)
    syy = sum((b - my) ** 2 for b in y)
    if sxx == 0 or syy == 0:
        return None
    return sum((a - mx) * (b - my) for a, b in zip(x, y, strict=True)) / sqrt(sxx * syy)


def classe_dificuldade(p, cortes):
    """cortes: quatro valores crescentes entre 0 e 1 (p abaixo do 1º = extremamente difícil)."""
    for corte, nome in zip(cortes, CLASSES, strict=False):
        if p < corte:
            return nome
    return CLASSES[-1]


def analisar(gabarito, respostas, anuladas, cortes, discriminacao_minima, n_minimo):
    """Retorna {"itens": [...], "prova": {...}}; `respostas` é uma lista de strings ('-' = branco)."""
    n_itens = len(gabarito)
    alunos = len(respostas)
    letras = sorted(set(gabarito) | {r for resp in respostas for r in resp if r != "-"})
    validos = [i for i in range(n_itens) if (i + 1) not in anuladas]
    acertou = [[1 if resp[i] == gabarito[i] else 0 for i in range(n_itens)] for resp in respostas]
    totais = [sum(linha[i] for i in validos) for linha in acertou]
    ordem = sorted(range(alunos), key=lambda a: (-totais[a], a))
    k = max(1, round(GRUPO_EXTREMO * alunos)) if alunos else 0
    superior, inferior = ordem[:k], ordem[-k:] if k else []
    itens = []
    for i in range(n_itens):
        numero = i + 1
        if numero in anuladas:
            itens.append({"numero": numero, "anulada": True})
            continue
        p = sum(linha[i] for linha in acertou) / alunos if alunos else 0.0
        resto = [totais[a] - acertou[a][i] for a in range(alunos)]
        r = _pearson([acertou[a][i] for a in range(alunos)], resto)
        p_sup = sum(acertou[a][i] for a in superior) / k if k else 0.0
        p_inf = sum(acertou[a][i] for a in inferior) / k if k else 0.0
        distratores = []
        for letra in letras:

            def pct(grupo, letra=letra):
                return 100 * sum(1 for a in grupo if respostas[a][i] == letra) / len(grupo) if grupo else 0.0

            geral = pct(range(alunos))
            linha = {
                "letra": letra,
                "correta": letra == gabarito[i],
                "pct": geral,
                "pct_sup": pct(superior),
                "pct_inf": pct(inferior),
            }
            if not linha["correta"]:
                linha["pouco_escolhido"] = geral < LIMITE_DISTRATOR_POUCO_ESCOLHIDO
                linha["atrai_fortes"] = linha["pct_sup"] > linha["pct_inf"] and geral > 0
            distratores.append(linha)
        alertas = []
        if r is not None and r < 0:
            alertas.append("Discriminação negativa: revisar o gabarito ou a clareza do item")
        elif r is None or r < discriminacao_minima:
            alertas.append("Baixa discriminação")
        if any(d.get("atrai_fortes") for d in distratores):
            alertas.append("Há distrator que atrai o grupo forte")
        if sum(1 for d in distratores if d.get("pouco_escolhido")) >= 2:
            alertas.append("Distratores pouco funcionais")
        itens.append(
            {
                "numero": numero,
                "anulada": False,
                "gabarito": gabarito[i],
                "p": p,
                "classe": classe_dificuldade(p, cortes),
                "pct_branco": 100 * sum(1 for resp in respostas if resp[i] == "-") / alunos
                if alunos
                else 0.0,
                "r_pb": r,
                "d": p_sup - p_inf,
                "distratores": distratores,
                "alertas": alertas,
            }
        )
    k_itens = len(validos)
    media = sum(totais) / alunos if alunos else 0.0
    variancia = sum((t - media) ** 2 for t in totais) / alunos if alunos else 0.0
    kr20 = sem = None
    if alunos >= 2 and k_itens >= 2 and variancia > 0:
        soma_pq = sum(item["p"] * (1 - item["p"]) for item in itens if not item["anulada"])
        kr20 = (k_itens / (k_itens - 1)) * (1 - soma_pq / variancia)
        sem = sqrt(variancia) * sqrt(max(0.0, 1 - kr20))
    return {
        "itens": itens,
        "prova": {
            "alunos": alunos,
            "itens_validos": k_itens,
            "media_acertos": media,
            "desvio": sqrt(variancia),
            "kr20": kr20,
            "sem": sem,
            "amostra_pequena": alunos < n_minimo,
        },
    }
