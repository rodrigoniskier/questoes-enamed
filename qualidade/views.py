import csv
import logging
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connections, transaction
from django.db.models import Count
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.views.decorators.cache import never_cache

from questoes.models import Questao, Semestre

from . import (
    alertas,
    blueprint,
    classificacao,
    desempenho,
    desenvolvimento,
    graficos,
    importador,
    lacunas,
    leitura,
    psicometria,
    relatorio,
    relatorio_arquivos,
    services,
)
from .auditoria import registrar_acesso
from .importador import ImportacaoRecusada
from .models import (
    AcaoDesenvolvimento,
    AcessoAuditoria,
    AvaliacaoChecklist,
    ClassificacaoQuestao,
    ConfiguracaoProva,
    ConfiguracaoPsicometria,
    ItemMatriz,
    LimiaresAlerta,
    MetaBlueprint,
    ObservacaoNaped,
)
from .resultados.models import ImportacaoRegistro, ResultadoManual, ResultadoProva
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
                    "complementos": request.POST.getlist("complementos"),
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
            "complementos": [c.pk for c in atual.complementos.all()],
        }
    digitado = digitado or {}
    marcados = {_numero(n) for n in digitado.get("dominios", [])}
    complementos_marcados = {_numero(n) for n in digitado.get("complementos", [])}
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
            "complementos_marcados": complementos_marcados,
            "complementares": [
                (rotulo, catalogo[tipo])
                for tipo, rotulo in ItemMatriz.Tipo.choices
                if tipo in ItemMatriz.COMPLEMENTARES and catalogo[tipo]
            ],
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
    semestres = Semestre.objects.all()
    ativo = semestres.filter(ativo=True).first()
    padrao_alt = (importador.parametros_prova(ativo.nome)[1] if ativo else None) or 4
    valores = {"semestre": "", "anuladas": "", "n_alternativas": str(padrao_alt), "tipo": "LEITURA"}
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


def _analise_psicometrica(request):
    """Resolve semestre, configuração e grupo escolhido; devolve (contexto parcial, resultado ou None)."""
    semestre, nome = _semestre_escolhido(request)
    contexto = {
        "semestre": semestre,
        "semestres": Semestre.objects.all(),
        "semestre_invalido": bool(nome) and semestre is None,
        "pode_configurar": request.user.has_perm("qualidade.gerenciar_configuracao"),
        "pode_exportar": request.user.has_perm("qualidade.exportar_agregado"),
        "config": None,
        "grupos": {},
        "codigo": "",
        "erro": "",
    }
    if semestre is None:
        return contexto, None
    contexto["config"] = ConfiguracaoPsicometria.objects.filter(semestre=semestre).first()
    contexto["grupos"] = {
        c: [p.turma for p in ps] for c, ps in services.grupos_de_prova(semestre.nome).items()
    }
    codigo = request.GET.get("prova", "") or next(iter(contexto["grupos"]), "")
    contexto["codigo"] = codigo
    if contexto["config"] is None or not codigo:
        return contexto, None
    try:
        grupo = services.carregar_grupo(semestre.nome, codigo)
    except ValueError as exc:
        contexto["erro"] = str(exc)
        return contexto, None
    if grupo is None:
        contexto["erro"] = "Prova não encontrada neste semestre."
        return contexto, None
    config = contexto["config"]
    resultado = psicometria.analisar(
        grupo["gabarito"],
        grupo["respostas"],
        grupo["anuladas"],
        config.cortes,
        float(config.discriminacao_minima),
        config.n_minimo,
    )
    resultado["grupo"] = grupo
    return contexto, resultado


@_protegida("qualidade.ver_paineis_agregados")
def psicometria_painel(request):
    contexto, resultado = _analise_psicometrica(request)
    contexto["resultado"] = resultado
    return render(request, "qualidade/psicometria.html", contexto)


