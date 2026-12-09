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
    path("elaboracao.csv", views.elaboracao_csv, name="elaboracao_csv"),
]
