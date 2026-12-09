"""Indicadores de elaboração e revisão de questões (agregados, sem dados de estudantes)."""

from datetime import datetime

from django.db.models import Count
from django.utils import timezone

from pre_auditoria.models import DecisaoPreAuditoria
from questoes.models import Questao

from .models import PrazoEnvio

USOS_POR_PROVA = {
    PrazoEnvio.Tipo.INTEGRADA: ("INTEGRADA", "AMBAS"),
    PrazoEnvio.Tipo.REPOSICAO: ("REPOSICAO",),
}
COM_ORIENTACAO = ("APROVADA_SUGESTOES", "REPROVADA")


def _percentual(parte, total):
    return round(100 * parte / total, 1) if total else 0.0


def _fim_do_prazo(data_limite):
    fim = datetime.combine(data_limite, datetime.max.time())
    return timezone.make_aware(fim)


def atrasos(semestre):
    """Envios após o prazo, por prova. Questões sem data de envio são contadas à parte."""
    prazos = {p.tipo: p.data_limite for p in PrazoEnvio.objects.filter(semestre=semestre)}
    linhas = []
    for tipo, usos in USOS_POR_PROVA.items():
        questoes = Questao.objects.filter(componente__periodo__semestre=semestre, uso_prova__in=usos)
        total = questoes.count()
        prazo = prazos.get(tipo)
        sem_data = questoes.filter(enviada_em__isnull=True).count()
        atrasadas = None
        if prazo:
            atrasadas = questoes.filter(enviada_em__gt=_fim_do_prazo(prazo)).count()
        linhas.append(
            {
                "prova": tipo.label,
                "prazo": prazo,
                "total": total,
                "sem_data": sem_data,
                "atrasadas": atrasadas,
                "pct_atrasadas": _percentual(atrasadas, total - sem_data) if atrasadas is not None else None,
            }
        )
    return linhas


def distribuicao_dificuldade(semestre):
    questoes = Questao.objects.filter(componente__periodo__semestre=semestre)
    contagem = {
        linha["dificuldade_prevista"]: linha["n"]
        for linha in questoes.values("dificuldade_prevista").annotate(n=Count("pk"))
    }
    total = sum(contagem.values())
    linhas = [
        {
            "rotulo": rotulo,
            "total": contagem.get(codigo, 0),
            "pct": _percentual(contagem.get(codigo, 0), total),
        }
        for codigo, rotulo in Questao.DIFICULDADE_PREVISTA_CHOICES
    ]
    nao_informada = contagem.get("", 0)
    linhas.append(
        {"rotulo": "Não informada", "total": nao_informada, "pct": _percentual(nao_informada, total)}
    )
    return linhas, total


def situacao_revisao(semestre):
    questoes = Questao.objects.filter(componente__periodo__semestre=semestre)
    contagem = {linha["status"]: linha["n"] for linha in questoes.values("status").annotate(n=Count("pk"))}
    total = sum(contagem.values())
    return [
        {
            "rotulo": rotulo,
            "total": contagem.get(codigo, 0),
            "pct": _percentual(contagem.get(codigo, 0), total),
        }
        for codigo, rotulo in Questao.STATUS_CHOICES
    ], total


def ajustes_encaminhados(semestre):
    """Das questões que receberam orientação de ajustes/revisão, quantas foram reenviadas depois."""
    decisoes = DecisaoPreAuditoria.objects.filter(
        questao__componente__periodo__semestre=semestre
    ).values_list("questao_id", "acao", "criada_em")
    primeira_orientacao, reenvios = {}, {}
    for questao_id, acao, quando in decisoes:
        if acao in COM_ORIENTACAO:
            atual = primeira_orientacao.get(questao_id)
            if atual is None or quando < atual:
                primeira_orientacao[questao_id] = quando
    for questao_id, acao, quando in decisoes:
        inicio = primeira_orientacao.get(questao_id)
        if acao == "PENDENTE" and inicio is not None and quando > inicio:
            reenvios[questao_id] = True
    total = len(primeira_orientacao)
    return {"com_orientacao": total, "reenviadas": len(reenvios), "pct": _percentual(len(reenvios), total)}


def indicadores(semestre):
    dificuldade, total_dif = distribuicao_dificuldade(semestre)
    revisao, total_rev = situacao_revisao(semestre)
    return {
        "atrasos": atrasos(semestre),
        "dificuldade": dificuldade,
        "revisao": revisao,
        "total": total_rev,
        "encaminhados": ajustes_encaminhados(semestre),
        "checklist": resumo_checklist(semestre),
        "classificacao": resumo_classificacao(semestre),
    }


def criterios_aplicaveis(questao):
    """Critérios ativos que valem para o tipo da questão (TODOS + o específico do tipo)."""
    from .criterios import APLICACAO_POR_TIPO, TODOS
    from .models import CriterioChecklist

    especifico = APLICACAO_POR_TIPO.get(questao.tipo_questao)
    return CriterioChecklist.objects.filter(ativo=True, aplicacao__in=[TODOS, especifico])


