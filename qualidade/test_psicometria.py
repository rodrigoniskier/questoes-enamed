"""Psicometria: cálculos conferidos à mão, configuração obrigatória, permissões e exportação."""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from questoes.models import Semestre

from . import psicometria, services
from .models import AcessoAuditoria, ConfiguracaoPsicometria
from .resultados.models import Estudante, ProvaAplicada, ResultadoProva

User = get_user_model()
CORTES = [0.2, 0.4, 0.6, 0.8]


class CalculoTests(SimpleTestCase):
    # 4 estudantes, 3 questões, gabarito ABC.
    GAB = "ABC"
    RESP = ["ABC", "ABA", "AAA", "CCA"]

    def analisar(self, resp=None, anuladas=frozenset(), n_min=2):
        return psicometria.analisar(self.GAB, resp or self.RESP, set(anuladas), CORTES, 0.2, n_min)

    def test_dificuldade_e_classes(self):
        itens = {i["numero"]: i for i in self.analisar()["itens"]}
        self.assertAlmostEqual(itens[1]["p"], 0.75)
        self.assertAlmostEqual(itens[2]["p"], 0.50)
        self.assertAlmostEqual(itens[3]["p"], 0.25)
        self.assertEqual(
            (itens[1]["classe"], itens[2]["classe"], itens[3]["classe"]), ("Fácil", "Média", "Difícil")
        )

    def test_discriminacao_ponto_bisserial_corrigida(self):
        itens = {i["numero"]: i for i in self.analisar()["itens"]}
        # Q1: acertou [1,1,1,0]; total nas demais [2,1,0,0] -> correlação positiva
        self.assertGreater(itens[1]["r_pb"], 0.5)
        self.assertGreater(itens[1]["d"], 0)

    def test_branco_conta_como_nao_acerto_e_aparece_no_percentual(self):
        item = self.analisar(["A--", "ABC"])["itens"][1]
        self.assertAlmostEqual(item["pct_branco"], 50.0)
        self.assertAlmostEqual(item["p"], 0.5)

    def test_anulada_fica_fora_de_tudo(self):
        r = self.analisar(anuladas={2})
        self.assertTrue(r["itens"][1]["anulada"])
        self.assertEqual(r["prova"]["itens_validos"], 2)

    def test_item_invertido_gera_alerta_de_discriminacao_negativa_e_distrator_forte(self):
        # Q1 (gabarito A): quem vai bem no resto erra Q1 escolhendo B; quem vai mal acerta Q1.
        resp = ["BBC", "BBC", "BBC", "ACA", "ACA", "ACA"]
        item = self.analisar(resp)["itens"][0]
        self.assertAlmostEqual(item["r_pb"], -1.0)
        self.assertTrue(any("negativa" in a for a in item["alertas"]))
        b = next(d for d in item["distratores"] if d["letra"] == "B")
        self.assertTrue(b["atrai_fortes"])
        self.assertAlmostEqual(b["pct"], 50.0)

    def test_distrator_pouco_escolhido(self):
        item = self.analisar(["ABC"] * 30 + ["CBC"])["itens"][0]
        c = next(d for d in item["distratores"] if d["letra"] == "C")
        self.assertTrue(c["pouco_escolhido"])  # 1 de 31 = 3,2%, abaixo de 5%

    def test_kr20_com_variancia_nula_ou_amostra_minima(self):
        igual = self.analisar(["ABC", "ABC", "ABC"])
        self.assertIsNone(igual["prova"]["kr20"])
        uma = self.analisar(["ABC"])
        self.assertIsNone(uma["prova"]["kr20"])
        normal = self.analisar(["ABC", "ABC", "ABA", "AAA", "CCA", "CCC"])
        self.assertIsNotNone(normal["prova"]["kr20"])
        self.assertLessEqual(normal["prova"]["kr20"], 1.0)

    def test_amostra_pequena_e_sem_estudantes(self):
        self.assertTrue(self.analisar(n_min=10)["prova"]["amostra_pequena"])
        vazio = psicometria.analisar("ABC", [], set(), CORTES, 0.2, 2)
        self.assertEqual(vazio["prova"]["alunos"], 0)
        self.assertEqual(vazio["itens"][0]["p"], 0.0)

    def test_classe_nos_limites(self):
        self.assertEqual(psicometria.classe_dificuldade(0.0, CORTES), "Extremamente difícil")
        self.assertEqual(psicometria.classe_dificuldade(0.4, CORTES), "Média")
        self.assertEqual(psicometria.classe_dificuldade(0.95, CORTES), "Extremamente fácil")


