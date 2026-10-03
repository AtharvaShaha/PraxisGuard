from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core_db", "0008_proposedaction")]

    operations = [
        migrations.AddField(
            model_name="maintenanceticket",
            name="reassessment_before_pof",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="maintenanceticket",
            name="reassessment_after_pof",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="maintenanceticket",
            name="reassessment_possible",
            field=models.BooleanField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="maintenanceticket",
            name="reassessment_note",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddConstraint(
            model_name="maintenanceticket",
            constraint=models.UniqueConstraint(
                condition=models.Q(status__in=["OPEN", "IN_PROGRESS"]),
                fields=("machine_id",),
                name="one_open_ticket_per_machine",
            ),
        ),
    ]
