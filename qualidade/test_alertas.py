"""Alertas por limiar: só há alerta onde há limiar; permissões, validação, auditoria e degradação."""

from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import DatabaseError
from django.urls import reverse

from questoes.models import Semestre

from . import alertas, lacunas, relatorio
from .models import (
    AcessoAuditoria,
    AvaliacaoChecklist,
    ClassificacaoQuestao,
    CriterioChecklist,
    ItemMatriz,
    LimiaresAlerta,
)
from .test_resultados import Base

User = get_user_model()


class AlertasBase(Base):
    @classmethod
    def setUpTestData(cls):
        cls.semestre, cls.qs = cls.criar_semestre("2097.1", "ALE111-ALE222", ["AB", "AB", "AA", "CC"])
        autor = User.objects.create_user("avaliador")
        criterio = CriterioChecklist.objects.filter(ativo=True).first()
        cls.criterio = criterio
        for questao, situacao in zip(cls.qs, ("ATENDE", "NAO_ATENDE")):
            AvaliacaoChecklist.objects.create(
                questao=questao, criterio=criterio, situacao=situacao, avaliador=autor
            )
        ClassificacaoQuestao.objects.create(
            questao=cls.qs[0],
            processo="AP",
            justificativa="x" * 30,
            competencia=ItemMatriz.objects.get(tipo="COMPETENCIA", numero=3),
            confirmado_em="2097-01-01T00:00:00Z",
        )

    def limiares(self, **campos):
        return LimiaresAlerta.objects.update_or_create(
            semestre=self.semestre, defaults={"atualizado_por": "x", **campos}
        )[0]

    def entrar(self, grupo):
        usuario = User.objects.create_user(grupo.lower(), password="senha-de-teste-123", is_staff=True)
        usuario.groups.add(Group.objects.get(name=grupo))
        self.client.force_login(usuario)


class LevantarTests(AlertasBase):
    def test_sem_limiares_nao_ha_alerta_nem_numero_inventado(self):
        r = alertas.levantar(self.semestre)
        self.assertFalse(r["configurado"])
        self.assertEqual(r["alertas"], [])
        self.assertIn("Nenhum limiar", r["avisos"][0])
        self.limiares()  # linha existente, mas todos vazios
        self.assertFalse(alertas.levantar(self.semestre)["configurado"])

    def test_checklist_alerta_so_abaixo_do_limiar(self):
        self.limiares(checklist_minimo_pct=Decimal("60"))
        r = alertas.levantar(self.semestre)
        self.assertEqual([a["area"] for a in r["alertas"]], ["Check list"])
        self.assertIn("50,0%", r["alertas"][0]["mensagem"])
        self.limiares(checklist_minimo_pct=Decimal("40"))
        self.assertEqual(alertas.levantar(self.semestre)["alertas"], [])
        self.assertTrue(alertas.levantar(self.semestre)["configurado"])

    def test_limiar_nao_definido_nao_gera_alerta_de_outra_area(self):
        self.limiares(checklist_minimo_pct=Decimal("60"))
        areas = {a["area"] for a in alertas.levantar(self.semestre)["alertas"]}
        self.assertEqual(areas, {"Check list"})

    def test_kr20_e_dificuldade_media_por_componente(self):
        self.limiares(
            kr20_minimo=Decimal("0.999"), p_medio_minimo=Decimal("0.9"), p_medio_maximo=Decimal("0.1")
        )
        r = alertas.levantar(self.semestre)
        areas = [a["area"] for a in r["alertas"]]
        self.assertIn("Dificuldade", areas)
        self.assertTrue("Confiabilidade" in areas or any("KR-20 indisponível" in a for a in r["avisos"]))
        textos = " ".join(a["mensagem"] for a in r["alertas"])
        self.assertNotIn("Aluno", textos)

    def test_resultados_sem_faixas_da_psicometria_avisam(self):
        semestre, _ = self.criar_semestre("2097.2", "ALE333-ALE444", ["AB", "AB"], config=False)
        LimiaresAlerta.objects.create(semestre=semestre, kr20_minimo="0.7", atualizado_por="x")
        r = alertas.levantar(semestre)
        self.assertEqual(r["alertas"], [])
        self.assertTrue(any("faixas da psicometria" in a for a in r["avisos"]))

    def test_banco_privado_indisponivel_e_falha_de_leitura_viram_aviso(self):
        self.limiares(checklist_minimo_pct=Decimal("60"), kr20_minimo=Decimal("0.7"))
        r = alertas.levantar(self.semestre, banco_privado_ok=False)
        self.assertEqual(len(r["alertas"]), 1)
        self.assertTrue(any("indisponível" in a for a in r["avisos"]))
        with mock.patch("qualidade.alertas.services.grupos_de_prova", side_effect=DatabaseError("x")):
            r = alertas.levantar(self.semestre)
        self.assertEqual(len(r["alertas"]), 1)
        self.assertTrue(any("Não foi possível ler" in a for a in r["avisos"]))