@_protegida("qualidade.exportar_agregado")
def psicometria_csv(request):
    contexto, resultado = _analise_psicometrica(request)
    if resultado is None:
        raise Http404("Análise indisponível.")
    registrar_acesso(
        request.user,
        AcessoAuditoria.Acao.EXPORTAR_AGREGADO,
        "psicometria",
        {"semestre": contexto["semestre"].nome, "prova": contexto["codigo"]},
    )
    resposta = HttpResponse(content_type="text/csv; charset=utf-8")
    resposta["Content-Disposition"] = 'attachment; filename="psicometria.csv"'
    resposta.write("﻿")
    escritor = csv.writer(resposta, delimiter=";")
    escritor.writerow(
        [
            "Questão",
            "Gabarito",
            "Dificuldade (p)",
            "Classe",
            "% em branco",
            "Discriminação (r)",
            "Índice D",
            "Alertas",
        ]
    )
    for item in resultado["itens"]:
        if item["anulada"]:
            escritor.writerow([item["numero"], "", "", "Anulada", "", "", "", ""])
            continue
        r = "" if item["r_pb"] is None else f"{item['r_pb']:.3f}"
        escritor.writerow(
            [
                item["numero"],
                item["gabarito"],
                f"{item['p']:.3f}",
                item["classe"],
                f"{item['pct_branco']:.1f}",
                r,
                f"{item['d']:.3f}",
                " | ".join(item["alertas"]),
            ]
        )
    return resposta


@_protegida("qualidade.gerenciar_configuracao")
def psicometria_configurar(request):
    semestre, nome = _semestre_escolhido(request)
    if semestre is None:
        raise Http404("Semestre não encontrado.")
    atual = ConfiguracaoPsicometria.objects.filter(semestre=semestre).first()
    erro = ""
    campos = ("corte_1", "corte_2", "corte_3", "corte_4", "discriminacao_minima", "n_minimo")
    valores = {c: (str(getattr(atual, c)) if atual else "") for c in campos}
    if request.method == "POST":
        valores = {c: request.POST.get(c, "").strip().replace(",", ".") for c in campos}
        try:
            numeros = [Decimal(valores[c]) for c in campos[:5]]
            n_min = int(valores["n_minimo"])
        except (InvalidOperation, ValueError):
            erro = "Preencha todos os campos com números."
        else:
            cortes = numeros[:4]
            if not (Decimal(0) < cortes[0] < cortes[1] < cortes[2] < cortes[3] < Decimal(1)):
                erro = "Os quatro cortes devem ser crescentes, entre 0 e 1 (exclusive)."
            elif not Decimal(0) <= numeros[4] < Decimal(1):
                erro = "A discriminação mínima deve estar entre 0 e 1."
            elif not 2 <= n_min <= 1000:
                erro = "O mínimo de estudantes deve estar entre 2 e 1000."
        if not erro:
            ConfiguracaoPsicometria.objects.update_or_create(
                semestre=semestre,
                defaults={
                    "corte_1": numeros[0],
                    "corte_2": numeros[1],
                    "corte_3": numeros[2],
                    "corte_4": numeros[3],
                    "discriminacao_minima": numeros[4],
                    "n_minimo": n_min,
                    "atualizado_por": request.user.get_username(),
                },
            )
            registrar_acesso(
                request.user, AcessoAuditoria.Acao.CONFIGURAR, "psicometria", {"semestre": semestre.nome}
            )
            messages.success(request, "Configuração salva.")
            return redirect(f"{reverse('qualidade:psicometria')}?semestre={semestre.nome}")
    return render(
        request,
        "qualidade/psicometria_configurar.html",
        {"semestre": semestre, "valores": valores, "erro": erro},
    )


@_protegida("qualidade.ver_paineis_agregados")
def blueprint_painel(request):
    semestre, nome = _semestre_escolhido(request)
    contexto = {
        "semestre": semestre,
        "semestres": Semestre.objects.all(),
        "semestre_invalido": bool(nome) and semestre is None,
        "pode_configurar": request.user.has_perm("qualidade.gerenciar_configuracao"),
        "grupos": {},
        "codigo": "",
        "dados": None,
        "erro": "",
    }
    if semestre:
        contexto["grupos"] = {
            c: [p.turma for p in ps] for c, ps in services.grupos_de_prova(semestre.nome).items()
        }
        contexto["codigo"] = request.GET.get("prova", "") or next(iter(contexto["grupos"]), "")
        if contexto["codigo"]:
            try:
                contexto["dados"] = blueprint.montar(semestre, contexto["codigo"])
            except ValueError as exc:
                contexto["erro"] = str(exc)
            if contexto["dados"] is None and not contexto["erro"]:
                contexto["erro"] = "Prova não encontrada neste semestre."
    return render(request, "qualidade/blueprint.html", contexto)


