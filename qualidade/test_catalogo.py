"""Catálogos editáveis (DCN, eixos, tarefas), classificação complementar e parâmetros da prova."""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from questoes.models import ComponenteCurricular, Periodo, Questao, Semestre

from . import classificacao, importador
from .models import AcessoAuditoria, ClassificacaoQuestao, ConfiguracaoProva, ItemMatriz
from .test_importacao import ALUNOS, ImportacaoTestCase, planilha, planilha_manual

User = get_user_model()
DADOS = {"processo": "AP", "justificativa": "Exige aplicar o conceito a um caso clínico."}


class CatalogoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.semestre = Semestre.objects.create(nome="2094.1", ativo=True)
        periodo = Periodo.objects.create(nome="4P", semestre=cls.semestre)
        comp = ComponenteCurricular.objects.create(nome="Clínica", periodo=periodo)
        cls.questao = Questao.objects.create(
            professor_nome="P",
            professor_email="p@example.com",
            componente=comp,
            enunciado="E",
            justificativa="J",
        )

    def entrar(self, grupo):
        usuario = User.objects.create_user(grupo.lower(), password="senha-de-teste-123", is_staff=True)
        usuario.groups.add(Group.objects.get(name=grupo))
        self.client.force_login(usuario)
        return usuario

    def test_lote_cria_atualiza_e_audita(self):
        self.entrar("Coordenação")
        url = reverse("qualidade:catalogo")
        self.client.post(
            url, {"tipo": "DCN", "acao": "lote", "lote": "1;Cuidado centrado na pessoa\n2;Gestão"}
        )
        self.client.post(url, {"tipo": "DCN", "acao": "lote", "lote": "2;Gestão em saúde"})
        self.assertEqual(ItemMatriz.objects.filter(tipo="DCN").count(), 2)
        self.assertEqual(ItemMatriz.objects.get(tipo="DCN", numero=2).texto, "Gestão em saúde")
        self.assertEqual(AcessoAuditoria.objects.filter(recurso="catalogo_matriz").count(), 2)

    def test_lote_invalido_nao_grava_nada(self):
        self.entrar("Coordenação")
        url = reverse("qualidade:catalogo")
        for ruim in ("1;ok\nsem separador", "1;ok\n1;repetido", "0;zero", "1;", ""):
            resposta = self.client.post(url, {"tipo": "EIXO", "acao": "lote", "lote": ruim})
            self.assertEqual(resposta.status_code, 200, ruim)
        self.assertFalse(ItemMatriz.objects.filter(tipo="EIXO").exists())
        self.assertEqual(self.client.get(url, {"tipo": "XX"}).status_code, 404)

    def test_so_a_coordenacao_edita_o_catalogo(self):
        self.entrar("NAPED")
        url = reverse("qualidade:catalogo")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(
            self.client.post(url, {"tipo": "DCN", "acao": "lote", "lote": "1;x"}).status_code, 403
        )

    def test_desativar_preserva_classificacoes(self):
        item = ItemMatriz.objects.create(tipo="TAREFA", numero=1, texto="Anamnese")
        usuario = self.entrar("Coordenação")
        classificacao.salvar(self.questao, usuario, {**DADOS, "complementos": [item.pk]})
        self.client.post(
            reverse("qualidade:catalogo"), {"tipo": "TAREFA", "acao": "alternar", "item": item.pk}
        )
        item.refresh_from_db()
        self.assertFalse(item.ativo)
        self.assertEqual(ClassificacaoQuestao.objects.get().complementos.count(), 1)

    def test_classificacao_complementar_valida_e_aparece_no_formulario(self):
        dcn = ItemMatriz.objects.create(tipo="DCN", numero=1, texto="Cuidado centrado na pessoa")
        inativo = ItemMatriz.objects.create(tipo="EIXO", numero=1, texto="Eixo inativo XYZ", ativo=False)
        usuario = self.entrar("NAPED")
        for invalido in ([inativo.pk], [999999], ["x"]):
            with self.assertRaises(ValidationError):
                classificacao.salvar(self.questao, usuario, {**DADOS, "complementos": invalido})
        pagina = self.client.get(reverse("qualidade:classificar_questao", args=[self.questao.pk]))
        self.assertContains(pagina, "Cuidado centrado na pessoa")
        self.assertNotContains(pagina, "Eixo inativo XYZ")
        classificacao.salvar(self.questao, usuario, {**DADOS, "complementos": [dcn.pk]})
        self.assertEqual(list(ClassificacaoQuestao.objects.get().complementos.all()), [dcn])

    def test_catalogo_vazio_nao_pede_nada(self):
        self.entrar("NAPED")
        pagina = self.client.get(reverse("qualidade:classificar_questao", args=[self.questao.pk]))
        self.assertNotContains(pagina, "Eixo transversal")


