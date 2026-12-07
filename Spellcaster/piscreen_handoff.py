#!/usr/bin/env python3
"""Temporarily give the Adafruit Mini PiTFT to Spellcaster Arcade.

Only manages the Lab 2 piscreen.service when it was running before the game.
Never enables/disables systemd units, never starts an initially inactive unit.
"""
from contextlib import contextmanager
from functools import wraps
import signal
import subprocess
import sys

UNIT = 'piscreen.service'


def _command(*args, timeout=15):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                          check=False)


@contextmanager
def temporary_game_display():
    """Stop piscreen.service before drawing and restore after closing the TFT.

    `sudo -n` prevents a password prompt/freeze during an unattended game. For
    indefinite play the user needs NOPASSWD for only start/stop of this unit.
    """
    try:
        probe = _command('systemctl', 'is-active', '--quiet', UNIT, timeout=4)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f'[TFT] Could not check {UNIT}: {exc}', file=sys.stderr, flush=True)
        raise RuntimeError('Screen service state could not be checked') from exc

    if probe.returncode != 0:
        print(f'[TFT] {UNIT} was not active; nothing to stop or restore.', flush=True)
        yield
        return

    try:
        stopped = _command('sudo', '-n', 'systemctl', 'stop', UNIT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f'Could not stop {UNIT}: {exc}') from exc
    if stopped.returncode != 0:
        msg = (stopped.stderr or stopped.stdout or 'sudo needs configuration').strip()
        raise RuntimeError(
            f'Could not stop {UNIT}: {msg}. '
            'Configure sudo for this one service (see README_SCREEN_HANDOFF.md), '
            'or run with --no-display.')

    print(f'[TFT] Paused {UNIT}; Spellcaster now controls the display.', flush=True)
    old_term = None
    installed_signal = False
    try:
        # Ctrl+C already unwinds Python finally blocks. Turn SIGTERM into an
        # exception too, so a normal `kill` also restores the usual screen.
        try:
            old_term = signal.getsignal(signal.SIGTERM)
            def _term_handler(signum, _frame):
                raise SystemExit(128 + signum)
            signal.signal(signal.SIGTERM, _term_handler)
            installed_signal = True
        except ValueError:
            # Signal handlers only work from the main thread; cleanup still
            # works for ordinary exit and KeyboardInterrupt in other threads.
            pass
        yield
    finally:
        if installed_signal:
            signal.signal(signal.SIGTERM, old_term)
        try:
            restored = _command('sudo', '-n', 'systemctl', 'start', UNIT)
            if restored.returncode:
                msg = (restored.stderr or restored.stdout or 'unknown error').strip()
                print(f'[TFT] WARNING: Could not restore {UNIT}: {msg}',
                      file=sys.stderr, flush=True)
                print(f'[TFT] Restore manually: sudo systemctl start {UNIT}',
                      file=sys.stderr, flush=True)
            else:
                print(f'[TFT] Restored {UNIT}; normal screen is back.', flush=True)
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f'[TFT] WARNING: Could not restore {UNIT}: {exc}',
                  file=sys.stderr, flush=True)
            print(f'[TFT] Restore manually: sudo systemctl start {UNIT}',
                  file=sys.stderr, flush=True)


def manage_piscreen(game_loop):
    """Wrap an existing game loop, without changing the loop or other modes."""
    @wraps(game_loop)
    def wrapped(args, *a, **kw):
        if getattr(args, 'no_display', False):
            return game_loop(args, *a, **kw)
        with temporary_game_display():
            return game_loop(args, *a, **kw)
    return wrapped
