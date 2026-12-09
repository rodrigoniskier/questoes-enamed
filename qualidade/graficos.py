"""Dados dos gráficos do painel (somente agregados), em um formato neutro que o navegador desenha.

Cada gráfico traz também a tabela equivalente (acessibilidade) e, quando faz sentido, o detalhe das
questões por categoria (clicar em uma barra). Nada aqui contém dado de estudante.
"""

import logging

from django.db import DatabaseError

from . import blueprint, desempenho, psicometria, services
from .models import ConfiguracaoPsicometria

logger = logging.getLogger(__name__)

EIXO_P = {"min": 0, "max": 1, "titulo": "Dificuldade média (p)"}
EIXO_PCT = {"min": 0, "max": 100, "titulo": "% das questões"}


def _grafico(
    id_, titulo, descricao, tipo, rotulos, series, eixo, colunas, linhas, *, horizontal=False, detalhes=None
):
    return {
        "id": id_,
        "titulo": titulo,
        "descricao": descricao,
        "tipo": tipo,
        "horizontal": horizontal,
        "rotulos": rotulos,
        "series": series,
        "eixo": eixo,
        "tabela": {"colunas": colunas, "linhas": linhas},
        "detalhes": detalhes or {},
    }


def _r(valor, casas):
    return None if valor is None else round(float(valor), casas)


def _elaboracao(semestre):
    linhas, total = services.situacao_revisao(semestre)
    if not total:
        return None
    return _grafico(
        "revisao",
        "Situação da revisão das questões",
        f"{total} questões do semestre, por situação na revisão.",
        "barras",
        [x["rotulo"] for x in linhas],
        [{"nome": "Questões", "valores": [x["total"] for x in linhas]}],
        {"min": 0, "titulo": "Questões"},
        ["Situação", "Questões", "% do total"],
        [[x["rotulo"], x["total"], _r(x["pct"], 1)] for x in linhas],
    )


def _checklist(semestre):
    criterios = [c for c in services.resumo_checklist(semestre) if c["pct_atende"] is not None]
    if not criterios:
        return None
    return _grafico(
        "checklist",
        "Check list: critérios atendidos",
        "Percentual de questões avaliadas que atendem cada critério do check list do NAPED.",
        "barras",
        [f"Critério {c['numero']}" for c in criterios],
        [{"nome": "% que atendem", "valores": [_r(c["pct_atende"], 1) for c in criterios]}],
        {"min": 0, "max": 100, "titulo": "% que atendem"},
        ["Critério", "Texto", "Atendem", "Não atendem", "% que atendem"],
        [[c["numero"], c["texto"], c["atende"], c["nao_atende"], _r(c["pct_atende"], 1)] for c in criterios],
        horizontal=True,
    )


def _blueprint_graficos(semestre, codigo):
    dados = blueprint.montar(semestre, codigo)
    if dados is None:
        return [], ""
    graficos = []
    dif = dados["dificuldade"]
    series = [{"nome": "Prevista pelo elaborador", "valores": [_r(x["previsto"], 1) for x in dif]}]
    if not dados["sem_psicometria"]:
        series.append({"nome": "Observada", "valores": [_r(x["observado"], 1) for x in dif]})
    if any(x["meta"] is not None for x in dif):
        series.append({"nome": "Meta", "valores": [_r(x["meta"], 1) for x in dif]})
    graficos.append(
        _grafico(
            "dificuldade",
            f"Dificuldade da prova {codigo}: prevista × observada",
            "Distribuição das questões por nível de dificuldade, com a meta quando definida.",
            "barras",
            [x["rotulo"] for x in dif],
            series,
            EIXO_PCT,
            ["Nível", *[s["nome"] for s in series]],
            [[x["rotulo"], *[s["valores"][i] for s in series]] for i, x in enumerate(dif)],
        )
    )
    bloom = dados["bloom"]
    series = [{"nome": "Confirmado pelo NAPED", "valores": [_r(x["naped"], 1) for x in bloom]}]
    if any(x["meta"] is not None for x in bloom):
        series.append({"nome": "Meta", "valores": [_r(x["meta"], 1) for x in bloom]})
    graficos.append(
        _grafico(
            "bloom",
            f"Processos cognitivos da prova {codigo}",
            f"{dados['n_classificadas']} questões com classificação confirmada.",
            "barras",
            [x["rotulo"] for x in bloom],
            series,
            EIXO_PCT,
            ["Processo", *[s["nome"] for s in series]],
            [[x["rotulo"], *[s["valores"][i] for s in series]] for i, x in enumerate(bloom)],
        )
    )
    return graficos, dados["aviso_vinculo"]


