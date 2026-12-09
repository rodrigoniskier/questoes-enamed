import csv
import logging
import re

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import ValidationError
from django.db import connections
from django.db.models import Count
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.views.decorators.cache import never_cache

from questoes.models import Questao, Semestre

from . import classificacao, importador, leitura, services
from .auditoria import registrar_acesso
from .importador import ImportacaoRecusada
from .models import AcessoAuditoria, AvaliacaoChecklist, ClassificacaoQuestao, ItemMatriz, ObservacaoNaped
from .resultados.models import ImportacaoRegistro
from .routers import ALIAS_PRIVADO

logger = logging.getLogger(__name__)


def _protegida(permissao):
    def decorador(view):
        return never_cache(
            login_required(login_url=reverse_lazy("admin:login"))(
                permission_required(permissao, raise_exception=True)(view)
            )
        )

    return decorador


def _banco_privado_disponivel():
    try:
        connections[ALIAS_PRIVADO].ensure_connection()
    except Exception:  # diagnóstico sem expor caminhos ou mensagens internas
        return False
    return True


@_protegida("qualidade.ver_paineis_agregados")
def inicio(request):
    semestre = Semestre.objects.filter(ativo=True).order_by("-nome").first()
    por_status = {}
    if semestre:
        linhas = (
            Questao.objects.filter(componente__periodo__semestre=semestre)
            .values("status")
            .annotate(total=Count("pk"))
        )
        por_status = {linha["status"]: linha["total"] for linha in linhas}
    status = [(rotulo, por_status.get(codigo, 0)) for codigo, rotulo in Questao.STATUS_CHOICES]
    return render(
        request,
        "qualidade/inicio.html",
        {
            "semestre": semestre,
            "status": status,
            "total_questoes": sum(por_status.values()),
            "banco_privado_ok": _banco_privado_disponivel(),
        },
    )


def _semestre_escolhido(request):
    nome = request.GET.get("semestre", "").strip()
    consulta = Semestre.objects.all()
    if nome:
        return consulta.filter(nome=nome).first(), nome
    return consulta.filter(ativo=True).order_by("-nome").first(), nome


@_protegida("qualidade.ver_paineis_agregados")
def elaboracao(request):
    semestre, nome = _semestre_escolhido(request)
    dados = services.indicadores(semestre) if semestre else None
    return render(
        request,
        "qualidade/elaboracao.html",
        {
            "semestre": semestre,
            "semestre_invalido": bool(nome) and semestre is None,
            "semestres": Semestre.objects.all(),
            "dados": dados,
            "pode_exportar": request.user.has_perm("qualidade.exportar_agregado"),
        },
    )


@_protegida("qualidade.exportar_agregado")
def elaboracao_csv(request):
    semestre, nome = _semestre_escolhido(request)
    if semestre is None:
        raise Http404("Semestre não encontrado.")
    dados = services.indicadores(semestre)
    registrar_acesso(
        request.user, AcessoAuditoria.Acao.EXPORTAR_AGREGADO, "elaboracao", {"semestre": semestre.nome}
    )
    resposta = HttpResponse(content_type="text/csv; charset=utf-8")
    resposta["Content-Disposition"] = f'attachment; filename="elaboracao-{semestre.nome}.csv"'
    resposta.write("﻿")
    escritor = csv.writer(resposta, delimiter=";")
    escritor.writerow(["Indicador", "Categoria", "Quantidade", "Percentual"])
    for linha in dados["dificuldade"]:
        escritor.writerow(["Dificuldade prevista", linha["rotulo"], linha["total"], linha["pct"]])
    for linha in dados["revisao"]:
        escritor.writerow(["Situação da revisão", linha["rotulo"], linha["total"], linha["pct"]])
    for linha in dados["atrasos"]:
        escritor.writerow(
            ["Envios fora do prazo", linha["prova"], linha["atrasadas"] or 0, linha["pct_atrasadas"] or 0]
        )
    enc = dados["encaminhados"]
    escritor.writerow(["Ajustes encaminhados", "Reenviadas após orientação", enc["reenviadas"], enc["pct"]])
    return resposta