DIF_CHAVES = ("EF", "F", "M", "D", "ED")
BLOOM_CHAVES = tuple(c for c, _ in ClassificacaoQuestao.Processo.choices)


def _ler_metas(post, prefixo, chaves):
    """Lê percentuais opcionais; se algum for informado, todos devem somar 100."""
    brutos = {c: post.get(f"{prefixo}_{c}", "").strip().replace(",", ".") for c in chaves}
    if not any(brutos.values()):
        return {}
    metas = {}
    for chave, texto in brutos.items():
        try:
            valor = Decimal(texto or "0")
        except InvalidOperation:
            raise ValueError("Use apenas números nas metas.") from None
        if not Decimal(0) <= valor <= Decimal(100):
            raise ValueError("Cada meta deve estar entre 0 e 100.")
        metas[chave] = float(valor)
    if abs(sum(metas.values()) - 100) > 0.01:
        raise ValueError("As metas de cada grupo devem somar 100%.")
    return metas


@_protegida("qualidade.gerenciar_configuracao")
def blueprint_metas(request):
    semestre, _ = _semestre_escolhido(request)
    if semestre is None:
        raise Http404("Semestre não encontrado.")
    atual = MetaBlueprint.objects.filter(semestre=semestre).first()
    erro = ""
    dif = dict(atual.dificuldade) if atual else {}
    bloom = dict(atual.bloom) if atual else {}
    if request.method == "POST":
        try:
            dif = _ler_metas(request.POST, "dif", DIF_CHAVES)
            bloom = _ler_metas(request.POST, "bloom", BLOOM_CHAVES)
        except ValueError as exc:
            erro = str(exc)
            dif = {c: request.POST.get(f"dif_{c}", "") for c in DIF_CHAVES}
            bloom = {c: request.POST.get(f"bloom_{c}", "") for c in BLOOM_CHAVES}
        else:
            MetaBlueprint.objects.update_or_create(
                semestre=semestre,
                defaults={"dificuldade": dif, "bloom": bloom, "atualizado_por": request.user.get_username()},
            )
            registrar_acesso(
                request.user, AcessoAuditoria.Acao.CONFIGURAR, "metas-blueprint", {"semestre": semestre.nome}
            )
            messages.success(request, "Metas salvas.")
            return redirect(f"{reverse('qualidade:blueprint')}?semestre={semestre.nome}")
    rotulos_dif = dict(Questao.DIFICULDADE_PREVISTA_CHOICES)
    rotulos_bloom = dict(ClassificacaoQuestao.Processo.choices)
    return render(
        request,
        "qualidade/blueprint_metas.html",
        {
            "semestre": semestre,
            "erro": erro,
            "campos_dif": [(c, rotulos_dif[c], dif.get(c, "")) for c in DIF_CHAVES],
            "campos_bloom": [(c, rotulos_bloom[c], bloom.get(c, "")) for c in BLOOM_CHAVES],
        },
    )


def _fmt(valor):
    return "" if valor is None else f"{valor:.3f}"


@_protegida("qualidade.ver_paineis_agregados")
def resultados_painel(request):
    semestre, nome = _semestre_escolhido(request)
    contexto = {
        "semestre": semestre,
        "semestres": Semestre.objects.all(),
        "semestre_invalido": bool(nome) and semestre is None,
        "pode_exportar": request.user.has_perm("qualidade.exportar_agregado"),
        "dados": None,
        "turmas": [],
        "manuais": {},
    }
    if semestre:
        contexto["dados"] = desempenho.por_dimensao(semestre)
        contexto["turmas"], contexto["manuais"] = desempenho.por_turma(semestre.nome)
    return render(request, "qualidade/resultados.html", contexto)


