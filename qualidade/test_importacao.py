"""Importação da leitura óptica: leitura, validação, prévia, confirmação idempotente e privacidade."""

from datetime import datetime
from decimal import Decimal
from io import BytesIO

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from openpyxl import Workbook

from questoes.models import Semestre

from . import importador, leitura
from .models import AcessoAuditoria
from .resultados.models import Estudante, ImportacaoRegistro, ProvaAplicada, ResultadoManual, ResultadoProva
from .resultados.pseudonimo import codigo_cpf, normalizar_cpf

User = get_user_model()
GABARITO = "ABCDAB"


def cpf_valido(base):
    digitos = [int(c) for c in f"{base:09d}"]
    for tamanho in (9, 10):
        soma = sum(d * (tamanho + 1 - i) for i, d in enumerate(digitos[:tamanho]))
        digitos.append((soma * 10 % 11) % 10)
    return "".join(map(str, digitos))


def planilha(alunos, *, gabarito=GABARITO, codigo="004AB2-DEEFDB", situacao=None, turma="P6A", sem_aba=None):
    """alunos: lista de (nome, rgm, cpf, respostas) com respostas '-' para branco."""
    wb = Workbook()
    wb.properties.created = wb.properties.modified = datetime(2026, 1, 1)
    c = wb.active
    c.title = "Correção"
    c.append(["Prova Integrada de Medicina — " + turma])
    c.append([])
    c.append(["Página PDF", "Nome no cartão", "Turma", "RGM", "CPF", "Marcadas"])
    for i, (nome, rgm, cpf, resp) in enumerate(alunos, start=1):
        c.append([i, nome, turma, rgm, cpf, sum(1 for x in resp if x != "-")])
    r = wb.create_sheet("Respostas")
    r.append(["Respostas por cartão"])
    r.append(["Situação", "Código conferido"] + (situacao or ["Válida"] * len(gabarito)))
    r.append(["Gabarito PDF", codigo] + list(gabarito))
    r.append(
        ["Página PDF", "Nome no cartão"] + [f"Q{n:02d}" for n in range(1, len(gabarito) + 1)] + ["Marcadas"]
    )
    for i, (nome, rgm, cpf, resp) in enumerate(alunos, start=1):
        r.append([i, nome] + [None if x == "-" else x for x in resp] + [sum(1 for x in resp if x != "-")])
    if sem_aba:
        del wb[sem_aba]
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


ALUNOS = [
    ("Ana Teste", None, cpf_valido(123456789), "ABCDAB"),
    ("Bia Teste", "25491920", cpf_valido(987654321), "ABCDAA"),
    ("Caio Teste", None, cpf_valido(111222333), "A-CDA-"),
]


class CalculoETransformacaoTests(SimpleTestCase):
    def test_cpf_valido_e_invalido(self):
        self.assertEqual(normalizar_cpf(cpf_valido(123456789)), cpf_valido(123456789))
        self.assertEqual(len(normalizar_cpf(cpf_valido(1234))), 11)
        for ruim in ("11111111111", "12345678900", "", "abc", None):
            with self.assertRaises(ValueError):
                normalizar_cpf(ruim)

    def test_codigo_cpf_estavel_e_sem_o_cpf(self):
        with self.settings(QUALIDADE_PSEUDONIMO_KEY="k" * 40):
            cpf = cpf_valido(123456789)
            self.assertEqual(codigo_cpf(cpf), codigo_cpf(f"{cpf[:3]}.{cpf[3:6]}.{cpf[6:9]}-{cpf[9:]}"))
            self.assertNotIn(cpf[:6], codigo_cpf(cpf))

    def test_nota_anulada_vale_acerto_e_brancos_ficam_fora(self):
        c = leitura.calcular("ABCDAB", "ABCDAB", set())
        self.assertEqual((c["acertos"], c["no_calculo"], c["nota"]), (6, 6, Decimal("3.00")))
        c = leitura.calcular("A-CDAA", "ABCDAB", {6})
        self.assertEqual(
            (c["marcadas"], c["no_calculo"], c["acertos"], c["nota"]), (5, 5, 5, Decimal("3.00"))
        )
        c = leitura.calcular("BBBBBB", "ABCDAB", {1, 2, 3, 4, 5, 6})
        self.assertEqual((c["no_calculo"], c["acertos"], c["nota"]), (6, 6, Decimal("3.00")))
        # anulada em branco ou errada vale acerto; branco comum fica fora do cálculo
        c = leitura.calcular("-B-DAA", "ABCDAB", {1})
        self.assertEqual(
            (c["marcadas"], c["no_calculo"], c["acertos"], c["nota"]), (4, 5, 4, Decimal("2.40"))
        )


