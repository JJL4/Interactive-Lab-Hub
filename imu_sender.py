#!/usr/bin/env python3
"""Send one wand event to a teammate's LED receiver for each distinct swing."""

import argparse
import math
import socket
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor


PAIR = "e441c96926024a43"
PORT = 47635
SAMPLE_INTERVAL = 0.020
GRAVITY = 9.81
ACK_TIMEOUT = 0.20
ATTEMPTS = 3


class SwingDetector:
    def __init__(self, gyro_threshold, accel_threshold):
        self.gyro_threshold = gyro_threshold
        self.accel_threshold = accel_threshold
        self.armed = False
        self.quiet_since = None
        self.last_cast = None

    def update(self, now, gyro_speed, accel_deviation):
        """Return True once when either motion measure crosses its threshold."""
        quiet = (gyro_speed <= 0.30 * self.gyro_threshold
                 and accel_deviation <= 0.30 * self.accel_threshold)
        if quiet:
            if self.quiet_since is None:
                self.quiet_since = now
            dwell = 1.0 if self.last_cast is None else 0.30
            gap_ok = self.last_cast is None or now - self.last_cast >= 0.75
            if gap_ok and now - self.quiet_since >= dwell:
                self.armed = True
        else:
            self.quiet_since = None
            strong = gyro_speed >= self.gyro_threshold or accel_deviation >= self.accel_threshold
            if self.armed and strong:
                self.armed = False
                self.last_cast = now
                return True
        return False


def send_cast(sock):
    """Retry the same event ID so a lost reply need not toggle the LED twice."""
    event = uuid.uuid4().hex
    request = f"WAND1 {PAIR} {event}".encode("ascii")
    replies = {f"ACK1 {PAIR} {event} {state}".encode("ascii"): state for state in ("ON", "OFF")}
    last_error = "timed out waiting for the receiver"
    for _ in range(ATTEMPTS):
        deadline = time.monotonic() + ACK_TIMEOUT
        try:
            sock.settimeout(ACK_TIMEOUT)
            sock.send(request)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                sock.settimeout(remaining)
                state = replies.get(sock.recv(256))
                if state is not None:
                    print(f"Receiver confirmed LED {state}", flush=True)
                    return True
        except socket.timeout:
            pass
        except OSError as exc:
            last_error = str(exc)
            time.sleep(max(0.0, deadline - time.monotonic()))

    print(f"No confirmation ({last_error}). LED state unknown. Check the receiver program, "
          "its IP and port, and that the Wi-Fi allows the two Pis to communicate.",
          file=sys.stderr, flush=True)
    return False


def find_sensor(bus, model):
    failures = []
    for address in (0x6A, 0x6B):
        try:
            sensor = model(bus, address=address)
        except (ValueError, OSError, RuntimeError) as exc:
            failures.append(f"0x{address:02X}: {exc}")
            continue
        print(f"Found LSM6DS3TR-C at 0x{address:02X}.")
        return sensor
    raise RuntimeError("Check the sensor model, I2C wiring and I2C settings. " + " | ".join(failures))


def run_wand(sock, args):
    try:
        import board
        from adafruit_lsm6ds.lsm6ds3trc import LSM6DS3TRC
    except ImportError as exc:
        raise RuntimeError("Activate the Pi environment that runs read_imu.py. It needs "
                           "adafruit-blinka and adafruit-circuitpython-lsm6ds.") from exc

    detector = SwingDetector(args.gyro_threshold, args.accel_threshold)
    bus = board.I2C()
    try:
        sensor = find_sensor(bus, LSM6DS3TRC)
        print("Hold the wand still for one second, then swing. Pause between swings. Ctrl+C to stop.",
              flush=True)
        with ThreadPoolExecutor(max_workers=1) as network:
            while True:
                start = time.monotonic()
                speed = math.hypot(*sensor.gyro)
                accel_deviation = abs(math.hypot(*sensor.acceleration) - GRAVITY)
                if detector.update(start, speed, accel_deviation):
                    print("Swing detected.", flush=True)
                    # Wait for replies separately so we keep sampling during retries.
                    network.submit(send_cast, sock)
                time.sleep(max(0.0, SAMPLE_INTERVAL - (time.monotonic() - start)))
    finally:
        bus.deinit()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receiver", required=True, help="LED Pi's IPv4 address")
    parser.add_argument("--port", type=int, default=PORT, help=f"receiver UDP port (default {PORT})")
    parser.add_argument("--test", action="store_true",
                        help="send one test toggle and wait for confirmation without an IMU")
    parser.add_argument("--gyro-threshold", type=float, default=2.8,
                        help="swing rotation threshold in rad/s (default 2.8)")
    parser.add_argument("--accel-threshold", type=float, default=6.0,
                        help="swing acceleration magnitude deviation from gravity in m/s² (default 6)")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if not all(math.isfinite(x) and x > 0 for x in (args.gyro_threshold, args.accel_threshold)):
        parser.error("motion thresholds must be finite and greater than zero")

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect((args.receiver, args.port))
            print(f"LED receiver at {args.receiver}:{args.port}", flush=True)
            if args.test:
                return 0 if send_cast(sock) else 1
            run_wand(sock, args)
    except KeyboardInterrupt:
        print("\nSender stopped.")
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"Sender error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