class ViewsTests(AlertasBase):
    def test_nde_ve_painel_mas_nao_configura(self):
        self.limiares(checklist_minimo_pct=Decimal("60"))
        self.entrar("NDE")
        pagina = self.client.get(reverse("qualidade:alertas"), {"semestre": "2097.1"})
        self.assertContains(pagina, "50,0%")
        self.assertNotContains(pagina, "Definir limiares")
        url = reverse("qualidade:alertas_configurar") + "?semestre=2097.1"
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, {"kr20_minimo": "0.7"}).status_code, 403)
        self.assertEqual(LimiaresAlerta.objects.get().kr20_minimo, None)

    def test_anonimo_vai_para_login_e_semestre_invalido(self):
        self.assertEqual(self.client.get(reverse("qualidade:alertas")).status_code, 302)
        self.entrar("Coordenação")
        self.assertContains(
            self.client.get(reverse("qualidade:alertas"), {"semestre": "x"}), "não encontrado"
        )
        self.assertEqual(
            self.client.get(reverse("qualidade:alertas_configurar"), {"semestre": "x"}).status_code, 404
        )

    def test_coordenacao_salva_com_virgula_e_audita_sem_valores_pessoais(self):
        self.entrar("Coordenação")
        url = reverse("qualidade:alertas_configurar") + "?semestre=2097.1"
        r = self.client.post(url, {"checklist_minimo_pct": "70,5", "kr20_minimo": "0,7"})
        self.assertEqual(r.status_code, 302)
        salvo = LimiaresAlerta.objects.get()
        self.assertEqual(
            (salvo.checklist_minimo_pct, salvo.kr20_minimo), (Decimal("70.50"), Decimal("0.700"))
        )
        self.assertIsNone(salvo.atraso_maximo_pct)
        self.assertEqual(salvo.atualizado_por, "coordenação")
        auditoria = AcessoAuditoria.objects.get(recurso="limiares_alerta")
        self.assertEqual(auditoria.filtros, {"semestre": "2097.1"})

    def test_valores_invalidos_preservam_o_digitado_e_nao_gravam(self):
        self.entrar("Coordenação")
        url = reverse("qualidade:alertas_configurar") + "?semestre=2097.1"
        ruins = [
            {"checklist_minimo_pct": "101"},
            {"checklist_minimo_pct": "-1"},
            {"kr20_minimo": "1,5"},
            {"kr20_minimo": "abc"},
            {"kr20_minimo": "NaN"},
            {"kr20_minimo": "0.1234"},
            {"p_medio_minimo": "0.8", "p_medio_maximo": "0.5"},
        ]
        for ruim in ruins:
            r = self.client.post(url, {"atraso_maximo_pct": "33", **ruim})
            self.assertEqual(r.status_code, 200, ruim)
            self.assertContains(r, 'value="33"')
        self.assertFalse(LimiaresAlerta.objects.exists())
        self.assertFalse(AcessoAuditoria.objects.filter(recurso="limiares_alerta").exists())

    def test_salvar_em_branco_remove_limiar(self):
        self.limiares(kr20_minimo=Decimal("0.7"))
        self.entrar("Coordenação")
        self.client.post(reverse("qualidade:alertas_configurar") + "?semestre=2097.1", {})
        self.assertIsNone(LimiaresAlerta.objects.get().kr20_minimo)


class IntegracoesTests(AlertasBase):
    def test_lacunas_lista_limiares_como_opcional(self):
        def item(itens):
            return next(i for i in itens if i["nome"].startswith("Limiares de alerta"))

        antes = item(lacunas.levantar(self.semestre))
        self.assertFalse(antes["definido"])
        self.assertFalse(antes["obrigatorio"])
        self.limiares(kr20_minimo=Decimal("0.7"))
        self.assertTrue(item(lacunas.levantar(self.semestre))["definido"])

    def test_secao_do_relatorio(self):
        vazio = relatorio.montar(self.semestre, ["alertas"])["secoes"][0]
        self.assertIn("Nenhum limiar", vazio["notas"][0])
        self.limiares(checklist_minimo_pct=Decimal("60"))
        secao = relatorio.montar(self.semestre, ["alertas"])["secoes"][0]
        self.assertEqual([t["titulo"] for t in secao["tabelas"]], ["Limiares definidos", "Alertas"])
        self.assertIn("1 alertas em 1 limiares", secao["notas"][0])

    def test_semestre_sem_dados_nao_quebra(self):
        vazio = Semestre.objects.create(nome="2097.9")
        self.assertFalse(alertas.levantar(vazio)["configurado"])
