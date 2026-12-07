#!/usr/bin/env python3
"""Spellcaster wand: original UDP sender, now supporting ML audio gestures.

Modes:
  ml (default): original Enter-to-cast ML mode
  auto: hands-free ML (motion starts a two-second recording)
  flick: original rule-based vertical motion detector (no ML)
Commands: Lumos/Nox = LED on/off; Alohomora = servo activation; RIGHT/LEFT = audio play/stop.
"""
import argparse
import math
import os
import socket
import sys
import threading
import time
import uuid
from collections import deque
from pathlib import Path

PAIR = os.environ.get('SPELLCASTER_PAIR', 'e441c96926024a43')
PORT = 47635
LED_STATES = {'UP': 'ON', 'DOWN': 'OFF', 'SERVO': 'ACTIVATE', 'RIGHT': 'PLAY', 'LEFT': 'STOP'}
SPELL_ACTIONS = {'lumos': 'UP', 'nox': 'DOWN', 'alohomora': 'SERVO', 'right': 'RIGHT', 'left': 'LEFT'}


def send_state(sock, session, seq, direction, attempts=3):
    if direction not in LED_STATES:
        raise ValueError('Direction must be UP/DOWN/SERVO/RIGHT/LEFT')
    prefix = f'{PAIR} {session} {seq}'
    packet = f'WAND2 {prefix} {direction}'.encode('ascii')
    expected = f'ACK2 {prefix} {LED_STATES[direction]}'.encode('ascii')
    for _ in range(attempts):
        deadline = time.monotonic() + 0.3
        try:
            sock.send(packet)
            while time.monotonic() < deadline:
                sock.settimeout(max(0.001, deadline - time.monotonic()))
                if sock.recv(256) == expected:
                    return True
        except socket.timeout:
            continue
        except OSError as exc:
            print(f'Network issue: {exc}', file=sys.stderr)
            return False
    return False


class StatePublisher:
    """Network retries in a worker so the 50-Hz IMU loop is never blocked."""
    def __init__(self, sock):
        self.sock = sock
        self.session = uuid.uuid4().hex
        self.condition = threading.Condition()
        self.direction = None
        self.seq = 0
        self.running = True
        self.worker = threading.Thread(target=self.run, daemon=True)

    def start(self):
        self.worker.start()

    def publish(self, direction, force=False):
        with self.condition:
            if self.direction != direction or direction == 'SERVO' or force:
                self.direction = direction
                self.seq += 1
                self.condition.notify()

    def close(self):
        with self.condition:
            self.running = False
            self.condition.notify()
        self.worker.join(timeout=2)

    def run(self):
        last_seq = -1
        next_heartbeat = 0
        last_report = None
        while True:
            with self.condition:
                while self.running:
                    if self.direction is not None and (self.seq != last_seq or time.monotonic() >= next_heartbeat):
                        break
                    timeout = max(0, next_heartbeat - time.monotonic()) if self.direction else None
                    self.condition.wait(timeout)
                if not self.running:
                    return
                seq, direction = self.seq, self.direction
            ok = send_state(self.sock, self.session, seq, direction)
            next_heartbeat = time.monotonic() + 1.0
            if (seq, ok) != last_report:
                if ok:
                    print(f'Receiver confirmed: {direction} -> {LED_STATES[direction]}', flush=True)
                else:
                    print('No receiver ACK. Check IP, receiver process and network.', file=sys.stderr, flush=True)
                last_report = (seq, ok)
            last_seq = seq


def magnitude(v):
    return math.sqrt(sum(x*x for x in v))


