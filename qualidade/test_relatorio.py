"""Relatório em xlsx, docx e pdf: conteúdo, seções parciais, permissões, segurança e auditoria."""

from io import BytesIO

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.urls import reverse
from docx import Document
from openpyxl import load_workbook

from questoes.models import Semestre

from . import relatorio, relatorio_arquivos
from .models import AcaoDesenvolvimento, AcessoAuditoria, ItemMatriz
from .test_resultados import Base

User = get_user_model()
URL = "qualidade:relatorio"


class RelatorioBase(Base):
    @classmethod
    def setUpTestData(cls):
        cls.semestre, cls.qs = cls.criar_semestre("2097.1", "REL111-REL222", ["AB", "AB", "AA", "CC"])
        ItemMatriz.objects.create(tipo="DCN", numero=1, texto="Cuidado centrado na pessoa")
        AcaoDesenvolvimento.objects.create(
            semestre=cls.semestre,
            tema="OUTRO",
            titulo='=HYPERLINK("http://x")',
            criado_por="x",
            publico="Elaboradores",
        )

    def entrar(self, grupo="Coordenação"):
        usuario = User.objects.create_user(
            grupo.lower().replace(" ", ""), password="senha-de-teste-123", is_staff=True
        )
        usuario.groups.add(Group.objects.get(name=grupo))
        self.client.force_login(usuario)

    def baixar(self, _formato, **dados):
        dados = {"semestre": "2097.1", "formato": _formato, "escopo": "completo", **dados}
        return self.client.post(reverse(URL), dados)


class MontagemTests(RelatorioBase):
    def test_completo_tem_todas_as_secoes_e_nenhum_dado_de_estudante(self):
        dados = relatorio.montar(self.semestre, list(relatorio.SECOES))
        self.assertTrue(dados["completo"])
        self.assertEqual([s["chave"] for s in dados["secoes"]], list(relatorio.SECOES))
        self.assertNotIn("Aluno", str(dados))

    def test_chaves_invalidas_ou_vazias_sao_recusadas(self):
        for ruim in ([], ["nao_existe"], ["psicometria", "x"]):
            with self.assertRaises(ValueError):
                relatorio.montar(self.semestre, ruim)

    def test_secao_sem_dados_traz_aviso_em_vez_de_numeros(self):
        vazio = Semestre.objects.create(nome="2097.2")
        secao = relatorio.montar(vazio, ["psicometria"])["secoes"][0]
        self.assertIn("ainda não foram definidas", secao["notas"][0])
        self.assertEqual(secao["tabelas"], [])

    def test_psicometria_e_resultados_trazem_numeros(self):
        dados = relatorio.montar(self.semestre, ["psicometria", "resultados"])
        psico, resultados = dados["secoes"]
        self.assertEqual(len(psico["tabelas"][0]["linhas"]), 2)
        componentes = next(t for t in resultados["tabelas"] if t["titulo"] == "Por componente")
        self.assertEqual({linha[0] for linha in componentes["linhas"]}, {"Clínica", "Cirurgia"})


class ArquivosTests(RelatorioBase):
    def test_xlsx_abre_tem_abas_e_neutraliza_formulas(self):
        self.entrar()
        resposta = self.baixar("xlsx")
        self.assertEqual(resposta["Content-Type"], relatorio_arquivos.FORMATOS["xlsx"])
        wb = load_workbook(BytesIO(resposta.content))
        self.assertEqual(wb.sheetnames[0], "Capa")
        self.assertGreaterEqual(len(wb.sheetnames), 10)
        textos = [c.value for ws in wb for linha in ws.iter_rows() for c in linha if isinstance(c.value, str)]
        self.assertTrue(any(t.startswith("'=HYPERLINK") for t in textos))
        self.assertFalse(any(t.startswith("=") for t in textos))

    def test_docx_abre_com_acentos_e_tabelas(self):
        self.entrar()
        resposta = self.baixar("docx")
        doc = Document(BytesIO(resposta.content))
        texto = "\n".join(p.text for p in doc.paragraphs)
        self.assertIn("Previsto × observado", texto)
        self.assertIn("Plano de desenvolvimento docente", texto)
        self.assertGreater(len(doc.tables), 5)

    def test_pdf_e_valido(self):
        self.entrar()
        resposta = self.baixar("pdf")
        self.assertTrue(resposta.content.startswith(b"%PDF-"))
        self.assertTrue(resposta.content.rstrip().endswith(b"%%EOF"))
        self.assertGreater(len(resposta.content), 2000)

    def test_pdf_nao_quebra_com_marcacao_nos_textos(self):
        AcaoDesenvolvimento.objects.create(
            semestre=self.semestre, tema="OUTRO", titulo="<b>negrito & <i>x", criado_por="x"
        )
        self.entrar()
        self.assertTrue(self.baixar("pdf").content.startswith(b"%PDF-"))

    def test_parcial_so_tem_as_secoes_pedidas(self):
        self.entrar()
        resposta = self.baixar("docx", escopo="parcial", secoes=["lacunas"])
        self.assertIn("relatorio-2097.1-parcial.docx", resposta["Content-Disposition"])
        doc = Document(BytesIO(resposta.content))
        texto = "\n".join(p.text for p in doc.paragraphs)
        self.assertIn("O que falta definir", texto)
        self.assertNotIn("Psicometria por questão", texto)
        self.assertIn("relatório parcial", texto)


class PermissoesEAuditoriaTests(RelatorioBase):
    def test_anonimo_vai_para_login(self):
        self.assertEqual(self.client.get(reverse(URL)).status_code, 302)

    def test_quem_so_ve_paineis_nao_exporta(self):
        usuario = User.objects.create_user("sempermissao", password="senha-de-teste-123", is_staff=True)
        grupo = Group.objects.create(name="So paineis")
        from django.contrib.auth.models import Permission

        grupo.permissions.add(Permission.objects.get(codename="ver_paineis_agregados"))
        usuario.groups.add(grupo)
        self.client.force_login(usuario)
        self.assertEqual(self.client.get(reverse(URL)).status_code, 403)
        self.assertEqual(self.baixar("pdf").status_code, 403)

    def test_nde_exporta_agregado(self):
        self.entrar("NDE")
        self.assertEqual(self.baixar("xlsx").status_code, 200)

    def test_auditoria_registra_sem_dado_pessoal(self):
        self.entrar()
        self.baixar("pdf", escopo="parcial", secoes=["resultados", "plano"])
        registro = AcessoAuditoria.objects.get(recurso="relatorio")
        self.assertEqual(registro.acao, "EXPORTAR_AGREGADO")
        self.assertEqual(
            registro.filtros, {"semestre": "2097.1", "formato": "pdf", "secoes": "plano,resultados"}
        )

    def test_entradas_invalidas_nao_exportam_nem_auditam(self):
        self.entrar()
        for ruim in (
            {"formato": "exe"},
            {"escopo": "parcial", "secoes": []},
            {"escopo": "parcial", "secoes": ["inexistente"]},
        ):
            self.assertEqual(self.baixar("pdf", **ruim).status_code, 302, ruim)
        self.assertEqual(
            self.client.post(
                reverse(URL), {"semestre": "x", "formato": "pdf", "escopo": "completo"}
            ).status_code,
            404,
        )
        self.assertFalse(AcessoAuditoria.objects.filter(recurso="relatorio").exists())

    def test_formulario_lista_secoes_e_formatos(self):
        self.entrar()
        pagina = self.client.get(reverse(URL), {"semestre": "2097.1"})
        for esperado in ("Relatório completo", "Excel", "Word", "PDF", "Previsto × observado"):
            self.assertContains(pagina, esperado)
