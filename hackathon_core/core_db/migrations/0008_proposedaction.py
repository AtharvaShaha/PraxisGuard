from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ("core_db", "0007_agentrun_agentlog_run_agentrunstep_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ProposedAction",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("machine_id", models.CharField(blank=True, db_index=True, default="", max_length=100)),
                ("action_type", models.CharField(choices=[
                    ("ORDER_PART", "Order part"), ("BOOK_TECHNICIAN", "Book technician"),
                    ("NEGOTIATE_PATIENT_SLOT", "Negotiate patient slot"), ("RESERVE_BACKUP", "Reserve backup"),
                    ("DISPATCH_COURIER", "Dispatch courier"), ("SCHEDULE_STERILIZATION", "Schedule sterilization"),
                    ("SEND_ALERT", "Send alert"),
                ], max_length=32)),
                ("params", models.JSONField(default=dict)),
                ("status", models.CharField(choices=[
                    ("PENDING", "Pending"), ("APPROVED", "Approved"), ("REJECTED", "Rejected"),
                    ("EXECUTED", "Executed"), ("FAILED", "Failed"), ("EXPIRED", "Expired"),
                ], default="PENDING", max_length=9)),
                ("idempotency_key", models.CharField(max_length=64, unique=True)),
                ("is_simulated", models.BooleanField(default=True)),
                ("decided_at", models.DateTimeField(blank=True, null=True)),
                ("reject_reason", models.TextField(blank=True, default="")),
                ("result", models.JSONField(blank=True, default=dict)),
                ("error", models.TextField(blank=True, default="")),
                ("expires_at", models.DateTimeField(db_index=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("decided_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                                                  related_name="decided_actions", to=settings.AUTH_USER_MODEL)),
                ("run", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                                          related_name="proposed_actions", to="core_db.agentrun")),
                ("ticket", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                                              related_name="proposed_actions", to="core_db.maintenanceticket")),
            ],
            options={"ordering": ["-created_at"]},
        ),
    ]
