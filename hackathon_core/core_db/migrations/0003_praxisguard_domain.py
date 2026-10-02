from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [("core_db", "0002_sensorreading")]

    operations = [
        migrations.AddField(
            model_name="agentlog",
            name="agent_name",
            field=models.CharField(default="SYSTEM", max_length=20),
        ),
        migrations.AddField(
            model_name="agentlog",
            name="action_type",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="agentlog",
            name="details",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddField(
            model_name="sensorreading",
            name="machine_model",
            field=models.CharField(blank=True, default="", max_length=100),
        ),
        migrations.AddField(
            model_name="sensorreading",
            name="ward_id",
            field=models.CharField(blank=True, default="", max_length=50),
        ),
        migrations.AddField(
            model_name="sensorreading",
            name="vibration_mm_s",
            field=models.FloatField(default=0.0),
        ),
        migrations.AddField(
            model_name="sensorreading",
            name="temperature_c",
            field=models.FloatField(default=0.0),
        ),
        migrations.AddField(
            model_name="sensorreading",
            name="pressure_kpa",
            field=models.FloatField(default=0.0),
        ),
        migrations.AddField(
            model_name="sensorreading",
            name="error_code",
            field=models.CharField(blank=True, default="", max_length=32),
        ),
        migrations.AlterField(
            model_name="sensorreading",
            name="timestamp",
            field=models.DateTimeField(db_index=True, default=django.utils.timezone.now),
        ),
        migrations.RemoveField(model_name="sensorreading", name="vibration"),
        migrations.RemoveField(model_name="sensorreading", name="temperature"),
        migrations.CreateModel(
            name="HospitalNetworkNode",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("hospital_id", models.CharField(max_length=50, unique=True)),
                ("name", models.CharField(max_length=200)),
                ("city", models.CharField(blank=True, default="", max_length=100)),
                ("latitude", models.FloatField()),
                ("longitude", models.FloatField()),
                ("is_home", models.BooleanField(default=False)),
                ("is_affiliated", models.BooleanField(default=True)),
                ("api_status", models.CharField(default="ONLINE", max_length=10)),
                ("contact_phone", models.CharField(blank=True, default="", max_length=30)),
            ],
        ),
        migrations.CreateModel(
            name="PartOrder",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("order_id", models.CharField(max_length=40, unique=True)),
                ("part_sku", models.CharField(max_length=64)),
                ("supplier_id", models.CharField(max_length=50)),
                ("machine_id", models.CharField(blank=True, db_index=True, default="", max_length=100)),
                ("quantity", models.PositiveIntegerField(default=1)),
                ("unit_cost", models.DecimalField(decimal_places=2, default=0, max_digits=10)),
                ("status", models.CharField(default="ORDERED", max_length=12)),
                ("eta", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={"ordering": ["-created_at"]},
        ),
        migrations.CreateModel(
            name="SparePartInventory",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("part_sku", models.CharField(max_length=64)),
                ("part_name", models.CharField(max_length=200)),
                ("machine_model", models.CharField(max_length=100)),
                ("quantity_on_hand", models.PositiveIntegerField(default=0)),
                ("reorder_threshold", models.PositiveIntegerField(default=1)),
                ("unit_cost", models.DecimalField(decimal_places=2, default=0, max_digits=10)),
                ("preferred_supplier_id", models.CharField(blank=True, default="", max_length=50)),
                ("warehouse_location", models.CharField(blank=True, default="", max_length=100)),
            ],
            options={"unique_together": {("machine_model", "part_sku")}},
        ),
        migrations.CreateModel(
            name="TechnicianSchedule",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("technician_id", models.CharField(db_index=True, max_length=50)),
                ("technician_name", models.CharField(max_length=100)),
                ("certifications", models.JSONField(blank=True, default=list)),
                ("slot_start", models.DateTimeField(db_index=True)),
                ("slot_end", models.DateTimeField()),
                ("is_booked", models.BooleanField(default=False)),
                ("booked_for_machine", models.CharField(blank=True, default="", max_length=100)),
                ("urgency", models.CharField(blank=True, default="", max_length=10)),
                ("booked_at", models.DateTimeField(blank=True, null=True)),
            ],
            options={"ordering": ["slot_start"], "unique_together": {("technician_id", "slot_start")}},
        ),
        migrations.CreateModel(
            name="NetworkEquipment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("machine_id", models.CharField(max_length=100, unique=True)),
                ("machine_type", models.CharField(db_index=True, max_length=50)),
                ("model_name", models.CharField(blank=True, default="", max_length=100)),
                ("status", models.CharField(default="AVAILABLE", max_length=12)),
                ("is_certified", models.BooleanField(default=True)),
                ("last_sterilized_at", models.DateTimeField(blank=True, null=True)),
                ("reserved_for", models.CharField(blank=True, default="", max_length=100)),
                ("reserved_at", models.DateTimeField(blank=True, null=True)),
                ("node", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="equipment", to="core_db.hospitalnetworknode")),
            ],
        ),
        migrations.CreateModel(
            name="MaintenanceTicket",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("ticket_id", models.CharField(max_length=40, unique=True)),
                ("machine_id", models.CharField(db_index=True, max_length=100)),
                ("severity", models.CharField(default="WARNING", max_length=10)),
                ("pof", models.FloatField(default=0.0)),
                ("status", models.CharField(default="OPEN", max_length=12)),
                ("ward_id", models.CharField(blank=True, default="", max_length=50)),
                ("bed_id", models.CharField(blank=True, default="", max_length=50)),
                ("patient_window_start", models.DateTimeField(blank=True, null=True)),
                ("patient_window_end", models.DateTimeField(blank=True, null=True)),
                ("notes", models.TextField(blank=True, default="")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("part_order", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="tickets", to="core_db.partorder")),
                ("technician_slot", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="tickets", to="core_db.technicianschedule")),
            ],
            options={"ordering": ["-created_at"]},
        ),
    ]