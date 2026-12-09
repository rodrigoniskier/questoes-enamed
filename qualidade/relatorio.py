"""Relatório do semestre em seções (somente dados agregados), pronto para virar xlsx, docx ou pdf.

Cada seção é independente: dá para exportar só algumas (relatório parcial) ou todas (completo).
Nada aqui contém nome, matrícula ou resposta individual de estudante.
"""

import logging
from datetime import date

from django.db import DatabaseError
from django.utils import timezone

from . import alertas, blueprint, desempenho, graficos, lacunas, psicometria, relatorio_imagens, services
from .models import AcaoDesenvolvimento, ConfiguracaoPsicometria

logger = logging.getLogger(__name__)


class Dec(float):
    """Número com a quantidade de casas decimais com que deve ser exibido."""

    def __new__(cls, valor, casas=2):
        obj = super().__new__(cls, valor)
        obj.casas = casas
        return obj


def _d(valor, casas=2):
    return None if valor is None else Dec(valor, casas)


def _tabela(titulo, colunas, linhas):
    return {"titulo": titulo, "colunas": colunas, "linhas": linhas}


def _secao(chave, titulo, notas=None, tabelas=None, imagens=None):
    return {
        "chave": chave,
        "titulo": titulo,
        "notas": notas or [],
        "tabelas": tabelas or [],
        "imagens": imagens or [],
    }


def _data(valor):
    return valor.strftime("%d/%m/%Y") if isinstance(valor, date) else "não definido"


def _elaboracao(semestre, **_):
    dados = services.indicadores(semestre)
    tabelas = [
        _tabela(
            "Dificuldade prevista pelo elaborador",
            ["Nível", "Questões", "% do total"],
            [[x["rotulo"], x["total"], _d(x["pct"], 1)] for x in dados["dificuldade"]],
        ),
        _tabela(
            "Situação da revisão",
            ["Situação", "Questões", "% do total"],
            [[x["rotulo"], x["total"], _d(x["pct"], 1)] for x in dados["revisao"]],
        ),
        _tabela(
            "Envios",
            ["Prova", "Prazo", "Questões", "Sem data de envio", "Fora do prazo", "% fora do prazo"],
            [
                [
                    a["prova"],
                    _data(a["prazo"]),
                    a["total"],
                    a["sem_data"],
                    "—" if a["atrasadas"] is None else a["atrasadas"],
                    "—" if a["pct_atrasadas"] is None else _d(a["pct_atrasadas"], 1),
                ]
                for a in dados["atrasos"]
            ],
        ),
    ]
    enc = dados["encaminhados"]
    notas = [
        f"Ajustes encaminhados: {enc['reenviadas']} de {enc['com_orientacao']} questões com orientação "
        f"foram reenviadas ({enc['pct']}%)."
    ]
    return _secao("elaboracao", "Elaboração e revisão de questões", notas, tabelas)


def _checklist(semestre, **_):
    linhas = services.resumo_checklist(semestre)
    tabela = _tabela(
        "Check list técnico-pedagógico (NAPED)",
        ["Critério", "Texto", "Atendem", "Não atendem", "% que atendem"],
        [
            [
                c["numero"],
                c["texto"],
                c["atende"],
                c["nao_atende"],
                "—" if c["pct_atende"] is None else _d(c["pct_atende"], 1),
            ]
            for c in linhas
        ],
    )
    notas = [] if linhas else ["Nenhum critério ativo."]
    return _secao("checklist", "Check list técnico-pedagógico", notas, [tabela])


def _classificacao(semestre, **_):
    c = services.resumo_classificacao(semestre)
    notas = [
        f"{c['total']} questões com classificação confirmada pelo NAPED.",
        f"Concordância com o Bloom do elaborador: {c['pct_elaborador']}% de {c['com_elaborador']} questões.",
        f"Concordância com a proposta da IA: {c['pct_ia']}% de {c['com_ia']} questões.",
    ]
    tabela = _tabela(
        "Processo cognitivo (Bloom) confirmado",
        ["Processo", "Questões", "% do total"],
        [[x["rotulo"], x["total"], _d(x["pct"], 1)] for x in c["distribuicao"]],
    )
    return _secao("classificacao", "Classificação cognitiva e curricular", notas, [tabela])


def _grupos(semestre, banco_privado_ok):
    if not banco_privado_ok:
        return None, "O banco de resultados está indisponível; esta seção não pôde ser gerada."
    try:
        grupos = services.grupos_de_prova(semestre.nome)
    except DatabaseError:
        logger.exception("Falha ao ler as provas importadas para o relatório")
        return None, "Não foi possível ler as provas importadas; esta seção não pôde ser gerada."
    if not grupos:
        return None, "Nenhuma prova importada neste semestre."
    return grupos, ""