@_protegida("qualidade.exportar_agregado")
def resultados_csv(request):
    semestre, _ = _semestre_escolhido(request)
    if semestre is None:
        raise Http404("Semestre não encontrado.")
    dados = desempenho.por_dimensao(semestre)
    turmas, _ = desempenho.por_turma(semestre.nome)
    registrar_acesso(
        request.user, AcessoAuditoria.Acao.EXPORTAR_AGREGADO, "resultados", {"semestre": semestre.nome}
    )
    resposta = HttpResponse(content_type="text/csv; charset=utf-8")
    resposta["Content-Disposition"] = f'attachment; filename="resultados-{semestre.nome}.csv"'
    resposta.write("﻿")
    escritor = csv.writer(resposta, delimiter=";")
    escritor.writerow(
        ["Dimensão", "Categoria", "Questões / estudantes", "Dificuldade média (p) / nota média"]
    )
    for chave, rotulo in (
        ("componentes", "Componente"),
        ("competencias", "Competência"),
        ("blooms", "Bloom"),
    ):
        for linha in (dados or {}).get(chave, []):
            escritor.writerow([rotulo, linha["rotulo"], linha["questoes"], _fmt(linha["p_medio"])])
    for tipo, linhas in ((dados or {}).get("complementos") or {}).items():
        for linha in linhas:
            escritor.writerow([tipo, linha["rotulo"], linha["questoes"], _fmt(linha["p_medio"])])
    for turma in turmas:
        escritor.writerow(["Turma", turma["turma"], turma["n"], turma["media"]])
    return resposta


@_protegida("qualidade.ver_paineis_agregados")
def evolucao_painel(request):
    return render(
        request,
        "qualidade/evolucao.html",
        {
            "dados": desempenho.evolucao(),
            "pode_exportar": request.user.has_perm("qualidade.exportar_agregado"),
        },
    )


@_protegida("qualidade.exportar_agregado")
def evolucao_csv(request):
    dados = desempenho.evolucao()
    registrar_acesso(request.user, AcessoAuditoria.Acao.EXPORTAR_AGREGADO, "evolucao", {})
    resposta = HttpResponse(content_type="text/csv; charset=utf-8")
    resposta["Content-Disposition"] = 'attachment; filename="evolucao-por-componente.csv"'
    resposta.write("﻿")
    escritor = csv.writer(resposta, delimiter=";")
    escritor.writerow(["Componente", *dados["semestres"], "Variação no último semestre"])
    for linha in dados["linhas"]:
        escritor.writerow(
            [linha["componente"], *[_fmt(v) for v in linha["valores"]], _fmt(linha["variacao"])]
        )
    return resposta


def _celula_segura(valor):
    """Evita que o Excel execute fórmulas em textos digitados por terceiros."""
    texto = str(valor)
    return "'" + texto if texto[:1] in "=+-@\t\r" else texto


@_protegida("qualidade.exportar_identificado")
def exportar_notas(request):
    if not request.user.has_perm("qualidade.ver_dados_identificados"):
        raise PermissionDenied
    semestre, nome = _semestre_escolhido(request)
    if request.method != "POST":
        return render(
            request,
            "qualidade/exportar_notas.html",
            {"semestre": semestre, "semestres": Semestre.objects.all()},
        )
    semestre = Semestre.objects.filter(nome=request.POST.get("semestre", "")).first()
    if semestre is None:
        raise Http404("Semestre não encontrado.")
    base = "resultados"
    linhas = []
    for r in (
        ResultadoProva.objects.using(base)
        .filter(prova__semestre=semestre.nome)
        .select_related("prova", "estudante")
    ):
        linhas.append((r.prova.turma, "LEITURA", r.estudante.nome, r.estudante.matricula or "", r.nota))
    for m in ResultadoManual.objects.using(base).filter(semestre=semestre.nome).select_related("estudante"):
        linhas.append((m.turma, m.tipo, m.estudante.nome, m.estudante.matricula or "", m.nota))
    linhas.sort(key=lambda linha: (linha[0], linha[2]))
    registrar_acesso(
        request.user,
        AcessoAuditoria.Acao.EXPORTAR_IDENTIFICADO,
        "notas",
        {"semestre": semestre.nome, "linhas": len(linhas)},
    )
    resposta = HttpResponse(content_type="text/csv; charset=utf-8")
    resposta["Content-Disposition"] = f'attachment; filename="notas-{semestre.nome}.csv"'
    resposta["Cache-Control"] = "no-store"
    resposta.write("﻿")
    escritor = csv.writer(resposta, delimiter=";")
    escritor.writerow(["Turma", "Tipo", "Nome", "Matrícula", "Nota"])
    for turma, tipo, nome_estudante, matricula, nota in linhas:
        escritor.writerow([_celula_segura(turma), tipo, _celula_segura(nome_estudante), matricula, nota])
    return resposta


