from django.db import migrations


def align_annual_price(apps, schema_editor):
    Price = apps.get_model("billing", "Price")
    yearly = (
        Price.objects.filter(name="Gnome", interval="year")
        .order_by("id")
        .first()
    )
    if yearly and yearly.amount_dollars == 50:
        yearly.amount_dollars = 48
        yearly.save(update_fields=["amount_dollars"])


class Migration(migrations.Migration):

    dependencies = [
        ("billing", "0004_stripeevent"),
    ]

    operations = [
        migrations.RunPython(align_annual_price, migrations.RunPython.noop),
    ]
