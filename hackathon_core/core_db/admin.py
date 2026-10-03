from django.contrib import admin
from .models import (
    AgentLog,
    SensorReading,
    HospitalNetworkNode,
    NetworkEquipment,
    SparePartInventory,
    PartOrder,
    TechnicianSchedule,
    MaintenanceTicket,
)


@admin.register(AgentLog)
class AgentLogAdmin(admin.ModelAdmin):
    list_display = ('timestamp', 'machine_id', 'status', 'risk_score', 'agent_name')
    list_filter = ('status', 'agent_name')
    ordering = ('-timestamp',)


@admin.register(SensorReading)
class SensorReadingAdmin(admin.ModelAdmin):
    list_display = (
        'timestamp',
        'machine_id',
        'vibration_mm_s',
        'temperature_c',
        'pressure_kpa',
        'error_code',
    )
    list_filter = ('machine_id', 'machine_model', 'ward_id')
    date_hierarchy = 'timestamp'
    ordering = ('-timestamp',)


@admin.register(HospitalNetworkNode)
class HospitalNetworkNodeAdmin(admin.ModelAdmin):
    list_display = ('hospital_id', 'name', 'city', 'api_status', 'is_home', 'is_affiliated')
    list_filter = ('api_status', 'is_home', 'is_affiliated')


@admin.register(NetworkEquipment)
class NetworkEquipmentAdmin(admin.ModelAdmin):
    list_display = ('machine_id', 'machine_type', 'category', 'ward_id', 'node', 'status', 'is_active', 'is_certified')
    list_filter = ('status', 'machine_type', 'category', 'is_active', 'is_certified', 'registered_source')


@admin.register(SparePartInventory)
class SparePartInventoryAdmin(admin.ModelAdmin):
    list_display = (
        'part_sku',
        'part_name',
        'machine_model',
        'quantity_on_hand',
        'reorder_threshold',
        'unit_cost',
    )
    list_filter = ('machine_model',)


@admin.register(PartOrder)
class PartOrderAdmin(admin.ModelAdmin):
    list_display = (
        'order_id',
        'part_sku',
        'supplier_id',
        'machine_id',
        'quantity',
        'status',
        'eta',
        'created_at',
    )
    list_filter = ('status',)
    ordering = ('-created_at',)


@admin.register(TechnicianSchedule)
class TechnicianScheduleAdmin(admin.ModelAdmin):
    list_display = (
        'technician_id',
        'technician_name',
        'slot_start',
        'slot_end',
        'is_booked',
        'urgency',
    )
    list_filter = ('is_booked', 'urgency')
    ordering = ('slot_start',)


@admin.register(MaintenanceTicket)
class MaintenanceTicketAdmin(admin.ModelAdmin):
    list_display = (
        'ticket_id',
        'machine_id',
        'severity',
        'pof',
        'status',
        'ward_id',
        'bed_id',
        'created_at',
    )
    list_filter = ('severity', 'status', 'ward_id')
    ordering = ('-created_at',)