def _psicometria(semestre, banco_privado_ok=True, **_):
    titulo = "Psicometria por questão"
    config = ConfiguracaoPsicometria.objects.filter(semestre=semestre).first()
    if config is None:
        return _secao(
            "psicometria", titulo, ["As faixas da psicometria ainda não foram definidas neste semestre."]
        )
    grupos, aviso = _grupos(semestre, banco_privado_ok)
    if grupos is None:
        return _secao("psicometria", titulo, [aviso])
    notas, tabelas = [], []
    for codigo, provas in grupos.items():
        turmas = ", ".join(p.turma for p in provas)
        try:
            grupo = services.carregar_grupo(semestre.nome, codigo)
        except ValueError as erro:
            notas.append(f"Prova {codigo} ({turmas}): {erro}")
            continue
        resultado = psicometria.analisar(
            grupo["gabarito"],
            grupo["respostas"],
            grupo["anuladas"],
            config.cortes,
            float(config.discriminacao_minima),
            config.n_minimo,
        )
        p = resultado["prova"]
        kr = "indisponível" if p["kr20"] is None else f"{p['kr20']:.3f}".replace(".", ",")
        sem = "indisponível" if p["sem"] is None else f"{p['sem']:.2f}".replace(".", ",")
        resumo = (
            f"Prova {codigo} ({turmas}): {p['alunos']} estudantes, {p['itens_validos']} questões válidas, "
            f"KR-20 {kr}, erro padrão da medida {sem}."
        )
        if p["amostra_pequena"]:
            resumo += " Amostra abaixo do mínimo definido: interpretar com cautela."
        notas.append(resumo)
        linhas = []
        for item in resultado["itens"]:
            if item["anulada"]:
                linhas.append([item["numero"], "", None, "Anulada", None, None, None, ""])
                continue
            linhas.append(
                [
                    item["numero"],
                    item["gabarito"],
                    _d(item["p"], 3),
                    item["classe"],
                    _d(item["pct_branco"], 1),
                    _d(item["r_pb"], 3),
                    _d(item["d"], 3),
                    " | ".join(item["alertas"]),
                ]
            )
        tabelas.append(
            _tabela(
                f"Prova {codigo}",
                [
                    "Questão",
                    "Gabarito",
                    "Dificuldade (p)",
                    "Classe",
                    "% em branco",
                    "Discriminação (r)",
                    "Índice D",
                    "Alertas",
                ],
                linhas,
            )
        )
    return _secao("psicometria", titulo, notas, tabelas)


def _blueprint(semestre, banco_privado_ok=True, **_):
    titulo = "Previsto × observado (blueprint)"
    grupos, aviso = _grupos(semestre, banco_privado_ok)
    if grupos is None:
        return _secao("blueprint", titulo, [aviso])
    notas, tabelas = [], []
    for codigo, provas in grupos.items():
        turmas = ", ".join(p.turma for p in provas)
        try:
            dados = blueprint.montar(semestre, codigo)
        except ValueError as erro:
            notas.append(f"Prova {codigo} ({turmas}): {erro}")
            continue
        if dados is None:
            continue
        if dados["aviso_vinculo"]:
            notas.append(f"Prova {codigo}: {dados['aviso_vinculo']}")
        if dados["sem_psicometria"]:
            notas.append(f"Prova {codigo}: sem faixas da psicometria, a dificuldade observada não é exibida.")
        notas.append(
            f"Prova {codigo} ({turmas}): {dados['n_divergentes']} questões com dificuldade prevista muito "
            f"diferente da observada; {dados['n_classificadas']} com classificação confirmada."
        )
        meta = lambda v: "—" if v is None else _d(v, 0)  # noqa: E731
        tabelas.append(
            _tabela(
                f"Prova {codigo}: dificuldade (%)",
                ["Nível", "Meta", "Prevista", "Observada"],
                [
                    [x["rotulo"], meta(x["meta"]), _d(x["previsto"], 0), _d(x["observado"], 0)]
                    for x in dados["dificuldade"]
                ],
            )
        )
        tabelas.append(
            _tabela(
                f"Prova {codigo}: Bloom (%)",
                ["Processo", "Meta", "NAPED"],
                [[x["rotulo"], meta(x["meta"]), _d(x["naped"], 0)] for x in dados["bloom"]],
            )
        )
        tabelas.append(
            _tabela(
                f"Prova {codigo}: questões",
                [
                    "Q",
                    "Componente",
                    "Prevista",
                    "Observada (p)",
                    "Bloom elaborador",
                    "Bloom NAPED",
                    "Competência",
                    "Divergente",
                ],
                [
                    [
                        x["numero"],
                        x["questao"].componente.nome if x["questao"] else "",
                        x["prevista_rotulo"],
                        "Anulada" if x["anulada"] else _d(x["p"], 3),
                        x["bloom_elaborador"],
                        x["bloom_naped"],
                        "" if x["competencia"] is None else x["competencia"],
                        "sim" if x["divergente"] else "",
                    ]
                    for x in dados["linhas"]
                ],
            )
        )
    return _secao("blueprint", titulo, notas, tabelas)