@_protegida("qualidade.ver_paineis_agregados")
def desenvolvimento_painel(request):
    semestre, nome = _semestre_escolhido(request)
    acoes = AcaoDesenvolvimento.objects.filter(semestre=semestre) if semestre else []
    return render(
        request,
        "qualidade/desenvolvimento.html",
        {
            "semestre": semestre,
            "semestres": Semestre.objects.all(),
            "semestre_invalido": bool(nome) and semestre is None,
            "acoes": acoes,
            "sugestoes": desenvolvimento.sugestoes(semestre) if semestre else [],
            "pode_gerenciar": request.user.has_perm("qualidade.gerenciar_classificacao"),
        },
    )


_CAMPOS_ACAO = ("tema", "titulo", "descricao", "indicador_origem", "publico", "responsavel", "prazo")


def _ler_acao(post):
    valores = {c: post.get(c, "").strip() for c in _CAMPOS_ACAO}
    if valores["tema"] not in AcaoDesenvolvimento.Tema.values:
        raise ValueError("Escolha o tema da ação.")
    if not 5 <= len(valores["titulo"]) <= 160:
        raise ValueError("O título deve ter entre 5 e 160 caracteres.")
    for campo, limite in (
        ("indicador_origem", 300),
        ("publico", 160),
        ("responsavel", 160),
        ("descricao", 4000),
    ):
        if len(valores[campo]) > limite:
            raise ValueError(f"O campo {campo.replace('_', ' ')} excede {limite} caracteres.")
    if valores["prazo"]:
        try:
            valores["prazo"] = date.fromisoformat(valores["prazo"])
        except ValueError as exc:
            raise ValueError("Informe o prazo como data válida.") from exc
    else:
        valores["prazo"] = None
    return valores


@_protegida("qualidade.gerenciar_classificacao")
def desenvolvimento_acao(request, pk=None):
    semestre, _ = _semestre_escolhido(request)
    acao = get_object_or_404(AcaoDesenvolvimento, pk=pk) if pk else None
    if acao:
        semestre = acao.semestre
    if semestre is None:
        raise Http404("Semestre não encontrado.")
    erro = ""
    valores = {c: (getattr(acao, c) if acao else request.GET.get(c, "")) or "" for c in _CAMPOS_ACAO}
    if acao and acao.prazo:
        valores["prazo"] = acao.prazo.isoformat()
    situacao = acao.situacao if acao else AcaoDesenvolvimento.Situacao.PLANEJADA
    if request.method == "POST":
        valores = {c: request.POST.get(c, "").strip() for c in _CAMPOS_ACAO}
        situacao = request.POST.get("situacao", situacao)
        try:
            lidos = _ler_acao(request.POST)
            if situacao not in AcaoDesenvolvimento.Situacao.values:
                raise ValueError("Situação inválida.")
        except ValueError as exc:
            erro = str(exc)
        else:
            if acao is None:
                acao = AcaoDesenvolvimento(semestre=semestre, criado_por=request.user.get_username())
            for campo, valor in lidos.items():
                setattr(acao, campo, valor)
            acao.situacao = situacao
            acao.save()
            registrar_acesso(
                request.user,
                AcessoAuditoria.Acao.CONFIGURAR,
                "plano_desenvolvimento",
                {"semestre": semestre.nome},
            )
            messages.success(request, "Ação salva.")
            return redirect(f"{reverse('qualidade:desenvolvimento')}?semestre={semestre.nome}")
    return render(
        request,
        "qualidade/desenvolvimento_acao.html",
        {
            "semestre": semestre,
            "acao": acao,
            "valores": valores,
            "situacao": situacao,
            "temas": AcaoDesenvolvimento.Tema.choices,
            "situacoes": AcaoDesenvolvimento.Situacao.choices,
            "erro": erro,
        },
    )