class FlickDetector:
    """Recognize brisk vertical movement via its *initial* acceleration pulse.

    Does not infer absolute hand height; the receiver retains the last commanded state.
    Keep wand orientation steady. Gravity is calibrated during one second of rest.
    """
    def __init__(self, min_accel=1.25, min_impulse=0.09, cooldown=0.25, settle=0.12):
        self.min_accel = min_accel
        self.min_impulse = min_impulse
        self.cooldown = cooldown
        self.settle = settle
        self.calibration = deque()
        self.up = None
        self.gravity = 9.81
        self.state = 'calibration'
        self.quiet_since = None
        self.start = None
        self.settling_since = None
        self.ready = False
        self.last_time = None
        self.last_event = 0.0
        self.direction = None
        self.impulse = 0.0
        self.last_metrics = (0.0, 0.0, 0.0)

    def step(self, now, accel, gyro):
        dt = 0.02 if self.last_time is None else max(0.0, min(0.05, now - self.last_time))
        self.last_time = now
        spin = magnitude(gyro)
        if self.state == 'calibration':
            if (spin > 0.25 or not 9.0 < magnitude(accel) < 10.7 or
                    (self.calibration and math.dist(accel, self.calibration[-1][1]) > 0.40)):
                self.calibration.clear()
                return None
            self.calibration.append((now, accel))
            if now - self.calibration[0][0] < 1.0:
                return None
            mean = tuple(sum(a[k] for _, a in self.calibration) / len(self.calibration)
                         for k in range(3))
            self.gravity = magnitude(mean)
            self.up = tuple(x / self.gravity for x in mean)
            self.state = 'idle'
            self.calibration.clear()
            self.quiet_since = now
            self.ready = False
            return 'READY'

        projected = sum(a*u for a, u in zip(accel, self.up))
        vertical = projected - self.gravity
        lateral = magnitude(tuple(a - projected*u for a, u in zip(accel, self.up)))
        self.last_metrics = (vertical, lateral, spin)
        quiet = abs(vertical) < 0.4 and lateral < 0.9 and spin < 0.25
        if quiet:
            if self.quiet_since is None:
                self.quiet_since = now
        else:
            self.quiet_since = None
        settled = self.quiet_since is not None and now - self.quiet_since >= self.settle

        if self.state == 'cooldown':
            if now - self.last_event >= self.cooldown and settled:
                self.state = 'idle'
                self.ready = True
            return None

        if self.state == 'idle':
            if settled:
                self.ready = True
            if (not self.ready or abs(vertical) < self.min_accel or
                    lateral > 2.5 or spin > 1.0):
                return None
            self.state = 'motion'
            self.start = now
            self.direction = 'UP' if vertical > 0 else 'DOWN'
            self.impulse = abs(vertical) * dt
            self.ready = False
            return None

        # The initial impulse tells us direction. Braking is expected afterwards.
        if self.state == 'motion':
            elapsed = now - self.start
            if (spin > 1.3 or lateral > 4.0 or elapsed > 1.8):
                self.state = 'cooldown'
                self.last_event = now
                return None
            aligned = vertical if self.direction == 'UP' else -vertical
            if elapsed < 0.30 and aligned > 0:
                self.impulse += aligned * dt
            if settled and elapsed > 0.2:
                detected = self.direction if self.impulse >= self.min_impulse else None
                self.state = 'cooldown'
                self.last_event = now
                return detected
        return None


def find_sensor():
    try:
        import board
        from adafruit_lsm6ds.lsm6ds3trc import LSM6DS3TRC
    except ImportError as exc:
        raise RuntimeError('Activate .venv and install adafruit-circuitpython-lsm6ds') from exc
    bus = board.I2C()
    try:
        for address in (0x6A, 0x6B):
            try:
                sensor = LSM6DS3TRC(bus, address=address)
                print(f'LSM6DS3TR-C ready at 0x{address:02X}', flush=True)
                return bus, sensor
            except (OSError, RuntimeError, ValueError):
                pass
    except Exception:
        bus.deinit()
        raise
    bus.deinit()
    raise RuntimeError('Cannot find LSM6DS3TR-C at 0x6A/0x6B. Check I2C cabling.')