def salvar_checklist(questao, usuario, respostas, observacao=""):
    """Grava o check list e a observação de forma atômica. `respostas` mapeia número → situação.

    Levanta ValidationError se houver critério fora do tipo da questão ou situação inválida.
    Critérios ausentes em `respostas` ficam sem avaliação.
    """
    from django.core.exceptions import ValidationError
    from django.db import transaction

    from .models import AvaliacaoChecklist, ObservacaoNaped

    validos = dict(AvaliacaoChecklist.Situacao.choices)
    criterios = {c.numero: c for c in criterios_aplicaveis(questao)}
    for numero, situacao in respostas.items():
        if numero not in criterios:
            raise ValidationError("Critério não se aplica a este tipo de questão.")
        if situacao not in validos:
            raise ValidationError("Situação inválida.")
    observacao = (observacao or "").strip()
    if len(observacao) > 5000:
        raise ValidationError("A observação deve ter no máximo 5.000 caracteres.")
    with transaction.atomic():
        for numero, situacao in respostas.items():
            AvaliacaoChecklist.objects.update_or_create(
                questao=questao,
                criterio=criterios[numero],
                defaults={"situacao": situacao, "avaliador": usuario},
            )
        if observacao:
            ObservacaoNaped.objects.create(questao=questao, texto=observacao, autor=usuario)


def resumo_checklist(semestre):
    """Por critério: quantas questões atendem, não atendem ou não se aplicam (entre as avaliadas)."""
    from .models import AvaliacaoChecklist, CriterioChecklist

    contagem = {}
    avaliacoes = AvaliacaoChecklist.objects.filter(questao__componente__periodo__semestre=semestre)
    for linha in avaliacoes.values("criterio_id", "situacao").annotate(n=Count("pk")):
        contagem.setdefault(linha["criterio_id"], {})[linha["situacao"]] = linha["n"]
    linhas = []
    for criterio in CriterioChecklist.objects.filter(ativo=True):
        c = contagem.get(criterio.pk, {})
        aplicadas = c.get("ATENDE", 0) + c.get("NAO_ATENDE", 0)
        linhas.append(
            {
                "numero": criterio.numero,
                "texto": criterio.texto,
                "atende": c.get("ATENDE", 0),
                "nao_atende": c.get("NAO_ATENDE", 0),
                "pct_atende": _percentual(c.get("ATENDE", 0), aplicadas) if aplicadas else None,
            }
        )
    return linhas


def resumo_classificacao(semestre):
    """Bloom confirmado pelo NAPED, concordância com o elaborador e concordância com a IA."""
    from .models import ClassificacaoQuestao

    confirmadas = ClassificacaoQuestao.objects.filter(
        questao__componente__periodo__semestre=semestre, confirmado_em__isnull=False
    ).select_related("questao")
    total = confirmadas.count()
    por_processo = {c: 0 for c, _ in ClassificacaoQuestao.Processo.choices}
    com_elaborador = iguais = com_ia = iguais_ia = 0
    for c in confirmadas:
        por_processo[c.processo] += 1
        if c.questao.bloom_elaborador:
            com_elaborador += 1
            iguais += c.questao.bloom_elaborador == c.processo
        if c.proposta_ia:
            com_ia += 1
            iguais_ia += c.proposta_ia.get("processo") == c.processo
    distribuicao = [
        {"rotulo": rotulo, "total": por_processo[codigo], "pct": _percentual(por_processo[codigo], total)}
        for codigo, rotulo in ClassificacaoQuestao.Processo.choices
    ]
    return {
        "total": total,
        "distribuicao": distribuicao,
        "com_elaborador": com_elaborador,
        "pct_elaborador": _percentual(iguais, com_elaborador),
        "com_ia": com_ia,
        "pct_ia": _percentual(iguais_ia, com_ia),
    }


def grupos_de_prova(semestre_nome):
    """Provas importadas do semestre, agrupadas pelo código impresso (mesmo gabarito, várias turmas)."""
    from .resultados.models import ProvaAplicada

    grupos = {}
    for prova in ProvaAplicada.objects.using("resultados").filter(semestre=semestre_nome).order_by("turma"):
        grupos.setdefault(prova.codigo_prova, []).append(prova)
    return grupos


def carregar_grupo(semestre_nome, codigo_prova):
    """Gabarito, respostas e anuladas do grupo. Anuladas divergentes entre turmas viram a união (e aviso)."""
    from .resultados.models import ResultadoProva

    provas = grupos_de_prova(semestre_nome).get(codigo_prova)
    if not provas:
        return None
    gabaritos = {p.gabarito for p in provas}
    if len(gabaritos) != 1:
        raise ValueError("As turmas deste código têm gabaritos diferentes.")
    conjuntos = [frozenset(p.anuladas) for p in provas]
    respostas = list(
        ResultadoProva.objects.using("resultados")
        .filter(prova__in=provas)
        .values_list("respostas", flat=True)
    )
    return {
        "gabarito": gabaritos.pop(),
        "respostas": respostas,
        "anuladas": set().union(*conjuntos),
        "anuladas_divergem": len(set(conjuntos)) > 1,
        "turmas": [p.turma for p in provas],
    }
