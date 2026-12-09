"""Blueprint: vínculo prova importada × banco, previsto × observado e metas."""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

from questoes.models import ComponenteCurricular, Periodo, ProvaGerada, Questao, Semestre

from . import blueprint
from .models import AcessoAuditoria, ClassificacaoQuestao, ConfiguracaoPsicometria, ItemMatriz, MetaBlueprint
from .resultados.models import Estudante, ProvaAplicada, ResultadoProva

User = get_user_model()
CODIGO = "ABC123-DEF456"


class BlueprintTestCase(TestCase):
    databases = {"default", "resultados"}

    @classmethod
    def setUpTestData(cls):
        cls.semestre = Semestre.objects.create(nome="2094.1", ativo=True)
        periodo = Periodo.objects.create(nome="4P", semestre=cls.semestre)
        cls.comp = ComponenteCurricular.objects.create(nome="Clínica", periodo=periodo)
        cls.coord = User.objects.create_user("coord", password="senha-de-teste-123", is_staff=True)
        cls.coord.groups.add(Group.objects.get(name="Coordenação"))
        cls.q = []
        for prevista, bloom in (("EF", "AP"), ("M", "AN"), ("D", "")):
            cls.q.append(
                Questao.objects.create(
                    professor_nome="P",
                    professor_email="p@example.com",
                    componente=cls.comp,
                    enunciado="E",
                    justificativa="J",
                    dificuldade_prevista=prevista,
                    bloom_elaborador=bloom,
                )
            )
        # Prova importada de 3 questões; Q1 muito difícil na prática (prevista extremamente fácil).
        prova = ProvaAplicada.objects.using("resultados").create(
            semestre="2094.1",
            turma="P4A",
            codigo_prova=CODIGO,
            n_questoes=3,
            n_alternativas=4,
            gabarito="ABC",
            anuladas=[3],
            nota_maxima="3.0",
            arquivo_sha256="z" * 64,
            importado_por="x",
        )
        respostas = ["BBC", "BBA", "CBA", "DAA", "ABA", "BBB"]
        for i, resp in enumerate(respostas):
            est = Estudante.objects.using("resultados").create(codigo=f"{i:016d}", nome=f"E{i}")
            ResultadoProva.objects.using("resultados").create(
                prova=prova, estudante=est, respostas=resp, marcadas=3, acertos=0, nota="0.00"
            )
        ConfiguracaoPsicometria.objects.create(
            semestre=cls.semestre,
            corte_1="0.2",
            corte_2="0.4",
            corte_3="0.6",
            corte_4="0.8",
            discriminacao_minima="0.2",
            n_minimo=2,
            atualizado_por="x",
        )

    def gerar(self, ids=None, codigo=CODIGO, turma=""):
        return ProvaGerada.objects.create(
            usuario=self.coord,
            questao_ids=ids or [q.pk for q in self.q],
            tipo_prova="INTEGRADA",
            codigo=codigo,
            titulo_topo="t",
            turma_prova=turma,
        )