@_protegida("qualidade.gerenciar_classificacao")
def checklist_lista(request):
    semestre, nome = _semestre_escolhido(request)
    linhas = []
    if semestre:
        questoes = (
            Questao.objects.filter(componente__periodo__semestre=semestre)
            .select_related("componente")
            .order_by("componente__nome", "pk")
        )
        feitas = dict(
            AvaliacaoChecklist.objects.filter(questao__in=questoes)
            .values_list("questao_id")
            .annotate(n=Count("pk"))
        )
        for questao in questoes:
            linhas.append(
                {
                    "questao": questao,
                    "feitas": feitas.get(questao.pk, 0),
                    "total": services.criterios_aplicaveis(questao).count(),
                }
            )
    return render(
        request,
        "qualidade/checklist_lista.html",
        {
            "semestre": semestre,
            "semestre_invalido": bool(nome) and semestre is None,
            "semestres": Semestre.objects.all(),
            "linhas": linhas,
        },
    )


@_protegida("qualidade.gerenciar_classificacao")
def checklist_questao(request, pk):
    questao = get_object_or_404(
        Questao.objects.select_related("componente").prefetch_related("alternativas"), pk=pk
    )
    criterios = list(services.criterios_aplicaveis(questao))
    ve_observacoes = request.user.has_perm("qualidade.ver_observacoes_naped")
    erro = ""
    if request.method == "POST":
        respostas = {}
        for criterio in criterios:
            valor = request.POST.get(f"c{criterio.numero}", "")
            if valor:
                respostas[criterio.numero] = valor
        observacao = request.POST.get("observacao", "") if ve_observacoes else ""
        try:
            services.salvar_checklist(questao, request.user, respostas, observacao)
        except ValidationError as exc:
            erro = " ".join(exc.messages)
        else:
            messages.success(request, "Check list salvo.")
            return redirect("qualidade:checklist_questao", pk=questao.pk)
    atuais = {a.criterio_id: a.situacao for a in AvaliacaoChecklist.objects.filter(questao=questao)}
    itens = [
        {
            "criterio": c,
            "valor": request.POST.get(f"c{c.numero}", atuais.get(c.pk, "")) if erro else atuais.get(c.pk, ""),
        }
        for c in criterios
    ]
    observacoes = (
        ObservacaoNaped.objects.filter(questao=questao).select_related("autor") if ve_observacoes else []
    )
    return render(
        request,
        "qualidade/checklist_questao.html",
        {
            "questao": questao,
            "itens": itens,
            "situacoes": AvaliacaoChecklist.Situacao.choices,
            "ve_observacoes": ve_observacoes,
            "observacoes": observacoes,
            "erro": erro,
            "observacao_digitada": request.POST.get("observacao", "") if erro else "",
        },
    )


@_protegida("qualidade.gerenciar_classificacao")
def classificar_questao(request, pk):
    questao = get_object_or_404(
        Questao.objects.select_related("componente").prefetch_related("alternativas"), pk=pk
    )
    atual = ClassificacaoQuestao.objects.filter(questao=questao).first()
    erros, digitado = [], None
    if request.method == "POST":
        acao = request.POST.get("acao")
        try:
            if acao == "ia":
                classificacao.propor_ia(questao, request.user)
                messages.success(request, "Proposta da IA salva como rascunho. Revise e confirme.")
            else:
                dados = {
                    "processo": request.POST.get("processo", ""),
                    "dimensao": request.POST.get("dimensao", ""),
                    "justificativa": request.POST.get("justificativa", ""),
                    "area": request.POST.get("area", ""),
                    "competencia": request.POST.get("competencia", ""),
                    "cenario": request.POST.get("cenario", ""),
                    "dominios": request.POST.getlist("dominios"),
                }
                digitado = dados
                classificacao.salvar(questao, request.user, dados)
                messages.success(request, "Classificação confirmada.")
        except ValidationError as exc:
            erros = exc.messages
        else:
            return redirect("qualidade:classificar_questao", pk=questao.pk)
    if digitado is None and atual:
        digitado = {
            "processo": atual.processo,
            "dimensao": atual.dimensao,
            "justificativa": atual.justificativa,
            "area": atual.area.numero if atual.area else "",
            "competencia": atual.competencia.numero if atual.competencia else "",
            "cenario": atual.cenario.numero if atual.cenario else "",
            "dominios": [d.numero for d in atual.dominios.all()],
        }
    digitado = digitado or {}
    marcados = {_numero(n) for n in digitado.get("dominios", [])}
    catalogo = {t: list(ItemMatriz.objects.filter(tipo=t, ativo=True)) for t, _ in ItemMatriz.Tipo.choices}
    return render(
        request,
        "qualidade/classificar.html",
        {
            "questao": questao,
            "atual": atual,
            "erros": erros,
            "dados": digitado,
            "dominios_marcados": marcados,
            "processos": ClassificacaoQuestao.Processo.choices,
            "dimensoes": ClassificacaoQuestao.Dimensao.choices,
            "areas": catalogo["AREA"],
            "competencias": catalogo["COMPETENCIA"],
            "cenarios": catalogo["CENARIO"],
            "dominios": catalogo["DOMINIO"],
            "max_dominios": classificacao.MAX_DOMINIOS,
            "ia_configurada": bool(settings.GEMINI_API_KEY),
        },
    )