class ImportacaoTestCase(TestCase):
    databases = {"default", "resultados"}

    @classmethod
    def setUpTestData(cls):
        Semestre.objects.create(nome="2026.2", ativo=True)
        cls.coord = User.objects.create_user("coord", password="senha-de-teste-123", is_staff=True)
        cls.coord.groups.add(Group.objects.get(name="Coordenação"))

    def previa(self, conteudo=None, anuladas="", semestre="2026.2", n_alt=4):
        conteudo = conteudo or planilha(ALUNOS)
        return (
            importador.criar_previa(
                "coord", conteudo, semestre=semestre, anuladas=set(), n_alternativas=n_alt
            )
            if not anuladas
            else importador.criar_previa(
                "coord",
                conteudo,
                semestre=semestre,
                anuladas={int(x) for x in anuladas.split(",")},
                n_alternativas=n_alt,
            )
        )


class ImportadorTests(ImportacaoTestCase):
    def test_previa_nao_grava_resultados_nem_estudantes(self):
        registro = self.previa()
        self.assertEqual(registro.estado, "PREVIA")
        self.assertEqual((registro.resumo["validos"], registro.resumo["erros"]), (3, 0))
        self.assertFalse(ResultadoProva.objects.using("resultados").exists())
        self.assertFalse(Estudante.objects.using("resultados").exists())

    def test_confirmar_grava_e_e_idempotente(self):
        registro = self.previa(anuladas="6")
        registro, criado = importador.confirmar(registro.pk, "coord")
        self.assertTrue(criado)
        again, criado2 = importador.confirmar(registro.pk, "coord")
        self.assertFalse(criado2)
        db = "resultados"
        self.assertEqual(ProvaAplicada.objects.using(db).count(), 1)
        self.assertEqual(ResultadoProva.objects.using(db).count(), 3)
        self.assertEqual(Estudante.objects.using(db).count(), 3)
        self.assertEqual(ProvaAplicada.objects.using(db).get().anuladas, [6])
        self.assertEqual(again.payload, {})
        bia = ResultadoProva.objects.using(db).get(estudante__matricula="25491920")
        self.assertEqual((bia.acertos, bia.nota), (6, Decimal("3.00")))  # Q6 errada, mas anulada: vale acerto

    def test_cpf_nunca_e_armazenado(self):
        registro = self.previa()
        importador.confirmar(registro.pk, "coord")
        todos = str(list(Estudante.objects.using("resultados").values())) + str(
            list(ImportacaoRegistro.objects.using("resultados").values())
        )
        for _, _, cpf, _ in ALUNOS:
            self.assertNotIn(cpf, todos)
            self.assertNotIn(cpf[:9], todos)

    def test_mesma_planilha_nao_e_importada_duas_vezes(self):
        importador.confirmar(self.previa().pk, "coord")
        with self.assertRaises(importador.ImportacaoRecusada):
            self.previa()
        # Mesmo código de prova e turma, conteúdo diferente: também recusado.
        with self.assertRaises(importador.ImportacaoRecusada):
            self.previa(planilha(ALUNOS[:2]))

    def test_estudante_existente_e_reutilizado_sem_trocar_nome(self):
        importador.confirmar(self.previa().pk, "coord")
        segunda = planilha([("Ana Renomeada", None, cpf_valido(123456789), "ABCDAB")], codigo="004AB2-SEGUND")
        importador.confirmar(self.previa(segunda).pk, "coord")
        self.assertEqual(Estudante.objects.using("resultados").count(), 3)
        self.assertTrue(Estudante.objects.using("resultados").filter(nome="Ana Teste").exists())

    def test_erros_bloqueiam_a_confirmacao_e_nada_e_gravado(self):
        invalidos = [
            [("A", None, cpf_valido(1), "ABCDAZ")],  # letra fora de A-D
            [("A", None, "123", "ABCDAB")],  # CPF inválido
            [("A", None, None, "ABCDAB")],  # sem identificação
            [("A", None, cpf_valido(1), "ABCDAB"), ("B", None, cpf_valido(1), "ABCDAB")],  # repetido
        ]
        for alunos in invalidos:
            with self.subTest(alunos=alunos):
                registro = self.previa(planilha(alunos, codigo=f"COD{abs(hash(str(alunos))) % 10**6:06d}"))
                self.assertGreater(registro.resumo["erros"], 0)
                with self.assertRaises(importador.ImportacaoRecusada):
                    importador.confirmar(registro.pk, "coord")
        self.assertFalse(ResultadoProva.objects.using("resultados").exists())

    def test_estrutura_invalida_e_recusada_com_mensagem(self):
        casos = [
            b"nao e xlsx",
            b"PK" + b"x" * 20,
            planilha(ALUNOS, sem_aba="Respostas"),
            planilha(ALUNOS, codigo="x"),
        ]
        for conteudo in casos:
            with self.assertRaises(importador.ImportacaoRecusada):
                self.previa(conteudo)

    def test_anuladas_fora_do_intervalo_e_alternativas_invalidas(self):
        with self.assertRaises(importador.ImportacaoRecusada):
            self.previa(anuladas="99")
        with self.assertRaises(importador.ImportacaoRecusada):
            self.previa(n_alt=2)

    def test_previa_expirada_nao_confirma(self):
        from datetime import timedelta

        from django.utils import timezone

        registro = self.previa()
        ImportacaoRegistro.objects.using("resultados").filter(pk=registro.pk).update(
            criado_em=timezone.now() - timedelta(days=2)
        )
        with self.assertRaises(importador.ImportacaoRecusada):
            importador.confirmar(registro.pk, "coord")

    def test_falha_na_gravacao_desfaz_tudo(self):
        from unittest import mock

        registro = self.previa()
        with mock.patch("qualidade.importador.ResultadoProva.objects") as falso:
            falso.using.return_value.bulk_create.side_effect = RuntimeError("falha")
            with self.assertRaises(RuntimeError):
                importador.confirmar(registro.pk, "coord")
        self.assertFalse(ProvaAplicada.objects.using("resultados").exists())
        self.assertFalse(Estudante.objects.using("resultados").exists())
        self.assertEqual(ImportacaoRegistro.objects.using("resultados").get().estado, "PREVIA")

    def test_cancelar_apaga_a_previa(self):
        registro = self.previa()
        importador.cancelar(registro.pk)
        registro.refresh_from_db(using="resultados")
        self.assertEqual((registro.estado, registro.payload), ("CANCELADA", {}))


