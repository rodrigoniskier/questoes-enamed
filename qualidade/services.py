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
    }
