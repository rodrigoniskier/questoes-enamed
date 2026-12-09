"""Alertas por limiar: comparam indicadores agregados do semestre com limites definidos pela coordenação.

Não há limiares embutidos. Indicador sem limiar não gera alerta; semestre sem limiar nenhum só mostra o aviso.
Nada aqui identifica docentes ou estudantes: os alertas falam de critérios, provas e componentes.
"""

import logging

from django.db import DatabaseError

from . import desempenho, psicometria, services
from .models import ConfiguracaoPsicometria, LimiaresAlerta

logger = logging.getLogger(__name__)


def _num(valor, casas=1):
    return f"{float(valor):.{casas}f}".replace(".", ",")


def _alerta(area, mensagem):
    return {"area": area, "mensagem": mensagem}


def _de_elaboracao(semestre, limiares):
    alertas = []
    dados = services.indicadores(semestre)
    if limiares.checklist_minimo_pct is not None:
        for c in dados["checklist"]:
            if c["pct_atende"] is not None and c["pct_atende"] < float(limiares.checklist_minimo_pct):
                alertas.append(
                    _alerta(
                        "Check list",
                        f"Critério {c['numero']}: {_num(c['pct_atende'])}% das questões avaliadas atendem "
                        f"(limiar {_num(limiares.checklist_minimo_pct)}%).",
                    )
                )
    if limiares.atraso_maximo_pct is not None:
        for a in dados["atrasos"]:
            if a["pct_atrasadas"] is not None and a["pct_atrasadas"] > float(limiares.atraso_maximo_pct):
                alertas.append(
                    _alerta(
                        "Prazos",
                        f"{a['prova']}: {_num(a['pct_atrasadas'])}% dos envios após o prazo "
                        f"(limiar {_num(limiares.atraso_maximo_pct)}%).",
                    )
                )
    classif = dados["classificacao"]
    minimo = limiares.concordancia_bloom_minima_pct
    if minimo is not None and classif["com_elaborador"] and classif["pct_elaborador"] < float(minimo):
        alertas.append(
            _alerta(
                "Bloom",
                f"Concordância elaborador × NAPED de {_num(classif['pct_elaborador'])}% em "
                f"{classif['com_elaborador']} questões (limiar {_num(minimo)}%).",
            )
        )
    return alertas


def _de_resultados(semestre, limiares, avisos):
    """KR-20 por prova e dificuldade média por componente; exigem as faixas da psicometria."""
    quer_kr = limiares.kr20_minimo is not None
    quer_p = limiares.p_medio_minimo is not None or limiares.p_medio_maximo is not None
    if not (quer_kr or quer_p):
        return []
    config = ConfiguracaoPsicometria.objects.filter(semestre=semestre).first()
    if config is None:
        avisos.append(
            "Os limiares de resultados dependem das faixas da psicometria, que ainda não foram definidas."
        )
        return []
    alertas = []
    if quer_kr:
        for codigo in services.grupos_de_prova(semestre.nome):
            try:
                grupo = services.carregar_grupo(semestre.nome, codigo)
            except ValueError as erro:
                avisos.append(f"Prova {codigo}: {erro}")
                continue
            prova = psicometria.analisar(
                grupo["gabarito"],
                grupo["respostas"],
                grupo["anuladas"],
                config.cortes,
                float(config.discriminacao_minima),
                config.n_minimo,
            )["prova"]
            if prova["kr20"] is None:
                avisos.append(f"Prova {codigo}: KR-20 indisponível; não foi comparado ao limiar.")
            elif prova["kr20"] < float(limiares.kr20_minimo):
                alertas.append(
                    _alerta(
                        "Confiabilidade",
                        f"Prova {codigo}: KR-20 de {_num(prova['kr20'], 3)} (limiar {_num(limiares.kr20_minimo, 3)}).",
                    )
                )
    if quer_p:
        dimensoes = desempenho.por_dimensao(semestre)
        for linha in (dimensoes or {}).get("componentes", []):
            p = linha["p_medio"]
            if limiares.p_medio_minimo is not None and p < float(limiares.p_medio_minimo):
                alertas.append(
                    _alerta(
                        "Dificuldade",
                        f"{linha['rotulo']}: p médio {_num(p, 3)}, abaixo do limiar {_num(limiares.p_medio_minimo, 3)}.",
                    )
                )
            if limiares.p_medio_maximo is not None and p > float(limiares.p_medio_maximo):
                alertas.append(
                    _alerta(
                        "Dificuldade",
                        f"{linha['rotulo']}: p médio {_num(p, 3)}, acima do limiar {_num(limiares.p_medio_maximo, 3)}.",
                    )
                )
    return alertas


def levantar(semestre, *, banco_privado_ok=True):
    """Devolve {"configurado", "limiares", "alertas", "avisos"}; nunca levanta por falha de leitura."""
    limiares = LimiaresAlerta.objects.filter(semestre=semestre).first()
    resposta = {"configurado": False, "limiares": [], "alertas": [], "avisos": []}
    if limiares is None or not limiares.definidos:
        resposta["avisos"].append("Nenhum limiar de alerta foi definido neste semestre; nada foi comparado.")
        return resposta
    resposta["configurado"] = True
    resposta["limiares"] = [
        (LimiaresAlerta._meta.get_field(c).verbose_name, getattr(limiares, c)) for c in limiares.definidos
    ]
    resposta["alertas"].extend(_de_elaboracao(semestre, limiares))
    if not banco_privado_ok:
        resposta["avisos"].append(
            "O banco de resultados está indisponível: alertas de resultados não foram avaliados."
        )
        return resposta
    try:
        resposta["alertas"].extend(_de_resultados(semestre, limiares, resposta["avisos"]))
    except DatabaseError:
        logger.exception("Falha ao avaliar alertas de resultados")
        resposta["avisos"].append(
            "Não foi possível ler os resultados; alertas de resultados não foram avaliados."
        )
    return resposta