class ImportacaoViewsTests(ImportacaoTestCase):
    def enviar(self, conteudo, **extra):
        dados = {
            "semestre": "2026.2",
            "n_alternativas": "4",
            "anuladas": "",
            "planilha": SimpleUploadedFile("p.xlsx", conteudo),
        }
        dados.update(extra)
        return self.client.post(reverse("qualidade:importar"), dados)

    def test_exige_permissao(self):
        url = reverse("qualidade:importar")
        self.assertEqual(self.client.get(url).status_code, 302)
        naped = User.objects.create_user("naped", password="senha-de-teste-123", is_staff=True)
        naped.groups.add(Group.objects.get(name="NAPED"))
        self.client.force_login(naped)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_fluxo_completo_com_auditoria_sem_dados_pessoais(self):
        self.client.force_login(self.coord)
        resposta = self.enviar(planilha(ALUNOS), anuladas="2")
        registro = ImportacaoRegistro.objects.using("resultados").get()
        previa = reverse("qualidade:importar_previa", args=[registro.pk])
        self.assertRedirects(resposta, previa)
        pagina = self.client.get(previa)
        self.assertContains(pagina, "004AB2-DEEFDB")
        for nome, _, cpf, _ in ALUNOS:
            self.assertNotContains(pagina, nome)
            self.assertNotContains(pagina, cpf)
        self.assertRedirects(self.client.post(previa, {"acao": "confirmar"}), previa)
        self.client.post(previa, {"acao": "confirmar"})
        self.assertEqual(ResultadoProva.objects.using("resultados").count(), 3)
        auditorias = AcessoAuditoria.objects.filter(acao="IMPORTAR")
        self.assertEqual(auditorias.count(), 1)
        self.assertEqual(auditorias.get().filtros, {"semestre": "2026.2", "turma": "P6A", "tipo": "LEITURA"})

    def test_erro_mostra_mensagem_e_mantem_campos(self):
        self.client.force_login(self.coord)
        resposta = self.enviar(b"lixo", anuladas="3")
        self.assertContains(resposta, "formato .xlsx")
        self.assertContains(resposta, 'value="3"')
        resposta = self.enviar(planilha(ALUNOS), anuladas="abc")
        self.assertContains(resposta, "números de 1 a 100")
        resposta = self.enviar(planilha(ALUNOS), semestre="9999.9")
        self.assertContains(resposta, "semestre válido")

    def test_divergencia_entre_anuladas_e_planilha_e_avisada(self):
        self.client.force_login(self.coord)
        situacao = ["Válida"] * 5 + ["Anulada"]
        self.enviar(planilha(ALUNOS, situacao=situacao), anuladas="")
        registro = ImportacaoRegistro.objects.using("resultados").get()
        pagina = self.client.get(reverse("qualidade:importar_previa", args=[registro.pk]))
        self.assertContains(pagina, "difere das anuladas informadas")


def planilha_manual(linhas, cabecalho=("Turma", "Nome", "Nota")):
    wb = Workbook()
    # data fixa: sem isso o hash do arquivo muda a cada segundo e o teste de repetição oscila
    wb.properties.created = wb.properties.modified = datetime(2026, 1, 1)
    ws = wb.active
    ws.append(list(cabecalho))
    for linha in linhas:
        ws.append(list(linha))
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


