"""Spellcaster: classify live LSM6DS3TR-C wand gestures.

Run from ~/Interactive-Lab-Hub (with the same Python environment used for training):
    python predict_live.py

Prerequisites in this directory:
    spellcaster_model.joblib
    train_gestures.py

Press Enter to record one 2-second gesture; type q to quit.
This tests predictions only: it does NOT activate any physical devices.
"""
import time
from pathlib import Path

import board
import joblib
import pandas as pd
from adafruit_lsm6ds.lsm6ds3trc import LSM6DS3TRC

# Use exactly the same feature calculation as the training program.
from train_gestures import extract_features

MODEL_PATH = Path(__file__).with_name('spellcaster_model.joblib')
INTERVAL_SECONDS = 0.02  # Matches the ~50-Hz target in record_gestures.py.


def collect_window(sensor, seconds):
    print('Recording! Perform the gesture now...')
    rows = []
    start = time.monotonic()
    while time.monotonic() - start < seconds:
        t = time.monotonic() - start
        ax, ay, az = sensor.acceleration
        gx, gy, gz = sensor.gyro
        rows.append({
            'time_s': t,
            'ax': ax, 'ay': ay, 'az': az,
            'gx': gx, 'gy': gy, 'gz': gz,
        })
        time.sleep(INTERVAL_SECONDS)
    return pd.DataFrame(rows)


def main():
    if not MODEL_PATH.exists():
        raise SystemExit(f'Could not find {MODEL_PATH}. Copy the trained model here.')

    # Only open a joblib model that you trained yourself or otherwise trust.
    bundle = joblib.load(MODEL_PATH)
    model = bundle['model']
    columns = bundle['columns']
    seconds = float(bundle['window_seconds'])
    sample_columns = bundle['sample_columns']
    if sample_columns != ['ax', 'ay', 'az', 'gx', 'gy', 'gz']:
        raise SystemExit(f'Unexpected sensor columns: {sample_columns}')
    if len(columns) != getattr(model, 'n_features_in_', len(columns)):
        raise SystemExit('Model feature count does not match saved feature names.')

    sensor = LSM6DS3TRC(board.I2C(), address=0x6A)
    print('Spellcaster IMU connected (LSM6DS3TR-C at 0x6A).')
    print('Model classes:', ', '.join(model.classes_))
    print(f'Each spell records {seconds:g} seconds of motion.')
    print('Press Enter to cast or type q to quit.')

    while True:
        try:
            command = input('\nReady? [Enter=record, q=quit] ').strip().lower()
            if command == 'q':
                break
            if command:
                print('Unknown command. Press Enter or type q.')
                continue
            print('Get ready...')
            time.sleep(0.1)
            window = collect_window(sensor, seconds)
            if len(window) < 30:
                print('Too few samples recorded; retry.')
                continue

            features = extract_features(window.sort_values('time_s'))
            X = pd.DataFrame([features], columns=columns)
            probabilities = model.predict_proba(X)[0]
            ranked = sorted(zip(model.classes_, probabilities), key=lambda p: -p[1])
            top_label, confidence = ranked[0]

            print(f'Captured {len(window)} samples.')
            print(f'Predicted spell: {top_label.upper()} ({confidence:.1%} model score)')
            print('All scores: ' + ', '.join(f'{label}: {score:.1%}' for label, score in ranked))
            if confidence >= 0.40:
                print('ACCEPTED - confidence >= 40%.')
            else:
                print('REJECTED - confidence below 40%.')
        except KeyboardInterrupt:
            print('\nStopped.')
            break


if __name__ == '__main__':
    main()
