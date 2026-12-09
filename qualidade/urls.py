from django.urls import path

from . import views

app_name = "qualidade"

urlpatterns = [
    path("", views.inicio, name="inicio"),
]
