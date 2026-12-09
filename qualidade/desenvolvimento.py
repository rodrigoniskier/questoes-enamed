"""Evidências agregadas que podem motivar ações do Plano de Desenvolvimento Docente.

Não há limiares embutidos: a lista só ordena os indicadores (piores primeiro) e mostra os números.
Cabe à coordenação/NAPED decidir se e como agir. Nada aqui identifica docentes.
"""

from . import services

MAX_POR_TEMA = 3


def sugestoes(semestre):
    dados = services.indicadores(semestre)
    itens = []
    criterios = [c for c in dados["checklist"] if c["pct_atende"] is not None]
    for c in sorted(criterios, key=lambda c: c["pct_atende"])[:MAX_POR_TEMA]:
        itens.append(
            {
                "tema": "CHECKLIST",
                "titulo": f"Critério {c['numero']} do check list",
                "indicador": (
                    f"Critério {c['numero']} ({c['texto'][:120]}): {c['pct_atende']}% das questões avaliadas atendem."
                ),
            }
        )
    atrasos = [a for a in dados["atrasos"] if a["pct_atrasadas"] is not None and a["atrasadas"]]
    for a in sorted(atrasos, key=lambda a: -a["pct_atrasadas"])[:MAX_POR_TEMA]:
        itens.append(
            {
                "tema": "PRAZOS",
                "titulo": f"Prazos de envio — {a['prova']}",
                "indicador": f"{a['prova']}: {a['atrasadas']} questões enviadas após o prazo ({a['pct_atrasadas']}%).",
            }
        )
    classif = dados["classificacao"]
    if classif["com_elaborador"]:
        itens.append(
            {
                "tema": "BLOOM",
                "titulo": "Classificação cognitiva (Bloom) pelos elaboradores",
                "indicador": (
                    f"Concordância entre o Bloom indicado pelo elaborador e o confirmado pelo NAPED: "
                    f"{classif['pct_elaborador']}% de {classif['com_elaborador']} questões."
                ),
            }
        )
    return itens
