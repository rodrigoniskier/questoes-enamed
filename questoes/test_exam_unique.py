"""Regressões de seleção sem repetição, Residência e cartões independentes."""

from types import SimpleNamespace
from urllib.parse import urlencode

from django.contrib.auth import get_user_model
from django.core import signing
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from .exam_selection import identidade_questao, questoes_sao_unicas, selecionar_questoes_unicas
from .models import Alternativa, ComponenteCurricular, Periodo, Questao, Semestre


class SelecaoUnicaUnitTests(SimpleTestCase):
    def questao(self, pk, enunciado, texto_base="Caso clínico.", imagem=""):
        return SimpleNamespace(
            pk=pk,
            tipo_questao="RESPOSTA_UNICA",
            texto_base=texto_base,
            enunciado=enunciado,
            proposicao_dois="",
            imagem=imagem,
        )

    def test_copias_com_ids_diferentes_sao_reconhecidas(self):
        primeira = self.questao(1, "  Qual o diagnóstico? ")
        copia = self.questao(2, "qual o DIAGNÓSTICO?\n")
        self.assertEqual(identidade_questao(primeira), identidade_questao(copia))
        self.assertFalse(questoes_sao_unicas([primeira, copia]))
        self.assertEqual(len(selecionar_questoes_unicas([(1, [primeira, copia])], {1: 2})), 1)

    def test_emparelhamento_preserva_a_cota_dos_componentes(self):
        comum_a = self.questao(1, "Comando compartilhado")
        exclusivo_a = self.questao(2, "Comando exclusivo")
        comum_b = self.questao(3, "Comando compartilhado")
        escolhidas = selecionar_questoes_unicas(
            [(10, [comum_a, exclusivo_a]), (20, [comum_b])], {10: 1, 20: 1}
        )
        self.assertEqual([q.pk for q in escolhidas], [2, 3])
        self.assertTrue(questoes_sao_unicas(escolhidas))

    def test_sobras_nao_substituem_cotas_que_podem_ser_atendidas(self):
        primeira, segunda, sobra = (self.questao(pk, f"Comando {pk}") for pk in range(1, 4))
        escolhidas = selecionar_questoes_unicas(
            [(10, [primeira]), (20, [segunda, sobra])], {10: 1, 20: 1}, total=3
        )
        self.assertEqual(escolhidas[0].pk, primeira.pk)
        self.assertEqual({q.pk for q in escolhidas[1:]}, {segunda.pk, sobra.pk})

    def test_mesmo_comando_com_casos_ou_imagens_distintos_nao_e_duplicata(self):
        a = self.questao(1, "Qual o diagnóstico?", texto_base="Caso clínico A")
        b = self.questao(2, "Qual o diagnóstico?", texto_base="Caso clínico B")
        c = self.questao(3, "Qual o diagnóstico?", imagem="imagem1.jpg")
        d = self.questao(4, "Qual o diagnóstico?", imagem="imagem2.jpg")
        self.assertTrue(questoes_sao_unicas([a, b, c, d]))


class GeradorQuestaoUnicaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        semestre = Semestre.objects.create(nome="2027.1")
        periodo = Periodo.objects.create(nome="5º Período", semestre=semestre)
        cls.a = ComponenteCurricular.objects.create(
            nome="Clínica Médica", periodo=periodo, numero_questoes_prova=2
        )
        cls.b = ComponenteCurricular.objects.create(nome="Cirurgia", periodo=periodo, numero_questoes_prova=2)
        cls.gestor = get_user_model().objects.create_user("gerador-unico", is_staff=True)
        cls.q1 = cls.fazer(cls.a, "Comando igual", "INTEGRADA")
        cls.q2 = cls.fazer(cls.b, "  comando IGUAL  ", "INTEGRADA")
        cls.q3 = cls.fazer(cls.b, "Comando exclusivo", "INTEGRADA")
        cls.qr = cls.fazer(cls.a, "Questão de Residência", "RESIDENCIA")

    @classmethod
    def fazer(cls, componente, enunciado, uso):
        questao = Questao.objects.create(
            componente=componente,
            professor_nome="Professor",
            professor_email="docente@example.com",
            texto_base="História clínica do paciente.",
            enunciado=enunciado,
            justificativa="Gabarito comentado.",
            tipo_questao="RESPOSTA_UNICA",
            status="APROVADA",
            uso_prova=uso,
        )
        for indice, letra in enumerate("ABCD"):
            Alternativa.objects.create(questao=questao, texto=f"Alternativa {letra}", eh_correta=indice == 0)
        return questao

    def setUp(self):
        self.client.force_login(self.gestor)

    def test_gerador_omite_copia_e_mantem_questoes_unicas(self):
        resposta = self.client.get(
            reverse("prova_gerada"),
            {
                "componentes": [self.a.pk, self.b.pk],
                f"quantidade_{self.a.pk}": 1,
                f"quantidade_{self.b.pk}": 2,
            },
        )
        self.assertEqual(resposta.status_code, 200)
        escolhidas = resposta.context["questoes_selecionadas"]
        self.assertEqual({q.pk for q in escolhidas}, {self.q1.pk, self.q3.pk})
        self.assertTrue(questoes_sao_unicas(escolhidas))

    def preparar_reposicao(self):
        ComponenteCurricular.objects.filter(pk__in=[self.a.pk, self.b.pk]).update(numero_questoes_prova=25)
        anterior = ComponenteCurricular.objects.create(
            nome="Cirurgia (cadastro anterior)", periodo=self.b.periodo, consolidado_em=self.b
        )
        exclusivas = [self.fazer(self.a, f"Reposição {i}", "REPOSICAO") for i in range(17)]
        comuns = [self.fazer(self.b, f"Ambas {i}", "AMBAS") for i in range(32)]
        comuns.append(self.fazer(anterior, "Ambas do cadastro anterior", "AMBAS"))
        Questao.objects.filter(pk=comuns[-1].pk).update(status="APROVADA_SUGESTOES")
        self.fazer(self.b, "  REPOSIÇÃO 0 ", "AMBAS")
        parametros = {
            "tipo_prova": "reposicao",
            "componentes": [self.a.pk, self.b.pk, anterior.pk],
            "preflight": "1",
        }
        return parametros, exclusivas, comuns

    def test_reposicao_completa_cinquenta_com_sobras_dos_bancos_selecionados(self):
        parametros, exclusivas, comuns = self.preparar_reposicao()
        url = reverse("prova_gerada")
        previa = self.client.get(url, parametros)
        self.assertEqual(previa.status_code, 200)
        dados = previa.json()
        self.assertEqual(dados["total"], 50)
        self.assertEqual(
            {
                item["componente"]: (item["solicitadas"], item["selecionadas"])
                for item in dados["ajustes_reposicao"]
            },
            {self.a.nome: (25, 17), self.b.nome: (25, 33)},
        )

        prova = self.client.get(dados["url_abertura"])
        self.assertEqual(prova.status_code, 200)
        self.assertEqual(prova.context["codigo_prova"], dados["codigo_prova"])
        self.assertEqual(len(prova.context["questao_ids"]), 50)
        self.assertIn(comuns[-1].pk, prova.context["questao_ids"])
        self.assertEqual({q.pk for q in prova.context["componentes"]}, {self.a.pk, self.b.pk})
        self.assertTrue(questoes_sao_unicas(prova.context["questoes_selecionadas"]))
        self.assertEqual(set(prova.context["questao_ids"]), {q.pk for q in exclusivas + comuns})
        self.assertContains(prova, 'class="cartao-numero">050</span>')
        csv_url = reverse("prova_gabarito_csv") + "?" + prova.context["parametros_gabarito"]
        gabarito = self.client.get(csv_url)
        self.assertEqual(gabarito.status_code, 200)
        self.assertEqual(len(gabarito.content.decode("utf-8-sig").splitlines()), 51)

        dados_txt = self.client.get(
            url, {**parametros, "formato_txt": "1", f"quantidade_{self.a.pk}": 24}
        ).json()
        self.assertEqual(dados_txt["total"], 50)
        txt = self.client.get(dados_txt["url_abertura"])
        self.assertEqual(txt.status_code, 200)
        self.assertEqual(len(txt.content.decode().split("\n\n")), 50)

    def test_reposicao_informa_falta_de_questoes_elegiveis_e_unicas(self):
        parametros, _, comuns = self.preparar_reposicao()
        Questao.objects.filter(pk=comuns[0].pk).update(status="PENDENTE")
        Questao.objects.filter(pk=comuns[1].pk).update(excluida_em=timezone.now())
        fora = ComponenteCurricular.objects.create(nome="Outro banco", periodo=self.a.periodo)
        self.fazer(fora, "Questão fora da seleção", "REPOSICAO")

        url = reverse("prova_gerada")
        previa = self.client.get(url, parametros)
        self.assertEqual(previa.status_code, 400)
        self.assertIn("Há somente 48 questões distintas", previa.json()["erro"])
        self.assertNotIn("url_abertura", previa.json())
        parametros.pop("preflight")
        resposta = self.client.get(url + "?" + urlencode(parametros, doseq=True), follow=True)
        self.assertContains(resposta, "Há somente 48 questões distintas")

    def test_reposicao_revalida_destino_das_questoes_ao_abrir_previa(self):
        parametros, _, comuns = self.preparar_reposicao()
        previa = self.client.get(reverse("prova_gerada"), parametros).json()
        Questao.objects.filter(pk=comuns[-1].pk).update(uso_prova="INTEGRADA")
        resposta = self.client.get(previa["url_abertura"], follow=True)
        self.assertContains(resposta, "A seleção da prova foi modificada.")

    def test_resposta_multipla_com_outras_afirmativas_e_um_item_distinto(self):
        a = self.fazer(self.a, "Analise as afirmativas.", "REPOSICAO")
        b = self.fazer(self.b, "Analise as afirmativas.", "AMBAS")
        Questao.objects.filter(pk__in=[a.pk, b.pk]).update(tipo_questao="MULTIPLA_ESCOLHA")
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertFalse(questoes_sao_unicas([a, b]))
        b.alternativas.filter(texto="Alternativa A").update(texto="Outra afirmativa verdadeira")
        self.assertTrue(questoes_sao_unicas([a, b]))

    def test_residencia_seleciona_apenas_destino_correto(self):
        resposta = self.client.get(
            reverse("prova_gerada"),
            {
                "componentes": [self.a.pk],
                "tipo_prova": "residencia",
                f"quantidade_{self.a.pk}": 1,
            },
        )
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual([q.pk for q in resposta.context["questoes_selecionadas"]], [self.qr.pk])
        self.assertEqual(resposta.context["titulo_topo"], "PROVA DE RESIDÊNCIA MÉDICA - UNIPÊ")

    def test_token_assinado_com_questoes_repetidas_e_rejeitado(self):
        token = signing.dumps(
            {
                "usuario": self.gestor.pk,
                "ids": [self.q1.pk, self.q2.pk],
                "tipo_prova": "integrada",
                "exportar_txt": False,
                "codigo": "teste",
            },
            salt="questoes.prova.preflight.v1",
        )
        resposta = self.client.get(reverse("prova_gerada"), {"prova_token": token}, follow=True)
        self.assertContains(resposta, "questões repetidas")

    def test_botoes_dos_cartoes_nao_dependem_da_selecao_de_componentes(self):
        resposta = self.client.get(reverse("pagina_gerar_prova"))
        self.assertContains(
            resposta,
            """const submitButtons = document.querySelectorAll('form[action="{% url 'prova_gerada' %}"] button[type="submit"]');""".replace(
                "{% url 'prova_gerada' %}", reverse("prova_gerada")
            ),
        )
        self.assertContains(resposta, "Gerar cartão avulso")
        self.assertContains(resposta, "Gerar somente o cartão de respostas")
