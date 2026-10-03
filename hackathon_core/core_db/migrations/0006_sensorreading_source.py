from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core_db", "0005_networkequipment_registry_fields")]

    operations = [
        migrations.AddField(
            model_name="sensorreading",
            name="source",
            field=models.CharField(
                choices=[("simulated", "Simulated"), ("device", "Device")],
                default="device",
                max_length=9,
            ),
        ),
    ]