def _numero(valor):
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


def _numeros_anuladas(texto):
    numeros = set()
    for parte in re.split(r"[,\s;]+", (texto or "").strip()):
        if not parte:
            continue
        if not parte.isdigit() or not 1 <= int(parte) <= 100:
            raise ImportacaoRecusada("Questões anuladas: informe números de 1 a 100 separados por vírgula.")
        numeros.add(int(parte))
    return numeros


@_protegida("qualidade.administrar_importacoes")
def importar(request):
    erro = ""
    valores = {"semestre": "", "anuladas": "", "n_alternativas": "4", "tipo": "LEITURA"}
    semestres = Semestre.objects.all()
    if request.method == "POST":
        valores = {
            "semestre": request.POST.get("semestre", ""),
            "anuladas": request.POST.get("anuladas", ""),
            "n_alternativas": request.POST.get("n_alternativas", "4"),
            "tipo": request.POST.get("tipo", "LEITURA"),
        }
        arquivo = request.FILES.get("planilha")
        try:
            if not semestres.filter(nome=valores["semestre"]).exists():
                raise ImportacaoRecusada("Escolha um semestre válido.")
            if arquivo is None:
                raise ImportacaoRecusada("Escolha a planilha .xlsx.")
            if arquivo.size > leitura.LIMITE_BYTES:
                raise ImportacaoRecusada("O arquivo excede 5 MB.")
            if valores["tipo"] == "LEITURA":
                n_alt = _numero(valores["n_alternativas"])
                if n_alt is None:
                    raise ImportacaoRecusada("Informe o número de alternativas.")
                registro = importador.criar_previa(
                    request.user.get_username(),
                    arquivo.read(),
                    semestre=valores["semestre"],
                    anuladas=_numeros_anuladas(valores["anuladas"]),
                    n_alternativas=n_alt,
                )
            else:
                registro = importador.criar_previa_manual(
                    request.user.get_username(),
                    arquivo.read(),
                    semestre=valores["semestre"],
                    tipo=valores["tipo"],
                )
        except ImportacaoRecusada as exc:
            erro = str(exc)
        except Exception:
            logger.exception("Falha inesperada na pré-análise da importação")
            erro = "Não foi possível analisar a planilha. Nada foi gravado."
        else:
            return redirect("qualidade:importar_previa", pk=registro.pk)
    return render(
        request,
        "qualidade/importar.html",
        {
            "erro": erro,
            "valores": valores,
            "semestres": semestres,
            "ativo": Semestre.objects.filter(ativo=True).first(),
        },
    )


@_protegida("qualidade.administrar_importacoes")
def importar_previa(request, pk):
    registro = get_object_or_404(ImportacaoRegistro.objects.using(importador.ALIAS), pk=pk)
    erro = ""
    if request.method == "POST":
        if request.POST.get("acao") == "cancelar":
            importador.cancelar(pk)
            messages.success(request, "Importação cancelada. Nada foi gravado.")
            return redirect("qualidade:importar")
        try:
            registro, criado = importador.confirmar(pk, request.user.get_username())
        except ImportacaoRecusada as exc:
            erro = str(exc)
        except Exception:
            logger.exception("Falha ao confirmar a importação %s", pk)
            erro = "Não foi possível gravar a importação. Nada foi gravado; tente novamente."
        else:
            if criado:
                registrar_acesso(
                    request.user,
                    AcessoAuditoria.Acao.IMPORTAR,
                    "leitura-optica" if registro.tipo == "LEITURA" else "notas-manuais",
                    {"semestre": registro.semestre, "turma": registro.turma, "tipo": registro.tipo},
                )
            messages.success(request, "Importação confirmada.")
            return redirect("qualidade:importar_previa", pk=pk)
        registro = ImportacaoRegistro.objects.using(importador.ALIAS).get(pk=pk)
    r = registro.resumo
    return render(
        request,
        "qualidade/importar_previa.html",
        {
            "registro": registro,
            "r": r,
            "erro": erro,
            "diverge_anuladas": sorted(r.get("sugeridas", [])) != sorted(r.get("anuladas", [])),
            "pode_confirmar": registro.estado == "PREVIA" and not r.get("erros"),
        },
    )