@_protegida("qualidade.gerenciar_configuracao")
def catalogo_matriz(request):
    """Catálogo editável: áreas, competências, cenários, domínios, competências DCN, eixos e tarefas."""
    erro = ""
    tipo = request.POST.get("tipo") or request.GET.get("tipo") or "DCN"
    if tipo not in ItemMatriz.Tipo.values:
        raise Http404("Tipo de item inválido.")
    if request.method == "POST":
        acao = request.POST.get("acao")
        try:
            if acao == "lote":
                criados, atualizados = _gravar_lote(tipo, request.POST.get("lote", ""))
                mensagem = f"{criados} itens criados e {atualizados} atualizados."
            elif acao == "alternar":
                item = get_object_or_404(ItemMatriz, pk=_numero(request.POST.get("item")), tipo=tipo)
                item.ativo = not item.ativo
                item.save(update_fields=["ativo"])
                mensagem = "Item ativado." if item.ativo else "Item desativado."
            else:
                raise ValueError("Ação inválida.")
        except ValueError as exc:
            erro = str(exc)
        else:
            registrar_acesso(request.user, AcessoAuditoria.Acao.CONFIGURAR, "catalogo_matriz", {"tipo": tipo})
            messages.success(request, mensagem)
            return redirect(f"{reverse('qualidade:catalogo')}?tipo={tipo}")
    return render(
        request,
        "qualidade/catalogo.html",
        {
            "tipo": tipo,
            "tipos": ItemMatriz.Tipo.choices,
            "itens": ItemMatriz.objects.filter(tipo=tipo),
            "lote": request.POST.get("lote", ""),
            "erro": erro,
        },
    )


def _gravar_lote(tipo, texto):
    """Cada linha: `número;texto`. Cria ou atualiza o texto de itens; tudo ou nada."""
    entradas = {}
    for numero_linha, linha in enumerate(texto.splitlines(), start=1):
        if not linha.strip():
            continue
        numero, separador, conteudo = linha.partition(";")
        numero, conteudo = numero.strip(), conteudo.strip()
        if not separador or not numero.isdigit() or not 1 <= int(numero) <= 999 or not conteudo:
            raise ValueError(f"Linha {numero_linha}: use o formato número;texto (número de 1 a 999).")
        if len(conteudo) > 1500:
            raise ValueError(f"Linha {numero_linha}: texto acima de 1.500 caracteres.")
        if int(numero) in entradas:
            raise ValueError(f"Linha {numero_linha}: número {numero} repetido.")
        entradas[int(numero)] = conteudo
    if not entradas:
        raise ValueError("Informe ao menos um item, um por linha, no formato número;texto.")
    if len(entradas) > 200:
        raise ValueError("Informe no máximo 200 itens por vez.")
    criados = atualizados = 0
    with transaction.atomic():
        for numero, conteudo in entradas.items():
            _, criado = ItemMatriz.objects.update_or_create(
                tipo=tipo, numero=numero, defaults={"texto": conteudo}
            )
            criados += criado
            atualizados += not criado
    return criados, atualizados


@_protegida("qualidade.gerenciar_configuracao")
def configuracao_prova(request):
    semestre, _ = _semestre_escolhido(request)
    if semestre is None:
        raise Http404("Semestre não encontrado.")
    atual = ConfiguracaoProva.objects.filter(semestre=semestre).first()
    valores = {
        "nota_maxima": str(atual.nota_maxima) if atual else "",
        "n_alternativas": str(atual.n_alternativas or "") if atual else "",
    }
    erro = ""
    if request.method == "POST":
        valores = {c: request.POST.get(c, "").strip().replace(",", ".") for c in valores}
        try:
            nota = Decimal(valores["nota_maxima"])
            if not Decimal(0) < nota <= Decimal(10) or nota != nota.quantize(Decimal("0.01")):
                raise ValueError
        except (InvalidOperation, ValueError):
            erro = "Informe a nota máxima maior que 0 e até 10, com no máximo duas casas decimais."
        n_alt = None
        if not erro and valores["n_alternativas"]:
            if valores["n_alternativas"] not in ("3", "4", "5"):
                erro = "O número de alternativas deve ser 3, 4 ou 5 (ou deixe em branco)."
            else:
                n_alt = int(valores["n_alternativas"])
        if not erro:
            ConfiguracaoProva.objects.update_or_create(
                semestre=semestre,
                defaults={
                    "nota_maxima": nota,
                    "n_alternativas": n_alt,
                    "atualizado_por": request.user.get_username(),
                },
            )
            registrar_acesso(
                request.user,
                AcessoAuditoria.Acao.CONFIGURAR,
                "configuracao_prova",
                {"semestre": semestre.nome},
            )
            messages.success(request, "Parâmetros da prova salvos. Valem para novas importações.")
            return redirect(f"{reverse('qualidade:configuracao_prova')}?semestre={semestre.nome}")
    return render(
        request,
        "qualidade/configuracao_prova.html",
        {"semestre": semestre, "semestres": Semestre.objects.all(), "valores": valores, "erro": erro},
    )


