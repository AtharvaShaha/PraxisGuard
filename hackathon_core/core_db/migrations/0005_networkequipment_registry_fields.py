from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core_db", "0004_alter_agentlog_options_alter_agentlog_agent_name_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="networkequipment",
            name="category",
            field=models.CharField(
                blank=True,
                choices=[
                    ("ventilator", "Ventilator"),
                    ("imaging", "Imaging"),
                    ("infusion_pump", "Infusion pump"),
                    ("patient_monitor", "Patient monitor"),
                    ("other", "Other"),
                ],
                default="",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="networkequipment",
            name="ward_id",
            field=models.CharField(blank=True, default="", max_length=50),
        ),
        migrations.AddField(
            model_name="networkequipment",
            name="is_active",
            field=models.BooleanField(db_index=True, default=True),
        ),
        migrations.AddField(
            model_name="networkequipment",
            name="registered_source",
            field=models.CharField(
                choices=[("seed", "Seed"), ("backfill", "Backfill"), ("manual", "Manual")],
                default="manual",
                max_length=10,
            ),
        ),
        migrations.AddIndex(
            model_name="networkequipment",
            index=models.Index(fields=["node", "machine_type"], name="core_db_net_node_id_97b397_idx"),
        ),
        migrations.AddIndex(
            model_name="networkequipment",
            index=models.Index(fields=["machine_type", "status"], name="core_db_net_machine_5a1ba4_idx"),
        ),
        migrations.AddIndex(
            model_name="networkequipment",
            index=models.Index(fields=["is_active"], name="core_db_net_is_acti_b55c9d_idx"),
        ),
    ]
