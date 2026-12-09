"""Cruza a prova aplicada com o banco de questões e compara o previsto com o observado.

O vínculo usa o código impresso no cartão (`ProvaGerada.codigo`): a posição N da prova é a questão
N de `questao_ids`. Nada aqui depende de dados de estudantes além dos agregados da psicometria.
"""

from questoes.models import ProvaGerada, Questao

from . import psicometria, services
from .models import ClassificacaoQuestao, ConfiguracaoPsicometria, MetaBlueprint

# Ordem crescente de facilidade, alinhada às classes da psicometria (da mais difícil à mais fácil).
ORDEM_PREVISTA = {"ED": 0, "D": 1, "M": 2, "F": 3, "EF": 4}
CLASSE_PARA_PREVISTA = {
    nome: codigo for codigo, nome in zip(("ED", "D", "M", "F", "EF"), psicometria.CLASSES, strict=True)
}
DIFERENCA_ALERTA = 2


def localizar_questoes(codigo_prova, n_questoes):
    """Devolve (ids por posição, aviso). Registros de mesmo código devem ter a mesma seleção."""
    registros = list(ProvaGerada.objects.filter(codigo=codigo_prova))
    if not registros:
        return (
            None,
            "Nenhuma prova gerada pelo sistema tem este código; o vínculo com o banco não é possível.",
        )
    selecoes = {tuple(r.questao_ids) for r in registros}
    if len(selecoes) != 1:
        return None, "Há provas geradas com o mesmo código e seleções diferentes; vínculo não confiável."
    ids = list(selecoes.pop())
    if len(ids) != n_questoes:
        return None, f"A prova gerada tem {len(ids)} questões, mas a importada tem {n_questoes}."
    return ids, ""


def _percentuais(contagem, chaves):
    total = sum(contagem.get(c, 0) for c in chaves)
    return {c: (100 * contagem.get(c, 0) / total if total else 0.0) for c in chaves}


def montar(semestre, codigo_prova):
    grupo = services.carregar_grupo(semestre.nome, codigo_prova)
    if grupo is None:
        return None
    n = len(grupo["gabarito"])
    ids, aviso = localizar_questoes(codigo_prova, n)
    config = ConfiguracaoPsicometria.objects.filter(semestre=semestre).first()
    observado = {}
    if config:
        analise = psicometria.analisar(
            grupo["gabarito"],
            grupo["respostas"],
            grupo["anuladas"],
            config.cortes,
            float(config.discriminacao_minima),
            config.n_minimo,
        )
        observado = {item["numero"]: item for item in analise["itens"]}
    questoes = {}
    classificacoes = {}
    if ids:
        questoes = {q.pk: q for q in Questao.todos_objetos.filter(pk__in=ids).select_related("componente")}
        classificacoes = {
            c.questao_id: c
            for c in ClassificacaoQuestao.objects.filter(
                questao_id__in=ids, confirmado_em__isnull=False
            ).prefetch_related("complementos")
        }
    linhas = []
    for numero in range(1, n + 1):
        qid = ids[numero - 1] if ids else None
        questao = questoes.get(qid)
        item = observado.get(numero)
        classificacao = classificacoes.get(qid)
        classe = item["classe"] if item and not item["anulada"] else None
        prevista = questao.dificuldade_prevista if questao else ""
        divergente = False
        if prevista and classe:
            divergente = (
                abs(ORDEM_PREVISTA[prevista] - ORDEM_PREVISTA[CLASSE_PARA_PREVISTA[classe]])
                >= DIFERENCA_ALERTA
            )
        linhas.append(
            {
                "numero": numero,
                "questao": questao,
                "questao_id": qid,
                "prevista": prevista,
                "prevista_rotulo": questao.get_dificuldade_prevista_display() if questao and prevista else "",
                "classe": classe,
                "p": item["p"] if item and not item["anulada"] else None,
                "anulada": bool(item and item["anulada"]) or numero in grupo["anuladas"],
                "bloom_elaborador": questao.get_bloom_elaborador_display()
                if questao and questao.bloom_elaborador
                else "",
                "bloom_naped": classificacao.get_processo_display() if classificacao else "",
                "competencia": classificacao.competencia.numero
                if classificacao and classificacao.competencia
                else None,
                "complementos": [
                    (c.get_tipo_display(), f"{c.numero}. {c.texto[:60]}")
                    for c in classificacao.complementos.all()
                ]
                if classificacao
                else [],
                "divergente": divergente,
            }
        )
    previstas = {}
    observadas = {}
    blooms = {}
    for linha in linhas:
        if linha["anulada"]:
            continue
        if linha["prevista"]:
            previstas[linha["prevista"]] = previstas.get(linha["prevista"], 0) + 1
        if linha["classe"]:
            codigo = CLASSE_PARA_PREVISTA[linha["classe"]]
            observadas[codigo] = observadas.get(codigo, 0) + 1
        questao = linha["questao"]
        if questao and linha["questao_id"] in classificacoes:
            processo = classificacoes[linha["questao_id"]].processo
            blooms[processo] = blooms.get(processo, 0) + 1
    metas = MetaBlueprint.objects.filter(semestre=semestre).first()
    chaves_dif = ("EF", "F", "M", "D", "ED")
    chaves_bloom = tuple(c for c, _ in ClassificacaoQuestao.Processo.choices)
    rotulos_dif = dict(Questao.DIFICULDADE_PREVISTA_CHOICES)
    rotulos_bloom = dict(ClassificacaoQuestao.Processo.choices)
    p_prev, p_obs, p_bloom = (
        _percentuais(previstas, chaves_dif),
        _percentuais(observadas, chaves_dif),
        _percentuais(blooms, chaves_bloom),
    )
    meta_dif = (metas.dificuldade if metas else {}) or {}
    meta_bloom = (metas.bloom if metas else {}) or {}
    return {
        "linhas": linhas,
        "aviso_vinculo": aviso,
        "sem_psicometria": config is None,
        "dificuldade": [
            {"rotulo": rotulos_dif[c], "previsto": p_prev[c], "observado": p_obs[c], "meta": meta_dif.get(c)}
            for c in chaves_dif
        ],
        "bloom": [
            {"rotulo": rotulos_bloom[c], "naped": p_bloom[c], "meta": meta_bloom.get(c)} for c in chaves_bloom
        ],
        "n_classificadas": sum(blooms.values()),
        "n_divergentes": sum(1 for linha in linhas if linha["divergente"]),
    }