@_protegida("qualidade.ver_paineis_agregados")
def alertas_painel(request):
    semestre, nome = _semestre_escolhido(request)
    resultado = None
    if semestre:
        resultado = alertas.levantar(semestre, banco_privado_ok=_banco_privado_disponivel())
    return render(
        request,
        "qualidade/alertas.html",
        {
            "semestre": semestre,
            "semestres": Semestre.objects.all(),
            "semestre_invalido": bool(nome) and semestre is None,
            "pode_configurar": request.user.has_perm("qualidade.gerenciar_configuracao"),
            "resultado": resultado,
        },
    )


def _ler_limiar(texto, nome, maximo):
    """Lê um limiar opcional (vazio = sem limiar); aceita vírgula decimal e até três casas."""
    if not texto:
        return None
    try:
        valor = Decimal(texto)
    except InvalidOperation:
        raise ValueError(f"{nome}: use apenas números.") from None
    if (
        not valor.is_finite()
        or not Decimal(0) <= valor <= maximo
        or valor != valor.quantize(Decimal("0.001"))
    ):
        raise ValueError(f"{nome}: informe um valor entre 0 e {maximo}, com no máximo três casas decimais.")
    return valor


@_protegida("qualidade.gerenciar_configuracao")
def alertas_configurar(request):
    semestre, _ = _semestre_escolhido(request)
    if semestre is None:
        raise Http404("Semestre não encontrado.")
    atual = LimiaresAlerta.objects.filter(semestre=semestre).first()
    campos = LimiaresAlerta.CAMPOS
    valores = {c: (str(getattr(atual, c)) if atual and getattr(atual, c) is not None else "") for c in campos}
    erro = ""
    if request.method == "POST":
        valores = {c: request.POST.get(c, "").strip().replace(",", ".") for c in campos}
        lidos = {}
        try:
            for c in campos:
                maximo = Decimal(100) if c in LimiaresAlerta.PERCENTUAIS else Decimal(1)
                lidos[c] = _ler_limiar(valores[c], LimiaresAlerta._meta.get_field(c).verbose_name, maximo)
            minimo, maximo_p = lidos["p_medio_minimo"], lidos["p_medio_maximo"]
            if minimo is not None and maximo_p is not None and minimo >= maximo_p:
                raise ValueError("A dificuldade média mínima deve ser menor que a máxima.")
        except ValueError as exc:
            erro = str(exc)
        if not erro:
            LimiaresAlerta.objects.update_or_create(
                semestre=semestre, defaults={**lidos, "atualizado_por": request.user.get_username()}
            )
            registrar_acesso(
                request.user, AcessoAuditoria.Acao.CONFIGURAR, "limiares_alerta", {"semestre": semestre.nome}
            )
            messages.success(request, "Limiares salvos.")
            return redirect(f"{reverse('qualidade:alertas')}?semestre={semestre.nome}")
    return render(
        request,
        "qualidade/alertas_configurar.html",
        {
            "semestre": semestre,
            "semestres": Semestre.objects.all(),
            "erro": erro,
            "campos": [
                {"nome": c, "rotulo": LimiaresAlerta._meta.get_field(c).verbose_name, "valor": valores[c]}
                for c in campos
            ],
        },
    )