class VinculoTests(BlueprintTestCase):
    def test_sem_prova_gerada_avisa_sem_quebrar(self):
        dados = blueprint.montar(self.semestre, CODIGO)
        self.assertIn("Nenhuma prova gerada", dados["aviso_vinculo"])
        self.assertTrue(all(linha["questao"] is None for linha in dados["linhas"]))

    def test_vinculo_por_posicao_e_dificuldade_divergente(self):
        self.gerar()
        dados = blueprint.montar(self.semestre, CODIGO)
        self.assertEqual(dados["aviso_vinculo"], "")
        linhas = dados["linhas"]
        self.assertEqual([linha["questao_id"] for linha in linhas], [q.pk for q in self.q])
        self.assertTrue(linhas[0]["divergente"])  # prevista extremamente fácil, observada difícil
        self.assertTrue(linhas[2]["anulada"])
        self.assertFalse(linhas[2]["divergente"])
        self.assertTrue(linhas[1]["divergente"])  # prevista média, observada extremamente fácil (p=0,83)
        self.assertEqual(dados["n_divergentes"], 2)

    def test_contagem_diferente_ou_selecoes_conflitantes_invalidam_o_vinculo(self):
        self.gerar(ids=[self.q[0].pk, self.q[1].pk])
        self.assertIn("2 questões", blueprint.montar(self.semestre, CODIGO)["aviso_vinculo"])
        self.gerar(turma="B")  # mesmo código, seleção diferente (2 questões x 3)
        self.assertIn("seleções diferentes", blueprint.montar(self.semestre, CODIGO)["aviso_vinculo"])

    def test_bloom_naped_so_conta_se_confirmado(self):
        self.gerar()
        item = ItemMatriz.objects.get(tipo="COMPETENCIA", numero=2)
        ClassificacaoQuestao.objects.create(
            questao=self.q[0],
            processo="AP",
            justificativa="x" * 30,
            competencia=item,
            confirmado_em="2094-01-01T00:00:00Z",
        )
        ClassificacaoQuestao.objects.create(questao=self.q[1], processo="CR", justificativa="x" * 30)
        dados = blueprint.montar(self.semestre, CODIGO)
        self.assertEqual(dados["n_classificadas"], 1)
        self.assertEqual(dados["linhas"][0]["bloom_naped"], "Aplicar")
        self.assertEqual(dados["linhas"][0]["competencia"], 2)
        self.assertEqual(dados["linhas"][1]["bloom_naped"], "")

    def test_sem_psicometria_nao_mostra_observado(self):
        ConfiguracaoPsicometria.objects.all().delete()
        self.gerar()
        dados = blueprint.montar(self.semestre, CODIGO)
        self.assertTrue(dados["sem_psicometria"])
        self.assertTrue(all(linha["classe"] is None for linha in dados["linhas"]))

    def test_prova_inexistente(self):
        self.assertIsNone(blueprint.montar(self.semestre, "NAO-EXISTE"))


class TelasTests(BlueprintTestCase):
    def test_painel_exige_login_e_permissao_e_nao_expoe_estudantes(self):
        url = reverse("qualidade:blueprint")
        self.assertEqual(self.client.get(url).status_code, 302)
        self.gerar()
        self.client.force_login(self.coord)
        pagina = self.client.get(url, {"semestre": "2094.1"})
        self.assertContains(pagina, "Previsto")
        self.assertNotContains(pagina, "E0")
        self.assertContains(self.client.get(url, {"semestre": "9999.9"}), "Semestre não encontrado")

    def test_metas_validam_soma_e_auditam(self):
        self.client.force_login(self.coord)
        url = reverse("qualidade:blueprint_metas") + "?semestre=2094.1"
        ruim = {"dif_EF": "10", "dif_F": "20", "dif_M": "50", "dif_D": "10", "dif_ED": "5"}  # soma 95
        self.assertEqual(self.client.post(url, ruim).status_code, 200)
        self.assertFalse(MetaBlueprint.objects.exists())
        for invalida in ({"dif_EF": "abc"}, {"dif_EF": "150"}):
            self.assertEqual(self.client.post(url, invalida).status_code, 200)
        ok = {"dif_EF": "5", "dif_F": "20", "dif_M": "50", "dif_D": "20", "dif_ED": "5"}
        self.assertEqual(self.client.post(url, ok).status_code, 302)
        meta = MetaBlueprint.objects.get()
        self.assertEqual((meta.dificuldade["M"], meta.bloom), (50.0, {}))
        self.assertTrue(AcessoAuditoria.objects.filter(recurso="metas-blueprint").exists())
        self.gerar()
        self.assertContains(self.client.get(reverse("qualidade:blueprint"), {"semestre": "2094.1"}), "50")

    def test_metas_exigem_permissao_de_configuracao(self):
        nde = User.objects.create_user("nde", password="senha-de-teste-123", is_staff=True)
        nde.groups.add(Group.objects.get(name="NDE"))
        self.client.force_login(nde)
        self.assertEqual(
            self.client.get(reverse("qualidade:blueprint_metas"), {"semestre": "2094.1"}).status_code, 403
        )
        self.assertEqual(
            self.client.get(reverse("qualidade:blueprint"), {"semestre": "2094.1"}).status_code, 200
        )