def _resultados(semestre, banco_privado_ok=True, **_):
    titulo = "Resultados por componente, competência e turma"
    if not banco_privado_ok:
        return _secao("resultados", titulo, ["O banco de resultados está indisponível."])
    try:
        dados = desempenho.por_dimensao(semestre)
        turmas, manuais = desempenho.por_turma(semestre.nome)
    except DatabaseError:
        logger.exception("Falha ao calcular os resultados para o relatório")
        return _secao("resultados", titulo, ["Não foi possível calcular os resultados."])
    notas, tabelas = [], []
    if dados is None:
        notas.append(
            "As faixas da psicometria ainda não foram definidas: não há dificuldade média por dimensão."
        )
    else:
        notas.append(
            f"{dados['provas']} prova(s), {dados['questoes']} questões não anuladas; "
            f"{dados['sem_vinculo']} sem vínculo com o banco de questões (não entram nas tabelas)."
        )
        cols = ["Categoria", "Questões", "Dificuldade média (p)"]
        for rotulo, chave in (
            ("Componente", "componentes"),
            ("Competência", "competencias"),
            ("Bloom", "blooms"),
        ):
            tabelas.append(
                _tabela(
                    f"Por {rotulo.lower()}",
                    cols,
                    [[x["rotulo"], x["questoes"], _d(x["p_medio"], 3)] for x in dados[chave]],
                )
            )
        for tipo, linhas in dados["complementos"].items():
            tabelas.append(
                _tabela(tipo, cols, [[x["rotulo"], x["questoes"], _d(x["p_medio"], 3)] for x in linhas])
            )
    tabelas.append(
        _tabela(
            "Nota por turma (leitura óptica)",
            ["Turma", "Estudantes", "Média", "Mínimo", "Máximo"],
            [[t["turma"], t["n"], _d(t["media"]), _d(t["minimo"]), _d(t["maximo"])] for t in turmas],
        )
    )
    if manuais:
        notas.append(
            "Notas manuais (não entram nas médias por turma): "
            + "; ".join(f"{tipo}: {n}" for tipo, n in sorted(manuais.items()))
            + "."
        )
    return _secao("resultados", titulo, notas, tabelas)


def _evolucao(semestre=None, banco_privado_ok=True, **_):
    titulo = "Evolução entre semestres"
    if not banco_privado_ok:
        return _secao("evolucao", titulo, ["O banco de resultados está indisponível."])
    try:
        dados = desempenho.evolucao()
    except DatabaseError:
        logger.exception("Falha ao calcular a evolução para o relatório")
        return _secao("evolucao", titulo, ["Não foi possível calcular a evolução."])
    if not dados["semestres"]:
        return _secao("evolucao", titulo, ["Nenhum semestre com prova importada e psicometria configurada."])
    colunas = ["Componente", *dados["semestres"], "Variação (último)"]
    linhas = [
        [x["componente"], *[_d(v, 3) for v in x["valores"]], _d(x["variacao"], 3)] for x in dados["linhas"]
    ]
    return _secao(
        "evolucao",
        titulo,
        ["Dificuldade média (p) por componente."],
        [_tabela("Dificuldade média (p)", colunas, linhas)],
    )


PROVA_ESPECIFICOS = ("dificuldade", "bloom", "dispersao")


def _graficos(semestre, banco_privado_ok=True, **_):
    """Os mesmos gráficos do painel, desenhados como imagem. Uma falha não derruba o relatório."""
    titulo = "Gráficos"
    dados = graficos.dados(semestre, "", banco_privado_ok=banco_privado_ok)
    specs, notas = list(dados["graficos"]), list(dados["avisos"])
    for prova in dados["provas"][1:]:
        extra = graficos.dados(semestre, prova["codigo"], banco_privado_ok=banco_privado_ok)
        specs.extend(g for g in extra["graficos"] if g["id"] in PROVA_ESPECIFICOS)
    imagens = []
    for spec in specs:
        try:
            png = relatorio_imagens.desenhar(spec)
        except Exception:
            logger.exception("Falha ao desenhar o gráfico %s", spec["id"])
            notas.append(
                f"Não foi possível desenhar o gráfico «{spec['titulo']}»; use a tabela correspondente."
            )
            continue
        imagens.append({"titulo": spec["titulo"], "descricao": spec["descricao"], "png": png})
    if not imagens:
        notas.append("Ainda não há dados suficientes para gráficos neste semestre.")
    return _secao("graficos", titulo, notas, imagens=imagens)


