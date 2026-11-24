
import time
import board
from adafruit_lsm6ds.lsm6ds3trc import LSM6DS3TRC

# Initialize I2C
i2c = board.I2C()

# Connect to your LSM6DS3TR-C at address 0x6A
sensor = LSM6DS3TRC(i2c, address=0x6A)

print("Spellcaster: LSM6DS3TR-C detected!")
print("Move or rotate your wand.")
print("Press Ctrl+C to stop.\n")

while True:
    ax, ay, az = sensor.acceleration
    gx, gy, gz = sensor.gyro

    print(
        f"Accel (m/s²): "
        f"X={ax:7.2f}, Y={ay:7.2f}, Z={az:7.2f}"
    )

    print(
        f"Gyro (rad/s): "
        f"X={gx:7.2f}, Y={gy:7.2f}, Z={gz:7.2f}"
    )

    print("-" * 45)
    time.sleep(0.2)
