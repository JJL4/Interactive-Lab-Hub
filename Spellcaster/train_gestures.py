"""Train Spellcaster's first IMU gesture classifier.

Run from the directory containing gesture_data.csv:
    python train_gestures.py

Outputs spellcaster_model.joblib. Each complete 2-second trial, not each
individual sensor reading, is one classification example.
"""
from pathlib import Path
import shutil
import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix
from sklearn.model_selection import StratifiedKFold, cross_val_predict

CSV_FILE = Path('gesture_data.csv')
MODEL_FILE = Path('spellcaster_model.joblib')
SENSOR_COLUMNS = ['ax', 'ay', 'az', 'gx', 'gy', 'gz']
# Same CSV and 80-feature model; only these labels are new.
EXPECTED_CLASSES = {'lumos', 'nox', 'alohomora', 'idle', 'right', 'left'}


def extract_features(trial: pd.DataFrame) -> dict:
    """Compute one fixed-length feature vector from one complete gesture window."""
    vectors = {name: trial[name].to_numpy(dtype=float) for name in SENSOR_COLUMNS}
    vectors['acc_mag'] = np.sqrt(sum(vectors[k] ** 2 for k in ('ax', 'ay', 'az')))
    vectors['gyro_mag'] = np.sqrt(sum(vectors[k] ** 2 for k in ('gx', 'gy', 'gz')))

    features = {}
    for name, values in vectors.items():
        q = max(1, len(values) // 4)
        features[f'{name}_mean'] = float(values.mean())
        features[f'{name}_std'] = float(values.std())
        features[f'{name}_max'] = float(values.max())
        features[f'{name}_min'] = float(values.min())
        features[f'{name}_p10'] = float(np.quantile(values, 0.1))
        features[f'{name}_p90'] = float(np.quantile(values, 0.9))
        features[f'{name}_rms'] = float(np.sqrt(np.mean(values ** 2)))
        features[f'{name}_delta_mean'] = float(np.abs(np.diff(values)).mean()) if len(values)>1 else 0.0
        features[f'{name}_first_mean'] = float(values[:q].mean())
        features[f'{name}_last_mean'] = float(values[-q:].mean())
    return features


def main():
    if not CSV_FILE.is_file():
        raise SystemExit(f'Missing {CSV_FILE}; put the script beside gesture_data.csv.')
    data = pd.read_csv(CSV_FILE)
    needed = {'label', 'trial', 'time_s', *SENSOR_COLUMNS}
    missing = needed - set(data.columns)
    if missing:
        raise SystemExit(f'Missing columns: {sorted(missing)}')

    examples = []
    labels = []
    for (label, trial_id), trial in data.groupby(['label', 'trial'], sort=False):
        trial = trial.sort_values('time_s')
        if len(trial) < 30:
            print(f'Skipping short recording: {label} / {trial_id}')
            continue
        examples.append(extract_features(trial))
        labels.append(label)

    X = pd.DataFrame(examples)
    y = np.asarray(labels)
    counts = pd.Series(y).value_counts().sort_index()
    print('\nGesture trials per class:')
    print(counts.to_string())
    missing_classes = EXPECTED_CLASSES - set(counts.index)
    if missing_classes:
        raise SystemExit('Record more gestures before training. Missing classes: ' + ', '.join(sorted(missing_classes)))
    if len(counts) < 2 or counts.min() < 5:
        raise SystemExit('Need >=2 classes and >=5 complete trials per class for 5-fold evaluation.')

    model = RandomForestClassifier(n_estimators=350, min_samples_leaf=2,
                                   random_state=42, n_jobs=-1)
    # Split by complete trials (one row per trial), not individual samples.
    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    predictions = cross_val_predict(model, X, y, cv=cv)
    acc = accuracy_score(y, predictions)
    classes = sorted(counts.index)
    print(f'\n5-fold trial-level cross-validated accuracy: {acc:.1%} '
          f'({int((y == predictions).sum())}/{len(y)} trials)')
    print('\nConfusion matrix (rows=actual, columns=predicted):')
    print(pd.DataFrame(confusion_matrix(y, predictions, labels=classes),
                       index=classes, columns=classes).to_string())
    print('\nClassification report:')
    print(classification_report(y, predictions, labels=classes, zero_division=0))

    # Only after validation: fit all recorded trials for the live prototype.
    model.fit(X, y)
    # Keep the original trained model the first time we expand it.
    old_backup = MODEL_FILE.with_name('spellcaster_model_before_right_left.joblib')
    if MODEL_FILE.exists() and not old_backup.exists():
        shutil.copy2(MODEL_FILE, old_backup)
        print(f'Backed up previous model to: {old_backup}')
    joblib.dump({'model': model, 'columns': X.columns.tolist(),
                 'window_seconds': 2.0, 'sample_columns': SENSOR_COLUMNS}, MODEL_FILE)
    print(f'\nSaved trained model to: {MODEL_FILE.resolve()}')
    print('NOTE: This score measures held-out recorded trials, not live/general-user accuracy.')


if __name__ == '__main__':
    main()