def _plano(semestre, **_):
    acoes = AcaoDesenvolvimento.objects.filter(semestre=semestre)
    tabela = _tabela(
        "Ações do plano",
        ["Ação", "Tema", "Indicador de origem", "Público", "Responsável", "Prazo", "Situação"],
        [
            [
                a.titulo,
                a.get_tema_display(),
                a.indicador_origem,
                a.publico,
                a.responsavel,
                _data(a.prazo) if a.prazo else "",
                a.get_situacao_display(),
            ]
            for a in acoes
        ],
    )
    notas = [] if acoes else ["Nenhuma ação registrada neste semestre."]
    return _secao("plano", "Plano de desenvolvimento docente", notas, [tabela] if acoes else [])


def _lacunas(semestre, banco_privado_ok=True, **_):
    itens = lacunas.levantar(semestre, banco_privado_ok=banco_privado_ok)
    resumo = lacunas.resumo(itens)
    notas = [
        f"{resumo['obrigatorios_pendentes']} pendências obrigatórias e {resumo['opcionais_pendentes']} opcionais."
    ]
    tabela = _tabela(
        "Itens de configuração",
        ["Área", "Item", "Situação", "Tipo", "Detalhe"],
        [
            [
                i["grupo"],
                i["nome"],
                "Definido" if i["definido"] else "Pendente",
                "Obrigatório" if i["obrigatorio"] else "Opcional",
                i["detalhe"],
            ]
            for i in itens
        ],
    )
    return _secao("lacunas", "O que falta definir", notas, [tabela])


def _alertas(semestre, banco_privado_ok=True, **_):
    dados = alertas.levantar(semestre, banco_privado_ok=banco_privado_ok)
    notas = list(dados["avisos"])
    tabelas = []
    if dados["configurado"]:
        notas.append(f"{len(dados['alertas'])} alertas em {len(dados['limiares'])} limiares definidos.")
        tabelas.append(
            _tabela(
                "Limiares definidos", ["Indicador", "Limiar"], [[n, _d(v, 3)] for n, v in dados["limiares"]]
            )
        )
        if dados["alertas"]:
            tabelas.append(
                _tabela("Alertas", ["Área", "Alerta"], [[a["area"], a["mensagem"]] for a in dados["alertas"]])
            )
    return _secao("alertas", "Alertas por limiar", notas, tabelas)


SECOES = {
    "elaboracao": ("Elaboração e revisão de questões", _elaboracao),
    "checklist": ("Check list técnico-pedagógico", _checklist),
    "classificacao": ("Classificação cognitiva e curricular", _classificacao),
    "psicometria": ("Psicometria por questão", _psicometria),
    "blueprint": ("Previsto × observado (blueprint)", _blueprint),
    "resultados": ("Resultados por componente, competência e turma", _resultados),
    "evolucao": ("Evolução entre semestres", _evolucao),
    "graficos": ("Gráficos", _graficos),
    "alertas": ("Alertas por limiar", _alertas),
    "plano": ("Plano de desenvolvimento docente", _plano),
    "lacunas": ("O que falta definir", _lacunas),
}


def montar(semestre, chaves, *, banco_privado_ok=True):
    """Monta o relatório com as seções pedidas, na ordem canônica. Chave desconhecida é erro."""
    pedidas = set(chaves)
    if not pedidas or not pedidas <= set(SECOES):
        raise ValueError("Escolha ao menos uma seção válida.")
    secoes = [
        funcao(semestre, banco_privado_ok=banco_privado_ok)
        for chave, (_, funcao) in SECOES.items()
        if chave in pedidas
    ]
    return {
        "titulo": f"Gestão da qualidade da avaliação — Medicina — {semestre.nome}",
        "semestre": semestre.nome,
        "gerado_em": timezone.localtime().strftime("%d/%m/%Y %H:%M"),
        "completo": pedidas == set(SECOES),
        "aviso": "Relatório com dados agregados; não contém identificação de estudantes.",
        "secoes": secoes,
    }
