"""Recalcula as notas já gravadas da leitura óptica com a regra vigente (anulada vale acerto).

Usa só o que a importação guardou: respostas, gabarito, anuladas e nota máxima da prova. Não toca em
nome, matrícula, código nem respostas. Cada prova é gravada de forma atômica; as notas manuais
(desbloqueados e reposição) não entram. Nada aqui devolve dado de estudante: só contagens e médias.
"""

import logging
from decimal import Decimal

from django.db import transaction

from .auditoria import registrar_acesso
from .importador import ALIAS
from .leitura import arredondar, calcular
from .models import AcessoAuditoria
from .resultados.models import ProvaAplicada

logger = logging.getLogger(__name__)


def _media(notas):
    return arredondar(sum(notas) / len(notas)) if notas else None


def _provas(semestre, codigo_prova):
    provas = ProvaAplicada.objects.using(ALIAS).filter(semestre=semestre)
    if codigo_prova:
        provas = provas.filter(codigo_prova=codigo_prova)
    return list(provas.order_by("turma", "codigo_prova"))


def _recalcular_prova(prova):
    """Devolve (resumo, linhas_a_gravar); resumo['erro'] explica uma prova que não pôde ser recalculada."""
    resumo = {
        "turma": prova.turma,
        "codigo_prova": prova.codigo_prova,
        "estudantes": 0,
        "alteradas": 0,
        "media_antes": None,
        "media_depois": None,
        "erro": "",
    }
    resultados = list(prova.resultados.using(ALIAS).all())
    resumo["estudantes"] = len(resultados)
    anuladas = {int(n) for n in prova.anuladas}
    if len(prova.gabarito) != prova.n_questoes or any(
        len(r.respostas) != prova.n_questoes for r in resultados
    ):
        resumo["erro"] = "Respostas e gabarito não têm o mesmo número de questões; prova ignorada."
        return resumo, []
    antes, depois, mudar = [], [], []
    for r in resultados:
        conta = calcular(r.respostas, prova.gabarito, anuladas, Decimal(prova.nota_maxima))
        antes.append(Decimal(r.nota))
        depois.append(conta["nota"])
        if (r.marcadas, r.acertos, Decimal(r.nota)) != (conta["marcadas"], conta["acertos"], conta["nota"]):
            r.marcadas, r.acertos, r.nota = conta["marcadas"], conta["acertos"], conta["nota"]
            mudar.append(r)
    resumo["alteradas"] = len(mudar)
    resumo["media_antes"], resumo["media_depois"] = _media(antes), _media(depois)
    return resumo, mudar


def recalcular(semestre, *, codigo_prova="", executar=False):
    """Simula (padrão) ou grava o recálculo. Levanta ValueError se o semestre não tiver prova importada."""
    provas = _provas(semestre, codigo_prova)
    if not provas:
        raise ValueError(
            "Nenhuma prova importada encontrada para esse semestre (e código de prova, se informado)."
        )
    resumos = []
    for prova in provas:
        resumo, mudar = _recalcular_prova(prova)
        if executar and mudar:
            with transaction.atomic(using=ALIAS):
                prova.resultados.using(ALIAS).bulk_update(
                    mudar, ["marcadas", "acertos", "nota"], batch_size=200
                )
        resumos.append(resumo)
    total = sum(r["alteradas"] for r in resumos)
    if executar:
        registrar_acesso(
            None,
            AcessoAuditoria.Acao.CONFIGURAR,
            "recalculo_notas",
            {
                "origem": "comando",
                "semestre": semestre,
                "provas": len(resumos),
                "alteradas": total,
                **({"codigo_prova": codigo_prova} if codigo_prova else {}),
            },
        )
        logger.info("Notas recalculadas: semestre=%s provas=%s alteradas=%s", semestre, len(resumos), total)
    return {"semestre": semestre, "provas": resumos, "alteradas": total, "executado": executar}
