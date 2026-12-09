from django.db import migrations

from qualidade import matriz_portaria478 as m


def semear(apps, schema_editor):
    Item = apps.get_model("qualidade", "ItemMatriz")
    for tipo, itens in (
        ("AREA", m.AREAS),
        ("COMPETENCIA", m.COMPETENCIAS),
        ("CENARIO", m.CENARIOS),
        ("DOMINIO", m.DOMINIOS),
    ):
        for numero, texto in itens:
            Item.objects.get_or_create(tipo=tipo, numero=numero, defaults={"texto": texto})


class Migration(migrations.Migration):
    dependencies = [("qualidade", "0006_classificacao_matriz")]
    operations = [migrations.RunPython(semear, migrations.RunPython.noop)]