class PainelTests(TestCase):
    databases = {"default", "resultados"}

    @classmethod
    def setUpTestData(cls):
        cls.semestre = Semestre.objects.create(nome="2095.2", ativo=True)
        for turma, anuladas in (("P6A", [3]), ("P6B", [])):
            prova = ProvaAplicada.objects.using("resultados").create(
                semestre="2095.2",
                turma=turma,
                codigo_prova="COD-123456",
                n_questoes=3,
                n_alternativas=4,
                gabarito="ABC",
                anuladas=anuladas,
                nota_maxima="3.0",
                arquivo_sha256=turma * 20,
                importado_por="x",
            )
            for i, resp in enumerate(["ABC", "ABA", "AAA", "CCA"]):
                est = Estudante.objects.using("resultados").create(
                    codigo=f"{turma}{i:013d}", nome=f"E {turma}{i}"
                )
                ResultadoProva.objects.using("resultados").create(
                    prova=prova, estudante=est, respostas=resp, marcadas=3, acertos=1, nota="1.00"
                )
        cls.coord = User.objects.create_user("coord", password="senha-de-teste-123", is_staff=True)
        cls.coord.groups.add(Group.objects.get(name="Coordenação"))

    def configurar(self):
        return ConfiguracaoPsicometria.objects.create(
            semestre=self.semestre,
            corte_1="0.2",
            corte_2="0.4",
            corte_3="0.6",
            corte_4="0.8",
            discriminacao_minima="0.2",
            n_minimo=10,
            atualizado_por="coord",
        )

    def test_carrega_grupo_unindo_turmas_e_avisando_anuladas(self):
        grupo = services.carregar_grupo("2095.2", "COD-123456")
        self.assertEqual(
            (len(grupo["respostas"]), grupo["anuladas"], grupo["anuladas_divergem"]), (8, {3}, True)
        )
        self.assertIsNone(services.carregar_grupo("2095.2", "NAO-EXISTE"))

    def test_exige_configuracao_antes_de_analisar(self):
        self.client.force_login(self.coord)
        pagina = self.client.get(reverse("qualidade:psicometria"), {"semestre": "2095.2"})
        self.assertContains(pagina, "ainda não foram definidas")
        self.assertNotContains(pagina, "KR-20")

    def test_painel_com_configuracao_e_sem_dados_pessoais(self):
        self.configurar()
        self.client.force_login(self.coord)
        pagina = self.client.get(reverse("qualidade:psicometria"), {"semestre": "2095.2"})
        self.assertContains(pagina, "KR-20")
        self.assertContains(pagina, "Amostra abaixo do mínimo")
        self.assertContains(pagina, "união")
        self.assertNotContains(pagina, "E P6A0")

    def test_permissoes(self):
        self.configurar()
        url, csv = reverse("qualidade:psicometria"), reverse("qualidade:psicometria_csv")
        self.assertEqual(self.client.get(url).status_code, 302)
        nde = User.objects.create_user("nde", password="senha-de-teste-123", is_staff=True)
        nde.groups.add(Group.objects.get(name="NDE"))
        self.client.force_login(nde)
        self.assertEqual(self.client.get(url, {"semestre": "2095.2"}).status_code, 200)
        self.assertEqual(
            self.client.get(reverse("qualidade:psicometria_configurar"), {"semestre": "2095.2"}).status_code,
            403,
        )
        self.assertEqual(self.client.get(csv, {"semestre": "2095.2"}).status_code, 200)

    def test_csv_audita_e_nao_existe_sem_configuracao(self):
        self.client.force_login(self.coord)
        csv = reverse("qualidade:psicometria_csv")
        self.assertEqual(self.client.get(csv, {"semestre": "2095.2"}).status_code, 404)
        self.configurar()
        resposta = self.client.get(csv, {"semestre": "2095.2"})
        self.assertContains(resposta, "Anulada")
        self.assertTrue(
            AcessoAuditoria.objects.filter(recurso="psicometria", acao="EXPORTAR_AGREGADO").exists()
        )

    def test_configurar_valida_e_audita(self):
        self.client.force_login(self.coord)
        url = reverse("qualidade:psicometria_configurar") + "?semestre=2095.2"
        base = {
            "corte_1": "0,2",
            "corte_2": "0,4",
            "corte_3": "0,6",
            "corte_4": "0,8",
            "discriminacao_minima": "0,2",
            "n_minimo": "30",
        }
        for ruim in (
            {"corte_2": "0,1"},
            {"corte_4": "1"},
            {"n_minimo": "1"},
            {"corte_1": "abc"},
            {"discriminacao_minima": "2"},
        ):
            resposta = self.client.post(url, {**base, **ruim})
            self.assertEqual(resposta.status_code, 200, ruim)
            self.assertFalse(ConfiguracaoPsicometria.objects.exists())
        self.assertEqual(self.client.post(url, base).status_code, 302)
        self.assertEqual(float(ConfiguracaoPsicometria.objects.get().corte_1), 0.2)
        self.assertTrue(AcessoAuditoria.objects.filter(acao="CONFIGURAR", recurso="psicometria").exists())
