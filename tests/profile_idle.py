"""Sample an idle packaged agent in an isolated Windows profile."""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil


def profile(executable, seconds):
    root = Path("build").resolve()
    with tempfile.TemporaryDirectory(prefix="idle-agent-", dir=root) as profile_dir:
        process = psutil.Popen([str(Path(executable).resolve()), "--tray"], env={**os.environ, "LOCALAPPDATA": profile_dir},
                               creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            deadline = time.monotonic() + 10
            while not (Path(profile_dir) / "PISKO Device Tracker" / "pending.db").exists():
                if process.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError("The idle agent did not initialize")
                time.sleep(0.1)
            time.sleep(2)
            cpu = process.cpu_times()
            start = time.monotonic()
            samples = []
            for _ in range(seconds):
                samples.append(process.memory_info().rss)
                time.sleep(1)
            elapsed = time.monotonic() - start
            end = process.cpu_times()
            return {"seconds": round(elapsed, 2), "cpu_seconds": round(end.user + end.system - cpu.user - cpu.system, 4),
                    "median_rss_mib": round(sorted(samples)[len(samples) // 2] / 2**20, 2),
                    "peak_rss_mib": round(max(samples) / 2**20, 2)}
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)


if __name__ == "__main__":
    print(json.dumps(profile(sys.argv[1], int(sys.argv[2]))), flush=True)
