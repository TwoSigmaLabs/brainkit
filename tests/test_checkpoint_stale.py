"""Self-check for `checkpoint_pointer.py stale`: run `python3 tests/test_checkpoint_stale.py`."""
import os, subprocess, sys, tempfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent / "scripts"


def thread(root, name, status, age_days):
    d = root / "threads" / name
    d.mkdir(parents=True)
    h = d / "handoff.md"
    h.write_text(f"---\nname: {name}\nstatus: {status}\n---\nbody\n")
    t = time.time() - age_days * 86400
    os.utime(h, (t, t))


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    thread(root, "old-live", "live", 30)
    thread(root, "old-resumed", "resumed-by abc", 30)
    thread(root, "old-done", "done", 30)
    thread(root, "fresh-live", "live", 1)
    out = subprocess.run([sys.executable, str(HERE / "checkpoint_pointer.py"), "stale", "--days", "14"],
                         env={**os.environ, "BRAIN_DIR": tmp}, capture_output=True, text=True, check=True).stdout
    names = {l.split("\t")[0] for l in out.splitlines()}
    assert names == {"old-live", "old-resumed"}, names
print("ok")