class NotasManuaisTests(ImportacaoTestCase):
    def manual(self, linhas, tipo="DESBLOQUEADO", **kw):
        return importador.criar_previa_manual(
            "coord", planilha_manual(linhas, **kw), semestre="2026.2", tipo=tipo
        )

    def test_previa_nao_grava_e_confirma_com_virgula_decimal(self):
        registro = self.manual(
            [
                ("P4B", "Gabriela Mesquita Tavares", "2,48"),
                (None, None, None),
                ("P4C", "Thaiane Bezerra Sena", 3),
            ]
        )
        self.assertEqual(
            (registro.resumo["validos"], registro.resumo["erros"], registro.resumo["media"]), (2, 0, "2.74")
        )
        self.assertFalse(ResultadoManual.objects.using("resultados").exists())
        importador.confirmar(registro.pk, "coord")
        notas = {
            m.estudante.nome: m.nota
            for m in ResultadoManual.objects.using("resultados").select_related("estudante")
        }
        self.assertEqual(notas["Gabriela Mesquita Tavares"], Decimal("2.48"))
        again, criado = importador.confirmar(registro.pk, "coord")
        self.assertFalse(criado)
        self.assertEqual(ResultadoManual.objects.using("resultados").count(), 2)

    def test_vincula_por_nome_a_quem_tem_leitura_optica(self):
        importador.confirmar(self.previa().pk, "coord")
        registro = self.manual([("P6A", "ANA  teste", "2,0")])
        self.assertEqual(len(registro.resumo["avisos_texto"]), 1)
        importador.confirmar(registro.pk, "coord")
        self.assertEqual(Estudante.objects.using("resultados").count(), 3)  # não criou outro
        self.assertEqual(ResultadoManual.objects.using("resultados").get().estudante.nome, "Ana Teste")

    def test_erros_de_dados(self):
        invalidas = [
            [("P6A", "Fulano de Tal", "abc")],
            [("P6A", "Fulano de Tal", "3,5")],
            [("P6A", "Fulano de Tal", "-1")],
            [("P6A", "", "2")],
            [("P6A", "Fulano de Tal", "2"), ("P6A", "fulano de tal", "2")],
        ]
        for linhas in invalidas:
            with self.subTest(linhas=linhas):
                registro = self.manual(linhas) if len(linhas) < 2 or True else None
                self.assertGreater(registro.resumo["erros"], 0)
                with self.assertRaises(importador.ImportacaoRecusada):
                    importador.confirmar(registro.pk, "coord")
        self.assertFalse(ResultadoManual.objects.using("resultados").exists())

    def test_cabecalho_ausente_tipo_invalido_e_repeticao(self):
        with self.assertRaises(importador.ImportacaoRecusada):
            self.manual([("P6A", "Fulano de Tal", "2")], cabecalho=("A", "B", "C"))
        with self.assertRaises(importador.ImportacaoRecusada):
            self.manual([("P6A", "Fulano de Tal", "2")], tipo="OUTRO")
        registro = self.manual([("P6A", "Fulano de Tal", "2")])
        importador.confirmar(registro.pk, "coord")
        with self.assertRaises(importador.ImportacaoRecusada):
            self.manual([("P6A", "Fulano de Tal", "2")])
        # outra planilha com o mesmo estudante e tipo no semestre: bloqueada na prévia
        segunda = self.manual([("P6A", "Fulano de Tal", "2,5")])
        self.assertGreater(segunda.resumo["erros"], 0)
        # mas o tipo Reposição é independente
        self.assertEqual(self.manual([("P6A", "Fulano de Tal", "2,5")], tipo="REPOSICAO").resumo["erros"], 0)

    def test_tela_envia_planilha_manual(self):
        self.client.force_login(self.coord)
        arquivo = SimpleUploadedFile(
            "d.xlsx", planilha_manual([("P4B", "Gabriela Mesquita Tavares", "2,48")])
        )
        self.client.post(
            reverse("qualidade:importar"),
            {
                "semestre": "2026.2",
                "tipo": "REPOSICAO",
                "n_alternativas": "4",
                "anuladas": "",
                "planilha": arquivo,
            },
        )
        registro = ImportacaoRegistro.objects.using("resultados").get()
        url = reverse("qualidade:importar_previa", args=[registro.pk])
        self.assertContains(self.client.get(url), "REPOSICAO")
        self.client.post(url, {"acao": "confirmar"})
        self.assertEqual(ResultadoManual.objects.using("resultados").get().tipo, "REPOSICAO")
        self.assertTrue(AcessoAuditoria.objects.filter(recurso="notas-manuais").exists())
