from django.urls import path

from . import views

app_name = "qualidade"

urlpatterns = [
    path("", views.inicio, name="inicio"),
    path("elaboracao/", views.elaboracao, name="elaboracao"),
    path("checklist/", views.checklist_lista, name="checklist_lista"),
    path("checklist/<int:pk>/", views.checklist_questao, name="checklist_questao"),
    path("classificar/<int:pk>/", views.classificar_questao, name="classificar_questao"),
    path("importar/", views.importar, name="importar"),
    path("importar/<int:pk>/", views.importar_previa, name="importar_previa"),
    path("psicometria/", views.psicometria_painel, name="psicometria"),
    path("psicometria.csv", views.psicometria_csv, name="psicometria_csv"),
    path("psicometria/configurar/", views.psicometria_configurar, name="psicometria_configurar"),
    path("blueprint/", views.blueprint_painel, name="blueprint"),
    path("blueprint/metas/", views.blueprint_metas, name="blueprint_metas"),
    path("resultados/", views.resultados_painel, name="resultados"),
    path("resultados.csv", views.resultados_csv, name="resultados_csv"),
    path("evolucao/", views.evolucao_painel, name="evolucao"),
    path("evolucao.csv", views.evolucao_csv, name="evolucao_csv"),
    path("exportar-notas/", views.exportar_notas, name="exportar_notas"),
    path("desenvolvimento/", views.desenvolvimento_painel, name="desenvolvimento"),
    path("desenvolvimento/acao/", views.desenvolvimento_acao, name="desenvolvimento_nova"),
    path("desenvolvimento/acao/<int:pk>/", views.desenvolvimento_acao, name="desenvolvimento_editar"),
    path("catalogo/", views.catalogo_matriz, name="catalogo"),
    path("configuracao-prova/", views.configuracao_prova, name="configuracao_prova"),
    path("alertas/", views.alertas_painel, name="alertas"),
    path("alertas/configurar/", views.alertas_configurar, name="alertas_configurar"),
    path("lacunas/", views.lacunas_painel, name="lacunas"),
    path("relatorio/", views.relatorio_exportar, name="relatorio"),
    path("graficos/", views.graficos_painel, name="graficos"),
    path("graficos/dados/", views.graficos_dados, name="graficos_dados"),
    path("elaboracao.csv", views.elaboracao_csv, name="elaboracao_csv"),
]