@_protegida("qualidade.ver_paineis_agregados")
def lacunas_painel(request):
    semestre, nome = _semestre_escolhido(request)
    itens = []
    if semestre:
        itens = lacunas.levantar(semestre, banco_privado_ok=_banco_privado_disponivel())
    return render(
        request,
        "qualidade/lacunas.html",
        {
            "semestre": semestre,
            "semestres": Semestre.objects.all(),
            "semestre_invalido": bool(nome) and semestre is None,
            "itens": itens,
            "resumo": lacunas.resumo(itens),
            "pode_configurar": request.user.has_perm("qualidade.gerenciar_configuracao"),
        },
    )


@_protegida("qualidade.exportar_agregado")
def relatorio_exportar(request):
    """Relatório do semestre (completo ou por seções) em xlsx, docx ou pdf; só dados agregados."""
    semestre, nome = _semestre_escolhido(request)
    if request.method == "POST":
        semestre = Semestre.objects.filter(nome=request.POST.get("semestre", "")).first()
    if request.method != "POST" or semestre is None:
        return render(
            request,
            "qualidade/relatorio.html",
            {
                "semestre": semestre,
                "semestres": Semestre.objects.all(),
                "semestre_invalido": request.method == "POST" or (bool(nome) and semestre is None),
                "secoes": [(k, v[0]) for k, v in relatorio.SECOES.items()],
                "formatos": list(relatorio_arquivos.FORMATOS),
            },
            status=404 if request.method == "POST" else 200,
        )
    formato = request.POST.get("formato", "")
    chaves = (
        list(relatorio.SECOES) if request.POST.get("escopo") == "completo" else request.POST.getlist("secoes")
    )
    if formato not in relatorio_arquivos.FORMATOS or not chaves or not set(chaves) <= set(relatorio.SECOES):
        messages.error(request, "Escolha o formato e ao menos uma seção, ou o relatório completo.")
        return redirect(f"{reverse('qualidade:relatorio')}?semestre={semestre.nome}")
    try:
        dados = relatorio.montar(semestre, chaves, banco_privado_ok=_banco_privado_disponivel())
        conteudo = relatorio_arquivos.GERADORES[formato](dados)
    except Exception:
        logger.exception("Falha ao gerar o relatório %s do semestre %s", formato, semestre.nome)
        messages.error(request, "Não foi possível gerar o relatório. Nada foi exportado; tente novamente.")
        return redirect(f"{reverse('qualidade:relatorio')}?semestre={semestre.nome}")
    registrar_acesso(
        request.user,
        AcessoAuditoria.Acao.EXPORTAR_AGREGADO,
        "relatorio",
        {
            "semestre": semestre.nome,
            "formato": formato,
            "secoes": "completo" if dados["completo"] else ",".join(sorted(chaves)),
        },
    )
    arquivo = re.sub(r"[^0-9A-Za-z._-]", "_", semestre.nome)
    sufixo = "completo" if dados["completo"] else "parcial"
    resposta = HttpResponse(conteudo, content_type=relatorio_arquivos.FORMATOS[formato])
    resposta["Content-Disposition"] = f'attachment; filename="relatorio-{arquivo}-{sufixo}.{formato}"'
    resposta["Cache-Control"] = "no-store"
    return resposta


@_protegida("qualidade.ver_paineis_agregados")
def graficos_painel(request):
    semestre, nome = _semestre_escolhido(request)
    grupos = {}
    if semestre and _banco_privado_disponivel():
        try:
            grupos = {c: [p.turma for p in ps] for c, ps in services.grupos_de_prova(semestre.nome).items()}
        except Exception:
            logger.exception("Falha ao listar as provas para o painel gráfico")
    return render(
        request,
        "qualidade/graficos.html",
        {
            "semestre": semestre,
            "semestres": Semestre.objects.all(),
            "semestre_invalido": bool(nome) and semestre is None,
            "grupos": grupos,
            "prova": request.GET.get("prova", ""),
        },
    )


@_protegida("qualidade.ver_paineis_agregados")
def graficos_dados(request):
    semestre, nome = _semestre_escolhido(request)
    if semestre is None:
        return JsonResponse({"erro": "Semestre não encontrado."}, status=404)
    resposta = JsonResponse(
        graficos.dados(semestre, request.GET.get("prova", ""), banco_privado_ok=_banco_privado_disponivel())
    )
    resposta["Cache-Control"] = "no-store"
    return resposta