def _dispersao(semestre, codigo, config):
    grupo = services.carregar_grupo(semestre.nome, codigo)
    if grupo is None:
        return None
    resultado = psicometria.analisar(
        grupo["gabarito"],
        grupo["respostas"],
        grupo["anuladas"],
        config.cortes,
        float(config.discriminacao_minima),
        config.n_minimo,
    )
    ok, alerta, linhas = [], [], []
    for item in resultado["itens"]:
        if item["anulada"] or item["r_pb"] is None:
            continue
        ponto = {"x": _r(item["p"], 3), "y": _r(item["r_pb"], 3), "rotulo": f"Q{item['numero']}"}
        (alerta if item["alertas"] else ok).append(ponto)
        linhas.append([f"Q{item['numero']}", ponto["x"], ponto["y"], " | ".join(item["alertas"])])
    return _grafico(
        "dispersao",
        f"Dificuldade × discriminação (prova {codigo})",
        "Cada ponto é uma questão. Pontos com alerta pedem revisão; discriminação baixa ou negativa fica na parte de baixo.",
        "dispersao",
        [],
        [{"nome": "Sem alertas", "pontos": ok}, {"nome": "Com alertas", "pontos": alerta}],
        {
            "min": -1,
            "max": 1,
            "titulo": "Discriminação (r)",
            "x": {"min": 0, "max": 1, "titulo": "Dificuldade (p)"},
        },
        ["Questão", "Dificuldade (p)", "Discriminação (r)", "Alertas"],
        linhas,
    )


def _por_dimensao(semestre):
    itens, _, _, sem_vinculo = desempenho.itens_vinculados(semestre)
    if not itens:
        return [], sem_vinculo
    grupos = {"componente": {}, "competencia": {}, "bloom": {}}
    complementos = {}
    for item in itens:
        texto = f"Prova {item['prova']}, questão {item['numero']}: p = {item['p']:.2f}" + (
            f" ({item['classe']})" if item["classe"] else ""
        )
        linha = (item["p"], texto)
        grupos["componente"].setdefault(item["componente"], []).append(linha)
        if item["competencia"] is not None:
            grupos["competencia"].setdefault(f"Competência {item['competencia']}", []).append(linha)
        if item["bloom"]:
            grupos["bloom"].setdefault(item["bloom"], []).append(linha)
        for tipo, rotulo in item["complementos"]:
            complementos.setdefault(tipo, {}).setdefault(rotulo, []).append(linha)

    def montar(id_, titulo, acumulado, ordem=None):
        if not acumulado:
            return None
        chaves = sorted(acumulado, key=ordem) if ordem else sorted(acumulado)
        medias = [sum(p for p, _ in acumulado[k]) / len(acumulado[k]) for k in chaves]
        return _grafico(
            id_,
            titulo,
            "Clique em uma barra para ver as questões dessa categoria. Só entram questões vinculadas ao banco.",
            "barras",
            chaves,
            [{"nome": "p médio", "valores": [_r(m, 3) for m in medias]}],
            EIXO_P,
            ["Categoria", "Questões", "p médio"],
            [[k, len(acumulado[k]), _r(m, 3)] for k, m in zip(chaves, medias, strict=True)],
            horizontal=True,
            detalhes={k: [t for _, t in sorted(acumulado[k], key=lambda x: x[1])] for k in chaves},
        )

    graficos = [
        montar("componentes", "Dificuldade média por componente", grupos["componente"]),
        montar(
            "competencias",
            "Dificuldade média por competência (Portaria 478)",
            grupos["competencia"],
            lambda r: int(r.split()[1]),
        ),
        montar("bloom_p", "Dificuldade média por processo cognitivo", grupos["bloom"]),
    ]
    for tipo, acumulado in sorted(complementos.items()):
        graficos.append(montar(f"comp_{len(graficos)}", f"Dificuldade média: {tipo}", acumulado))
    return [g for g in graficos if g], sem_vinculo