class ConfiguracaoProvaTests(ImportacaoTestCase):
    def test_sem_configuracao_vale_3_0(self):
        self.assertEqual(importador.parametros_prova("2026.2"), (Decimal("3.0"), None))

    def test_nota_maxima_configurada_vale_na_importacao(self):
        ConfiguracaoProva.objects.create(
            semestre=Semestre.objects.get(nome="2026.2"),
            nota_maxima="10.00",
            n_alternativas=4,
            atualizado_por="x",
        )
        registro, _ = importador.confirmar(self.previa(planilha(ALUNOS)).pk, "coord")
        prova = ProvaAplicadaDoRegistro(registro)
        self.assertEqual(prova.nota_maxima, Decimal("10.00"))
        # Ana: 6 de 6 acertos -> 10,00
        notas = sorted(r.nota for r in prova.resultados.using("resultados").all())
        self.assertEqual(notas[-1], Decimal("10.00"))

    def test_nota_manual_respeita_o_limite_configurado(self):
        ConfiguracaoProva.objects.create(
            semestre=Semestre.objects.get(nome="2026.2"), nota_maxima="10.00", atualizado_por="x"
        )
        registro = importador.criar_previa_manual(
            "coord", planilha_manual([("A", "Aluno Quatro", "8,5")]), semestre="2026.2", tipo="DESBLOQUEADO"
        )
        self.assertEqual(registro.resumo["erros"], 0)

    def test_tela_valida_e_audita(self):
        self.client.force_login(self.coord)
        url = reverse("qualidade:configuracao_prova") + "?semestre=2026.2"
        for ruim in (
            {"nota_maxima": "0"},
            {"nota_maxima": "11"},
            {"nota_maxima": "3,555"},
            {"nota_maxima": "x"},
        ):
            self.assertContains(self.client.post(url, {**ruim, "n_alternativas": ""}), "nota máxima")
        self.assertContains(
            self.client.post(url, {"nota_maxima": "3", "n_alternativas": "7"}), "alternativas"
        )
        self.assertFalse(ConfiguracaoProva.objects.exists())
        self.assertEqual(
            self.client.post(url, {"nota_maxima": "3,0", "n_alternativas": "5"}).status_code, 302
        )
        config = ConfiguracaoProva.objects.get()
        self.assertEqual((config.nota_maxima, config.n_alternativas), (Decimal("3.00"), 5))
        self.assertTrue(AcessoAuditoria.objects.filter(recurso="configuracao_prova").exists())

    def test_importar_usa_alternativas_configuradas_como_padrao(self):
        ConfiguracaoProva.objects.create(
            semestre=Semestre.objects.get(nome="2026.2"),
            nota_maxima="3",
            n_alternativas=5,
            atualizado_por="x",
        )
        self.client.force_login(self.coord)
        self.assertContains(self.client.get(reverse("qualidade:importar")), 'value="5"')

    def test_naped_nao_acessa_a_configuracao(self):
        usuario = User.objects.create_user("naped2", password="senha-de-teste-123", is_staff=True)
        usuario.groups.add(Group.objects.get(name="NAPED"))
        self.client.force_login(usuario)
        self.assertEqual(self.client.get(reverse("qualidade:configuracao_prova")).status_code, 403)


def ProvaAplicadaDoRegistro(registro):
    from .resultados.models import ProvaAplicada

    return ProvaAplicada.objects.using("resultados").get(
        semestre=registro.semestre, turma=registro.turma, codigo_prova=registro.resumo["codigo_prova"]
    )
