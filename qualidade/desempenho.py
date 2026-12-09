"""Resultados agregados por componente, competência, Bloom e turma, e comparação entre semestres.

Só agregados: nenhuma função aqui devolve dados de estudantes. A dificuldade vem da psicometria
(p por questão) e depende do vínculo da prova com o banco de questões.
"""

from decimal import Decimal

from django.db.models import Avg, Count, Max, Min

from questoes.models import Semestre

from . import blueprint, services
from .models import ConfiguracaoPsicometria
from .resultados.models import ProvaAplicada, ResultadoManual, ResultadoProva


def _media(valores):
    return sum(valores) / len(valores) if valores else None


def _tabela(acumulado, ordem=None):
    linhas = [
        {"rotulo": rotulo, "questoes": len(ps), "p_medio": _media(ps)} for rotulo, ps in acumulado.items()
    ]
    return sorted(linhas, key=ordem or (lambda linha: linha["rotulo"]))


def itens_vinculados(semestre):
    """Questões não anuladas das provas do semestre, com o que se sabe do banco de questões.

    Devolve (itens, provas, total, sem_vinculo). Cada item traz a prova, o número, p, a classe e,
    quando há vínculo, componente, competência, Bloom e itens dos catálogos complementares.
    """
    itens = []
    sem_vinculo = total = provas = 0
    for codigo in services.grupos_de_prova(semestre.nome):
        dados = blueprint.montar(semestre, codigo)
        if dados is None:
            continue
        provas += 1
        for linha in dados["linhas"]:
            if linha["anulada"] or linha["p"] is None:
                continue
            total += 1
            if linha["questao"] is None:
                sem_vinculo += 1
                continue
            itens.append(
                {
                    "prova": codigo,
                    "numero": linha["numero"],
                    "p": linha["p"],
                    "classe": linha["classe"],
                    "componente": linha["questao"].componente.nome,
                    "competencia": linha["competencia"],
                    "bloom": linha["bloom_naped"],
                    "complementos": linha["complementos"],
                }
            )
    return itens, provas, total, sem_vinculo


def por_dimensao(semestre):
    """p médio por componente, competência e processo de Bloom, somando todas as provas do semestre."""
    if not ConfiguracaoPsicometria.objects.filter(semestre=semestre).exists():
        return None
    itens, provas, total, sem_vinculo = itens_vinculados(semestre)
    componentes, competencias, blooms, complementos = {}, {}, {}, {}
    for item in itens:
        componentes.setdefault(item["componente"], []).append(item["p"])
        if item["competencia"] is not None:
            competencias.setdefault(f"Competência {item['competencia']}", []).append(item["p"])
        for tipo, rotulo in item["complementos"]:
            complementos.setdefault(tipo, {}).setdefault(rotulo, []).append(item["p"])
        if item["bloom"]:
            blooms.setdefault(item["bloom"], []).append(item["p"])
    return {
        "provas": provas,
        "questoes": total,
        "sem_vinculo": sem_vinculo,
        "componentes": _tabela(componentes),
        "competencias": _tabela(competencias, lambda linha: int(linha["rotulo"].split()[1])),
        "blooms": _tabela(blooms),
        "complementos": {tipo: _tabela(acumulado) for tipo, acumulado in sorted(complementos.items())},
    }


def por_turma(semestre_nome):
    """Número de estudantes, média, mínimo e máximo da nota por turma (leitura óptica) e notas manuais."""
    linhas = []
    base = ResultadoProva.objects.using("resultados").filter(prova__semestre=semestre_nome)
    for item in (
        base.values("prova__turma")
        .annotate(n=Count("pk"), media=Avg("nota"), minimo=Min("nota"), maximo=Max("nota"))
        .order_by("prova__turma")
    ):
        linhas.append(
            {
                "turma": item["prova__turma"],
                "n": item["n"],
                "media": Decimal(item["media"]).quantize(Decimal("0.01")),
                "minimo": item["minimo"],
                "maximo": item["maximo"],
            }
        )
    manuais = {
        item["tipo"]: item["n"]
        for item in ResultadoManual.objects.using("resultados")
        .filter(semestre=semestre_nome)
        .values("tipo")
        .annotate(n=Count("pk"))
    }
    return linhas, manuais


def evolucao():
    """p médio por componente em cada semestre com prova importada e psicometria configurada."""
    nomes = sorted({p.semestre for p in ProvaAplicada.objects.using("resultados").only("semestre")})
    semestres = [s for s in Semestre.objects.filter(nome__in=nomes).order_by("nome")]
    por_semestre = {}
    for semestre in semestres:
        dados = por_dimensao(semestre)
        if dados:
            por_semestre[semestre.nome] = {
                linha["rotulo"]: linha["p_medio"] for linha in dados["componentes"]
            }
    colunas = list(por_semestre)
    componentes = sorted({c for valores in por_semestre.values() for c in valores})
    linhas = []
    for componente in componentes:
        valores = [por_semestre[s].get(componente) for s in colunas]
        variacao = None
        if len(colunas) >= 2 and valores[-1] is not None and valores[-2] is not None:
            variacao = valores[-1] - valores[-2]
        linhas.append({"componente": componente, "valores": valores, "variacao": variacao})
    return {"semestres": colunas, "linhas": linhas}
