from django.urls import path

from . import views

app_name = "qualidade"

urlpatterns = [
    path("", views.inicio, name="inicio"),
    path("elaboracao/", views.elaboracao, name="elaboracao"),
    path("elaboracao.csv", views.elaboracao_csv, name="elaboracao_csv"),
]
