
import time
import csv
import board
from pathlib import Path
from adafruit_lsm6ds.lsm6ds3trc import LSM6DS3TRC

sensor = LSM6DS3TRC(board.I2C(), address=0x6A)

FILE = Path("gesture_data.csv")
DURATION = 2.0
INTERVAL = 0.02  # Target approximately 50 samples/sec

gestures = {
    "1": "lumos",
    "2": "nox",
    "3": "alohomora",
    "4": "idle"
}

write_header = not FILE.exists() or FILE.stat().st_size == 0

with open(FILE, "a", newline="") as f:
    writer = csv.writer(f)

    if write_header:
        writer.writerow([
            "label", "trial", "time_s",
            "ax", "ay", "az",
            "gx", "gy", "gz"
        ])

    while True:
        print("\n=== SPELLCASTER RECORDER ===")
        for key, name in gestures.items():
            print(f"{key}. {name}")
        print("q. Quit")

        choice = input("Choose gesture: ").strip().lower()

        if choice == "q":
            break

        if choice not in gestures:
            print("Invalid choice.")
            continue

        label = gestures[choice]
        trial = time.time_ns()

        print(f"\nGet ready for: {label}")
        time.sleep(1)
        print("RECORDING! Perform your gesture NOW.")

        start = time.monotonic()
        count = 0

        while time.monotonic() - start < DURATION:
            t = time.monotonic() - start

            ax, ay, az = sensor.acceleration
            gx, gy, gz = sensor.gyro

            writer.writerow([
                label, trial, round(t, 4),
                ax, ay, az,
                gx, gy, gz
            ])

            count += 1
            time.sleep(INTERVAL)

        f.flush()

        print(f"Saved {count} samples for {label}.")

print("\nRecording complete!")
print(f"Data saved to {FILE}")
