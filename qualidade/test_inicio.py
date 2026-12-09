"""Página inicial: cada perfil vê só os atalhos que pode abrir."""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

User = get_user_model()


class InicioAtalhosTests(TestCase):
    def pagina(self, grupo):
        usuario = User.objects.create_user(grupo.lower(), password="senha-de-teste-123", is_staff=True)
        usuario.groups.add(Group.objects.get(name=grupo))
        self.client.force_login(usuario)
        return self.client.get(reverse("qualidade:inicio"))

    def test_nde_ve_paineis_agregados_sem_configuracao_nem_dados_identificados(self):
        pagina = self.pagina("NDE")
        for url in ("graficos", "psicometria", "alertas", "lacunas", "relatorio"):
            self.assertContains(pagina, reverse(f"qualidade:{url}"))
        for url in ("alertas_configurar", "catalogo", "configuracao_prova", "importar", "exportar_notas"):
            self.assertNotContains(pagina, reverse(f"qualidade:{url}"))
        self.assertNotContains(pagina, "Dados identificados")

    def test_coordenacao_ve_configuracao_e_atalhos_de_gestao(self):
        pagina = self.pagina("Coordenação")
        for url in (
            "alertas_configurar",
            "psicometria_configurar",
            "blueprint_metas",
            "catalogo",
            "importar",
        ):
            self.assertContains(pagina, reverse(f"qualidade:{url}"))
        self.assertContains(pagina, "audit-atalho")

    def test_etapas_em_ordem_e_caixa_de_orientacao(self):
        pagina = self.pagina("Coordenação").content.decode()
        self.assertIn("Ordem sugerida de uso", pagina)
        titulos = ["Prepare o semestre", "Elabore e revise as questões", "Importe os resultados"]
        titulos += ["Analise os resultados", "Aja e registre"]
        posicoes = [pagina.index(f"</span>{t}</h2>") for t in titulos]
        self.assertEqual(posicoes, sorted(posicoes))
        self.assertLess(pagina.index("Aja e registre</h2>"), pagina.index("Dados identificados</h2>"))
        # dentro da etapa 1, "O que falta definir" vem antes dos parâmetros
        self.assertLess(
            pagina.index(reverse("qualidade:lacunas")), pagina.index(reverse("qualidade:configuracao_prova"))
        )

    def test_anonimo_vai_para_login(self):
        self.assertEqual(self.client.get(reverse("qualidade:inicio")).status_code, 302)
