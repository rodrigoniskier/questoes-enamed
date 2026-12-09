"""Plano de Desenvolvimento Docente: sugestões agregadas, permissões, validação e auditoria."""

from datetime import date

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

from questoes.models import ComponenteCurricular, Periodo, Questao, Semestre

from . import desenvolvimento
from .models import AcaoDesenvolvimento, AcessoAuditoria, AvaliacaoChecklist, CriterioChecklist

User = get_user_model()


class DesenvolvimentoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.semestre = Semestre.objects.create(nome="2093.1", ativo=True)
        periodo = Periodo.objects.create(nome="4P", semestre=cls.semestre)
        comp = ComponenteCurricular.objects.create(nome="Clínica", periodo=periodo)
        cls.questoes = [
            Questao.objects.create(
                professor_nome="Prof. Sigiloso",
                professor_email="p@example.com",
                componente=comp,
                enunciado="E",
                justificativa="J",
            )
            for _ in range(2)
        ]
        cls.criterio = CriterioChecklist.objects.filter(ativo=True).first()
        autor = User.objects.create_user("avaliador")
        for questao, situacao in zip(cls.questoes, ("ATENDE", "NAO_ATENDE")):
            AvaliacaoChecklist.objects.create(
                questao=questao, criterio=cls.criterio, situacao=situacao, avaliador=autor
            )

    def entrar(self, grupo):
        usuario = User.objects.create_user(grupo.lower(), password="senha-de-teste-123", is_staff=True)
        usuario.groups.add(Group.objects.get(name=grupo))
        self.client.force_login(usuario)

    def dados(self, **extra):
        base = {"tema": "CHECKLIST", "titulo": "Oficina de enunciados", "situacao": "PLANEJADA"}
        return {**base, **extra}

    def test_sugestoes_sao_agregadas_e_sem_nomes(self):
        itens = desenvolvimento.sugestoes(self.semestre)
        self.assertEqual([i["tema"] for i in itens], ["CHECKLIST"])
        self.assertIn("50.0%", itens[0]["indicador"])
        self.assertNotIn("Sigiloso", str(itens))

    def test_sugestoes_vazias_sem_dados(self):
        vazio = Semestre.objects.create(nome="2093.2")
        self.assertEqual(desenvolvimento.sugestoes(vazio), [])

    def test_painel_visivel_ao_nde_sem_botoes_de_edicao(self):
        self.entrar("NDE")
        pagina = self.client.get(reverse("qualidade:desenvolvimento"), {"semestre": "2093.1"})
        self.assertContains(pagina, "Indicadores que podem motivar ações")
        self.assertNotContains(pagina, "Criar ação")
        self.assertNotContains(pagina, "Sigiloso")
        self.assertContains(
            self.client.get(reverse("qualidade:desenvolvimento"), {"semestre": "x"}), "não encontrado"
        )

    def test_nde_nao_cria_nem_edita(self):
        self.entrar("NDE")
        url = reverse("qualidade:desenvolvimento_nova") + "?semestre=2093.1"
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, self.dados()).status_code, 403)
        self.assertFalse(AcaoDesenvolvimento.objects.exists())

    def test_naped_cria_acao_auditada_e_sem_dado_pessoal(self):
        self.entrar("NAPED")
        url = reverse("qualidade:desenvolvimento_nova") + "?semestre=2093.1"
        resposta = self.client.post(url, self.dados(prazo="2093-03-01", responsavel="NAPED"))
        self.assertEqual(resposta.status_code, 302)
        acao = AcaoDesenvolvimento.objects.get()
        self.assertEqual(
            (acao.prazo, acao.criado_por, acao.situacao), (date(2093, 3, 1), "naped", "PLANEJADA")
        )
        auditoria = AcessoAuditoria.objects.get(recurso="plano_desenvolvimento")
        self.assertEqual(auditoria.filtros, {"semestre": "2093.1"})

    def test_formulario_traz_sugestao_preenchida_sem_salvar(self):
        self.entrar("NAPED")
        url = reverse("qualidade:desenvolvimento_nova")
        pagina = self.client.get(url, {"semestre": "2093.1", "tema": "BLOOM", "titulo": "Sugestão"})
        self.assertContains(pagina, 'value="Sugestão"')
        self.assertFalse(AcaoDesenvolvimento.objects.exists())

    def test_validacao_preserva_o_que_foi_digitado(self):
        self.entrar("NAPED")
        url = reverse("qualidade:desenvolvimento_nova") + "?semestre=2093.1"
        for ruim in ({"titulo": "abc"}, {"tema": "X"}, {"prazo": "31/02/2093"}, {"situacao": "FEITA"}):
            resposta = self.client.post(url, self.dados(descricao="texto preenchido", **ruim))
            self.assertEqual(resposta.status_code, 200, ruim)
            self.assertContains(resposta, "texto preenchido")
        self.assertFalse(AcaoDesenvolvimento.objects.exists())
        self.assertFalse(AcessoAuditoria.objects.filter(recurso="plano_desenvolvimento").exists())

    def test_edicao_muda_situacao_e_semestre_inexistente_404(self):
        self.entrar("Coordenação")
        acao = AcaoDesenvolvimento.objects.create(
            semestre=self.semestre, tema="OUTRO", titulo="Roda de conversa", criado_por="x"
        )
        url = reverse("qualidade:desenvolvimento_editar", args=[acao.pk])
        self.client.post(url, self.dados(titulo="Roda de conversa", tema="OUTRO", situacao="REALIZADA"))
        acao.refresh_from_db()
        self.assertEqual(acao.situacao, "REALIZADA")
        self.assertEqual(
            self.client.get(reverse("qualidade:desenvolvimento_editar", args=[9999])).status_code, 404
        )
        self.assertEqual(
            self.client.get(reverse("qualidade:desenvolvimento_nova") + "?semestre=x").status_code, 404
        )

    def test_anonimo_vai_para_login(self):
        self.assertEqual(self.client.get(reverse("qualidade:desenvolvimento")).status_code, 302)
