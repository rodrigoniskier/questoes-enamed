from datetime import date

from django.db import migrations

PRAZOS = (("INTEGRADA", date(2026, 10, 19)), ("REENVIO", date(2026, 11, 6)), ("REPOSICAO", date(2026, 11, 9)))


def semear(apps, schema_editor):
    Semestre = apps.get_model("questoes", "Semestre")
    PrazoEnvio = apps.get_model("qualidade", "PrazoEnvio")
    semestre = Semestre.objects.filter(nome="2026.2").first()
    if semestre is None:
        return
    for tipo, data in PRAZOS:
        PrazoEnvio.objects.get_or_create(semestre=semestre, tipo=tipo, defaults={"data_limite": data})


class Migration(migrations.Migration):
    dependencies = [("qualidade", "0002_prazo_envio")]
    operations = [migrations.RunPython(semear, migrations.RunPython.noop)]
