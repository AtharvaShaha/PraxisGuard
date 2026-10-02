import os
import sys
import django
import random
import time

# Setup Django settings - add hackathon_core to path
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'hackathon_core'))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'hackathon_core.settings')
django.setup()

from core_db.models import SensorReading

def simulate():
    print("LIVE DATA STREAMING... (Ctrl+C to stop)")
    print("Generating HIGH vibration/temperature values to trigger alerts!")
    count = 0
    random.seed(42)
    while True:
        vib = random.uniform(6.0, 8.5)
        temp = random.uniform(68.0, 82.0)
        pressure = random.uniform(4.0, 5.8)
        
        # Save to database
        SensorReading.objects.create(
            machine_id='VENT-ICU-01',
            machine_model='VentPro-V500',
            ward_id='ICU-A',
            vibration_mm_s=vib,
            temperature_c=temp,
            pressure_kpa=pressure,
            error_code='E-BLOWER-STALL' if count % 5 == 4 else '',
        )
        print(f"Reading: Vib={vib:.1f}, Temp={temp:.1f}, Pressure={pressure:.1f} - Saved to DB")
        count += 1
        time.sleep(5)

if __name__ == "__main__":
    simulate()