#!/usr/bin/env python3
"""Original WAND2/ACK2 Spellcaster receiver, now with optional looping audio.

UP/DOWN still control an LED (when enabled).
SERVO activates a positional servo and returns it after a short hold (if --servo-gpio configured).
RIGHT starts playback forever; LEFT stops playback (when --audio is supplied).
Default usage remains: python led_receiver.py
Speaker-only Pi: python led_receiver.py --no-led --audio /path/to/audio.mp3
"""
import argparse
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import threading
import time

PAIR = os.environ.get('SPELLCASTER_PAIR', 'e441c96926024a43')
PORT = 47635
ACTIONS = {'UP': 'ON', 'DOWN': 'OFF', 'SERVO': 'ACTIVATE', 'RIGHT': 'PLAY', 'LEFT': 'STOP'}


class LoopingAudio:
    """Start/stop one ffplay process. Duplicate RIGHT never restarts a playing song."""
    def __init__(self, filename, dry_run=False):
        self.filename = filename
        self.dry_run = dry_run
        self.process = None
        self.playing = False

    def start(self):
        if self.dry_run:
            if not self.playing:
                print('AUDIO PLAY (dry-run)', flush=True)
        elif self.process is None or self.process.poll() is not None:
            self.process = subprocess.Popen([
                'ffplay', '-nodisp', '-nostats', '-loglevel', 'error',
                '-loop', '0', '-i', str(self.filename)
            ], stdin=subprocess.DEVNULL)
            print(f'AUDIO PLAY looping {self.filename}', flush=True)
        self.playing = True

    def stop(self):
        if self.dry_run:
            if self.playing:
                print('AUDIO STOP (dry-run)', flush=True)
        elif self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
            self.process = None
            print('AUDIO STOP', flush=True)
        self.playing = False



class ServoActuator:
    """One-off, nonblocking servo activation; repeated ACK retries do not retrigger."""
    def __init__(self, gpio_pin, hold_s=0.6, dry_run=False):
        self.hold_s = hold_s
        self.dry_run = dry_run
        self.busy = False
        self.lock = threading.Lock()
        self.thread = None
        self.servo = None
        if not dry_run:
            from gpiozero import AngularServo
            self.servo = AngularServo(gpio_pin, min_angle=0, max_angle=90, initial_angle=0)

    def activate(self):
        with self.lock:
            if self.busy:
                return
            self.busy = True
            self.thread = threading.Thread(target=self._pulse, daemon=True)
            self.thread.start()

    def _pulse(self):
        try:
            if self.servo is not None:
                self.servo.angle = 90
            print('SERVO ACTIVATE' + (' (dry-run)' if self.dry_run else ''), flush=True)
            time.sleep(self.hold_s)
            if self.servo is not None:
                self.servo.angle = 0
            print('SERVO RETURN', flush=True)
        except Exception as exc:
            print(f'Servo movement error: {exc}', file=sys.stderr, flush=True)
        finally:
            with self.lock:
                self.busy = False

    def close(self):
        if self.thread is not None:
            self.thread.join(timeout=self.hold_s + 1)
        if self.servo is not None:
            self.servo.close()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=PORT)
    parser.add_argument('--gpio', type=int, default=17, help='Existing LED GPIO number')
    parser.add_argument('--active-low', action='store_true')
    parser.add_argument('--no-led', action='store_true', help='Speaker-only Pi: do not use GPIO')
    parser.add_argument('--audio', type=Path, help='WAV/MP3 file to loop when RIGHT arrives')
    parser.add_argument('--servo-gpio', type=int, default=None, help='BCM GPIO connected to servo signal; omit if no servo')
    parser.add_argument('--servo-hold', type=float, default=0.6, help='Seconds to hold activated servo before returning')
    parser.add_argument('--dry-run', action='store_true', help='Log state changes without GPIO/audio')
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('Port must be between 1 and 65535')
    if args.servo_hold <= 0 or args.servo_hold > 10:
        parser.error('--servo-hold must be > 0 and <= 10 seconds')
    if args.servo_gpio is not None and args.servo_gpio not in range(0, 28):
        parser.error('--servo-gpio must be a BCM GPIO number from 0 to 27')
    if args.audio and not args.dry_run:
        if not args.audio.is_file():
            parser.error(f'Audio file not found: {args.audio}')
        if not shutil.which('ffplay'):
            parser.error('ffplay is missing. Run: sudo apt install -y ffmpeg')

    led = None
    if not args.dry_run and not args.no_led:
        try:
            from gpiozero import LED
            led = LED(args.gpio, active_high=not args.active_low)
            led.off()
        except Exception as exc:
            print(f'Cannot initialize LED GPIO{args.gpio}: {exc}', file=sys.stderr)
            return 1

    player = LoopingAudio(args.audio, dry_run=args.dry_run) if (args.audio or args.dry_run) else None
    try:
        servo = ServoActuator(args.servo_gpio, args.servo_hold, dry_run=args.dry_run) if (args.servo_gpio is not None or args.dry_run) else None
    except Exception as exc:
        print(f'Cannot initialize servo: {exc}', file=sys.stderr)
        if led is not None:
            led.close()
        return 1
    led_state = 'OFF'
    latest_seq = {}
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as server:
            server.bind(('0.0.0.0', args.port))
            print(f'Listening on UDP :{args.port}; audio={bool(args.audio)}; LED={led is not None}; servo={servo is not None}', flush=True)
            print('UP/DOWN = LED, SERVO = activate servo, RIGHT/LEFT = audio; Ctrl+C stops.', flush=True)
            while True:
                data, remote = server.recvfrom(256)
                try:
                    words = data.decode('ascii').split(' ')
                    if (len(words) != 5 or words[0] != 'WAND2' or words[1] != PAIR
                            or words[4] not in ACTIONS):
                        continue
                    _, _, session, seq_text, direction = words
                    if (len(session) != 32 or any(c not in '0123456789abcdef' for c in session)
                            or not seq_text.isdecimal() or int(seq_text) < 1):
                        continue
                    seq = int(seq_text)
                    # Do not claim success for audio if no audio player is configured.
                    if direction == 'SERVO' and servo is None:
                        print('Servo command ignored: launch with --servo-gpio PIN', flush=True)
                        continue
                    if direction in ('RIGHT', 'LEFT') and player is None:
                        print('Audio command ignored: launch with --audio FILE', flush=True)
                        continue
                    # Ignore stale packets from this sender session.
                    previous = latest_seq.get(session, 0)
                    if seq > previous:
                        latest_seq[session] = seq
                        if direction == 'UP':
                            if led_state != 'ON':
                                if led is not None:
                                    led.on()
                                led_state = 'ON'
                                print(f'{remote[0]} -> LED ON', flush=True)
                        elif direction == 'DOWN':
                            if led_state != 'OFF':
                                if led is not None:
                                    led.off()
                                led_state = 'OFF'
                                print(f'{remote[0]} -> LED OFF', flush=True)
                        elif direction == 'SERVO':
                            servo.activate()
                        elif direction == 'RIGHT':
                            player.start()
                        else:
                            player.stop()
                    ack = f'ACK2 {PAIR} {session} {seq} {ACTIONS[direction]}'.encode('ascii')
                    server.sendto(ack, remote)
                except (UnicodeError, ValueError):
                    continue
    except KeyboardInterrupt:
        print('\nReceiver stopped.')
    except OSError as exc:
        print(f'Receiver network error: {exc}', file=sys.stderr)
        return 1
    finally:
        if player is not None:
            player.stop()
        if servo is not None:
            servo.close()
        if led is not None:
            led.off()
            led.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