def run_flick(sock, args):
    bus, sensor = find_sensor()
    detector = FlickDetector(args.min_accel, cooldown=args.cooldown, settle=args.settle)
    publisher = StatePublisher(sock)
    publisher.start()
    print('Hold the wand STILL for 1 second to calibrate. Do not twist it during gestures.')
    print('Then move whole wand briskly UP, pause, DOWN, pause. Ctrl+C to stop.', flush=True)
    last_debug = 0
    try:
        while True:
            start = time.monotonic()
            event = detector.step(start, sensor.acceleration, sensor.gyro)
            if event == 'READY':
                print('Calibrated! Try a brisk upward movement.', flush=True)
            elif event in LED_STATES:
                print(f'Detected {event}: request LED {LED_STATES[event]}', flush=True)
                publisher.publish(event)
            if args.debug and start - last_debug > 0.3:
                a, side, gyro = detector.last_metrics
                print(f'{detector.state:12} vertical={a:+5.2f} lateral={side:4.1f} gyro={gyro:4.2f}', flush=True)
                last_debug = start
            time.sleep(max(0, .02 - (time.monotonic()-start)))
    finally:
        publisher.close()
        bus.deinit()


def run_ml(sock, args):
    """Optional existing Random Forest (manual casting to prevent accidental LED triggers)."""
    try:
        import joblib
        import pandas as pd
        from train_gestures import extract_features
    except ImportError as exc:
        raise RuntimeError('ML mode needs joblib, pandas, scikit-learn and train_gestures.py') from exc
    path = Path(__file__).with_name('spellcaster_model.joblib')
    if not path.exists():
        raise RuntimeError(f'Missing model: {path}')
    bundle = joblib.load(path)  # Only load a trusted model you trained yourself.
    model = bundle['model']
    columns = bundle['columns']
    seconds = float(bundle['window_seconds'])
    bus, sensor = find_sensor()
    publisher = StatePublisher(sock)
    publisher.start()
    print(f'ML mode: {seconds:g}s recording, {args.ready_delay:g}s preparation, {args.min_confidence:.0%} cutoff, {args.min_margin:.0%} minimum margin.')
    print('Press Enter to record; perform your spell as soon as RECORDING appears.')
    print('Lumos/Nox -> LED ON/OFF; Alohomora -> SERVO; RIGHT/LEFT -> AUDIO PLAY/STOP; Idle -> no action.')
    try:
        while True:
            if input('Enter to cast (q to quit): ').strip().lower() == 'q':
                break
            if args.ready_delay:
                time.sleep(args.ready_delay)
            print('RECORDING!', flush=True)
            rows = []
            start = time.monotonic()
            while time.monotonic()-start < seconds:
                t = time.monotonic()-start
                ax, ay, az = sensor.acceleration
                gx, gy, gz = sensor.gyro
                rows.append(dict(time_s=t, ax=ax, ay=ay, az=az, gx=gx, gy=gy, gz=gz))
                time.sleep(.02)
            if len(rows) < 30:
                print('Too few samples; retry.')
                continue
            features = pd.DataFrame([extract_features(pd.DataFrame(rows))], columns=columns)
            probs = model.predict_proba(features)[0]
            ranked = sorted(zip(model.classes_, probs), key=lambda v: -v[1])
            label, confidence = ranked[0]
            runner_up = ranked[1][1]
            print(f'Predicted {label.upper()} | score={confidence:.1%} | margin={confidence-runner_up:.1%}')
            if confidence < args.min_confidence or confidence-runner_up < args.min_margin:
                print('REJECTED - score below cutoff or margin too small.')
                continue
            print('ACCEPTED - prediction passed thresholds.')
            action = SPELL_ACTIONS.get(label)
            if action:
                publisher.publish(action)
            else:
                print('No device action for', label)
    finally:
        publisher.close()
        bus.deinit()


