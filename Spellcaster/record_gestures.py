#!/usr/bin/env python3
"""Record Spellcaster gestures to the EXISTING gesture_data.csv.

All six classes use the original 2-second, six-axis window format.
New choices 5/6 add RIGHT/LEFT; original class choices 1-4 are unchanged.
"""
import csv
import time
from pathlib import Path
import board
from adafruit_lsm6ds.lsm6ds3trc import LSM6DS3TRC

FILE = Path(__file__).with_name('gesture_data.csv')
DURATION = 2.0
INTERVAL = 0.02
HEADER = ['label', 'trial', 'time_s', 'ax', 'ay', 'az', 'gx', 'gy', 'gz']
GESTURES = {
    '1': 'lumos', '2': 'nox', '3': 'alohomora', '4': 'idle',
    '5': 'right', '6': 'left'
}


def main():
    if FILE.exists() and FILE.stat().st_size:
        with FILE.open(newline='') as f:
            previous_header = next(csv.reader(f), None)
        if previous_header != HEADER:
            raise SystemExit('Existing CSV has a different header. No data written.')
    needs_header = not FILE.exists() or FILE.stat().st_size == 0
    bus = board.I2C()
    sensor = LSM6DS3TRC(bus, address=0x6A)
    print('Using original dataset:', FILE)
    print('Right and left mean YOUR right and left with the same wand orientation.')
    try:
        with FILE.open('a', newline='') as f:
            writer = csv.writer(f)
            if needs_header:
                writer.writerow(HEADER)
            while True:
                print('\n1 Lumos | 2 Nox | 3 Alohomora | 4 Idle | 5 Right | 6 Left | q Quit')
                choice = input('Choose gesture: ').strip().lower()
                if choice == 'q':
                    break
                if choice not in GESTURES:
                    print('Unknown choice')
                    continue
                label = GESTURES[choice]
                print(f'Get ready for {label.upper()}...')
                time.sleep(0.4)
                print('RECORDING - move now!', flush=True)
                trial_id = time.time_ns()
                start = time.monotonic()
                rows = []
                while time.monotonic() - start < DURATION:
                    now = time.monotonic() - start
                    ax, ay, az = sensor.acceleration
                    gx, gy, gz = sensor.gyro
                    rows.append([label, trial_id, round(now, 5), ax, ay, az, gx, gy, gz])
                    time.sleep(INTERVAL)
                if len(rows) < 30:
                    print('Too few readings; discarded recording')
                    continue
                writer.writerows(rows)
                f.flush()
                print(f'Saved {label}: {len(rows)} samples')
    except KeyboardInterrupt:
        print('\nStopped after latest complete trial')
    finally:
        bus.deinit()


if __name__ == '__main__':
    main()
