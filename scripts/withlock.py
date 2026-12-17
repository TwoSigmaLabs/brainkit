#!/usr/bin/env python3
"""Run a command under an exclusive flock, or use `with locked(path):` from Python.

  withlock.py <lockfile> [-t 30] -- <cmd...>
Exit 75 (EX_TEMPFAIL) if the lock is not acquired within the timeout; otherwise the
command's exit code. The lock is released when the process exits (even on crash).
"""
import contextlib
import fcntl
import os
import subprocess
import sys
import time

EX_TEMPFAIL = 75


@contextlib.contextmanager
def locked(path, timeout=30.0):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        deadline = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"lock busy: {path}")
                time.sleep(0.05)
        os.ftruncate(fd, 0)
        os.write(fd, f"{os.getpid()} {time.strftime('%Y-%m-%dT%H:%M:%S')}\n".encode())
        yield
    finally:
        os.close(fd)  # closing the fd releases the flock


def main(argv):
    if "--" not in argv or argv.index("--") < 1:
        sys.exit("usage: withlock.py <lockfile> [-t SECONDS] -- <cmd...>")
    i = argv.index("--")
    opts, cmd = argv[:i], argv[i + 1:]
    timeout = 30.0
    if "-t" in opts:
        j = opts.index("-t")
        timeout = float(opts[j + 1])
        del opts[j:j + 2]
    if len(opts) != 1 or not cmd:
        sys.exit("usage: withlock.py <lockfile> [-t SECONDS] -- <cmd...>")
    try:
        with locked(opts[0], timeout):
            return subprocess.call(cmd)
    except TimeoutError as e:
        print(f"withlock: {e} (waited {timeout:g}s)", file=sys.stderr)
        return EX_TEMPFAIL


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
