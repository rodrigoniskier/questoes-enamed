from django.apps import AppConfig


class ResultadosConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "qualidade.resultados"
    label = "resultados"
    verbose_name = "Resultados dos estudantes (banco privado)"