def run_auto(sock, args):
    """Use motion only to start a recording; original Random Forest chooses the spell.

    Does not use the separate, rule-based FlickDetector for classification.
    """
    try:
        import joblib
        import pandas as pd
        from train_gestures import extract_features
    except ImportError as exc:
        raise RuntimeError('Auto ML mode needs joblib, pandas and train_gestures.py') from exc
    path = Path(__file__).with_name('spellcaster_model.joblib')
    if not path.exists():
        raise RuntimeError(f'Missing model: {path}')
    bundle = joblib.load(path)  # Use only a model trained by you.
    model, columns = bundle['model'], bundle['columns']
    seconds = float(bundle['window_seconds'])
    if not {'right', 'left'}.issubset(set(model.classes_)):
        raise RuntimeError('Model lacks RIGHT/LEFT. Record both and rerun train_gestures.py first.')
    bus, sensor = find_sensor()
    publisher = StatePublisher(sock)
    publisher.start()
    state = 'arming'
    quiet_since = None
    rows = []
    started_at = None
    last_debug = 0.0
    print(f'Hands-free ML: {seconds:g}s windows; cutoff {args.min_confidence:.0%}.')
    print('Swing RIGHT to play audio, LEFT to stop; Lumos/Nox control LED; Alohomora activates servo.')
    print('Move once, return to rest, and then cast again. Ctrl+C stops.')
    try:
        while True:
            now = time.monotonic()
            accel, gyro = sensor.acceleration, sensor.gyro
            moving = abs(magnitude(accel) - 9.81) > args.motion_accel or magnitude(gyro) > args.motion_gyro
            if not moving:
                if quiet_since is None:
                    quiet_since = now
            else:
                quiet_since = None
            settled = quiet_since is not None and now - quiet_since >= args.rearm
            if state == 'arming':
                if settled:
                    state = 'ready'
                    if args.debug:
                        print('READY: move wand to cast', flush=True)
            elif state == 'ready':
                if moving:
                    state = 'recording'
                    started_at = now
                    rows = []
                    print('RECORDING!', flush=True)
            if state == 'recording':
                ax, ay, az = accel
                gx, gy, gz = gyro
                rows.append(dict(time_s=now-started_at, ax=ax, ay=ay, az=az, gx=gx, gy=gy, gz=gz))
                if now-started_at >= seconds:
                    if len(rows) >= 30:
                        X = pd.DataFrame([extract_features(pd.DataFrame(rows))], columns=columns)
                        ranked = sorted(zip(model.classes_, model.predict_proba(X)[0]), key=lambda x: -x[1])
                        label, confidence = ranked[0]
                        margin = confidence-ranked[1][1]
                        print(f'Predicted {label.upper()} ({confidence:.1%}), margin {margin:.1%}', flush=True)
                        if confidence >= args.min_confidence and margin >= args.min_margin:
                            action = SPELL_ACTIONS.get(label)
                            if action:
                                print(f'Sending {action} -> {LED_STATES[action]}', flush=True)
                                publisher.publish(action)
                            else:
                                print('No device action for', label, flush=True)
                        else:
                            print('REJECTED: low confidence / margin', flush=True)
                    else:
                        print('Too few samples; gesture ignored')
                    rows = []
                    state = 'arming'
                    # Settling may already have begun toward the end of the window.
                    if settled:
                        state = 'ready'
            if args.debug and now-last_debug >= 0.8:
                print(f'{state}: |a|-g={magnitude(accel)-9.81:+.2f}, |gyro|={magnitude(gyro):.2f}', flush=True)
                last_debug = now
            time.sleep(max(0, 0.02-(time.monotonic()-now)))
    finally:
        publisher.close()
        bus.deinit()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--receiver', required=False, help='IP of receiving Raspberry Pi')
    parser.add_argument('--port', type=int, default=PORT)
    parser.add_argument('--test', choices=('up','down','right','left','servo','alohomora'), help='Test device commands without reading IMU')
    parser.add_argument('--mode', choices=('flick','ml','auto','game'), default='ml', help='ml: original Enter-to-cast; auto: hands-free ML; flick: original simple motion rules')
    parser.add_argument('--min-accel', type=float, default=1.25, help='Flick threshold in m/s^2')
    parser.add_argument('--min-confidence', type=float, default=0.40, help='Minimum ML class score, default 0.40')
    parser.add_argument('--min-margin', type=float, default=0.0, help='ML winner-to-runner-up gap, default 0')
    parser.add_argument('--ready-delay', type=float, default=0.1, help='Delay after Enter before ML recording (seconds; default 0.1)')
    parser.add_argument('--cooldown', type=float, default=0.25, help='Flick-only minimum cooldown (default 0.25 sec)')
    parser.add_argument('--settle', type=float, default=0.12, help='Flick-only rest detection time (default 0.12 sec)')
    parser.add_argument('--combo-chance', type=float, default=0.24,
                        help='Combo chance after eligible normal rounds (0 disables)')
    parser.add_argument('--curse-chance', type=float, default=0.14, help='Chance for a curse event in each eligible round')
    parser.add_argument('--curse-kind', choices=('random','mirror','obliviate','stasis','forbidden','siren'), default='random')
    parser.add_argument('--combo-after', type=int, default=3,
                        help='Regular rounds before combo eligibility')
    parser.add_argument('--debug', action='store_true')
    parser.add_argument('--no-receiver', action='store_true',
                        help='Game: real IMU and TFT, local output only (no UDP)')
    parser.add_argument('--combo-gap', type=float, default=0.0,
                        help='Game: delay between combo links (default 0=continuous)')
    parser.add_argument('--no-display', action='store_true', help='Game: terminal only')
    parser.add_argument('--tft-size', choices=('240x135','240x240'), default='240x135', help='Game: Mini PiTFT size')
    parser.add_argument('--motion-accel', type=float, default=1.3, help='Auto mode gesture-start trigger: acceleration magnitude deviation, m/s^2')
    parser.add_argument('--motion-gyro', type=float, default=0.65, help='Auto mode gesture-start trigger: gyro magnitude, rad/s')
    parser.add_argument('--rearm', type=float, default=0.2, help='Auto mode stationary time to rearm, seconds')
    args = parser.parse_args()
    if not 0 <= args.curse_chance <= 1 or not 0 <= args.combo_chance <= 1:
        parser.error('combo-chance and curse-chance must be between 0 and 1')
    if not 1 <= args.port <= 65535 or args.min_accel <= 0:
        parser.error('Invalid port or min-accel')
    if not 0 <= args.min_confidence <= 1 or not 0 <= args.min_margin <= 1:
        parser.error('ML score thresholds must be from 0 to 1')
    if args.motion_accel <= 0 or args.motion_gyro <= 0 or not 0 <= args.rearm <= 5:
        parser.error('Invalid auto motion/rearm parameters')
    if not 0 <= args.ready_delay <= 5 or not 0 <= args.cooldown <= 5 or not 0 <= args.settle <= 5:
        parser.error('Timing parameters must be between 0 and 5 seconds')
    if not 0 <= args.combo_gap <= 3:
        parser.error('--combo-gap must be between 0 and 3 seconds')
    if args.no_receiver and (args.mode != 'game' or args.test):
        parser.error('--no-receiver can only be used with --mode game')
    if not args.no_receiver and not args.receiver:
        parser.error('--receiver is required unless --mode game --no-receiver')
    try:
        if args.no_receiver:
            from spellcaster_game import run_game
            run_game(None, args)
            return 0
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect((args.receiver, args.port))
            print(f'Connecting to receiver {args.receiver}:{args.port}', flush=True)
            if args.test:
                direction = 'SERVO' if args.test in ('alohomora', 'servo') else args.test.upper()
                ok = send_state(sock, uuid.uuid4().hex, 1, direction)
                print(f'Test {direction}: {"ACKNOWLEDGED" if ok else "NO ACK"}', flush=True)
                return 0 if ok else 1
            if args.mode == 'ml':
                run_ml(sock, args)
            elif args.mode == 'auto':
                run_auto(sock, args)
            elif args.mode == 'game':
                from spellcaster_game import run_game
                run_game(sock, args)
            else:
                run_flick(sock, args)
    except KeyboardInterrupt:
        print('\nStopped.')
    except (OSError, RuntimeError, ValueError) as exc:
        print(f'Sender error: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