def _turmas(semestre_nome, n_minimo):
    turmas, _ = desempenho.por_turma(semestre_nome)
    if not turmas:
        return None, []
    pequenas = [t["turma"] for t in turmas if n_minimo and t["n"] < n_minimo]
    grafico = _grafico(
        "turmas",
        "Nota por turma",
        "Média, mínimo e máximo da nota na leitura óptica (notas manuais não entram).",
        "barras",
        [f"{t['turma']} (n={t['n']})" for t in turmas],
        [
            {"nome": "Média", "valores": [_r(t["media"], 2) for t in turmas]},
            {"nome": "Mínimo", "valores": [_r(t["minimo"], 2) for t in turmas]},
            {"nome": "Máximo", "valores": [_r(t["maximo"], 2) for t in turmas]},
        ],
        {"min": 0, "titulo": "Nota"},
        ["Turma", "Estudantes", "Média", "Mínimo", "Máximo"],
        [[t["turma"], t["n"], _r(t["media"], 2), _r(t["minimo"], 2), _r(t["maximo"], 2)] for t in turmas],
    )
    return grafico, pequenas


def _evolucao():
    dados = desempenho.evolucao()
    if len(dados["semestres"]) < 2:
        return None
    return _grafico(
        "evolucao",
        "Evolução da dificuldade média por componente",
        "Dificuldade média (p) de cada componente nos semestres com prova importada e faixas definidas.",
        "linhas",
        dados["semestres"],
        [{"nome": x["componente"], "valores": [_r(v, 3) for v in x["valores"]]} for x in dados["linhas"]],
        EIXO_P,
        ["Componente", *dados["semestres"], "Variação (último)"],
        [[x["componente"], *[_r(v, 3) for v in x["valores"]], _r(x["variacao"], 3)] for x in dados["linhas"]],
    )


def dados(semestre, prova="", *, banco_privado_ok=True):
    resposta = {
        "semestre": semestre.nome,
        "provas": [],
        "prova": "",
        "avisos": [],
        "graficos": [],
    }
    graficos = resposta["graficos"]
    for construtor in (_elaboracao, _checklist):
        grafico = construtor(semestre)
        if grafico:
            graficos.append(grafico)
    if not banco_privado_ok:
        resposta["avisos"].append(
            "O banco de resultados está indisponível: os gráficos de provas não foram gerados."
        )
        return resposta
    try:
        _resultados(resposta, semestre, prova)
    except DatabaseError:
        logger.exception("Falha ao montar os gráficos de resultados")
        resposta["avisos"].append(
            "Não foi possível ler os resultados; os gráficos de provas não foram gerados."
        )
    return resposta


def _resultados(resposta, semestre, prova):
    grupos = services.grupos_de_prova(semestre.nome)
    config = ConfiguracaoPsicometria.objects.filter(semestre=semestre).first()
    if not grupos:
        resposta["avisos"].append("Nenhuma prova importada neste semestre.")
        return
    resposta["provas"] = [{"codigo": c, "turmas": [p.turma for p in ps]} for c, ps in grupos.items()]
    if prova and prova not in grupos:
        resposta["avisos"].append("Prova não encontrada neste semestre; mostrando a primeira.")
    codigo = prova if prova in grupos else next(iter(grupos))
    resposta["prova"] = codigo
    graficos = resposta["graficos"]
    try:
        extras, aviso = _blueprint_graficos(semestre, codigo)
    except ValueError as erro:
        extras, aviso = [], str(erro)
    graficos.extend(extras)
    if aviso:
        resposta["avisos"].append(f"Prova {codigo}: {aviso}")
    if config is None:
        resposta["avisos"].append(
            "As faixas da psicometria ainda não foram definidas: não há dificuldade observada, dispersão nem médias por dimensão."
        )
    else:
        try:
            dispersao = _dispersao(semestre, codigo, config)
        except ValueError:
            dispersao = None
        if dispersao:
            graficos.append(dispersao)
        por_dimensao, sem_vinculo = _por_dimensao(semestre)
        graficos.extend(por_dimensao)
        if sem_vinculo:
            resposta["avisos"].append(
                f"{sem_vinculo} questões sem vínculo com o banco de questões não entram nas médias por dimensão."
            )
        for cod, provas in grupos.items():
            try:
                grupo = services.carregar_grupo(semestre.nome, cod)
            except ValueError:
                continue
            if grupo and len(grupo["respostas"]) < config.n_minimo:
                resposta["avisos"].append(
                    f"Prova {cod}: {len(grupo['respostas'])} estudantes, abaixo do mínimo definido ({config.n_minimo}); "
                    "interpretar com cautela."
                )
    turmas, pequenas = _turmas(semestre.nome, config.n_minimo if config else 0)
    if turmas:
        graficos.append(turmas)
    if pequenas:
        resposta["avisos"].append(f"Turmas com poucos estudantes (abaixo do mínimo): {', '.join(pequenas)}.")
    evolucao = _evolucao()
    if evolucao:
        graficos.append(evolucao)
