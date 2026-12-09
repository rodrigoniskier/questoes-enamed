from django.db import migrations

from qualidade.criterios import CRITERIOS


def semear(apps, schema_editor):
    Criterio = apps.get_model("qualidade", "CriterioChecklist")
    for numero, aplicacao, texto in CRITERIOS:
        Criterio.objects.get_or_create(numero=numero, defaults={"aplicacao": aplicacao, "texto": texto})


class Migration(migrations.Migration):
    dependencies = [("qualidade", "0004_checklist_naped")]
    operations = [migrations.RunPython(semear, migrations.RunPython.noop)]
