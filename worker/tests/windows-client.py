"""Use the real Windows client's DPAPI queue and HTTP code against local Workers."""
import json
from pathlib import Path
import sys

from pisko.agent_core import Queue, authorization_revoked, report, sync


def main():
    base, credential, directory, revoked = json.load(sys.stdin)
    if not base.startswith("http://127.0.0.1:"):
        raise SystemExit("Use a local test endpoint.")
    assert authorization_revoked(base, credential) is revoked
    if not revoked:
        queue = Queue(Path(directory) / "windows-qa.db")
        queue.add(report("position", 300, status="unavailable"))
        assert queue.pending()
        assert sync(queue, base, credential, lambda: False) == "Connected"
        assert not queue.pending()
    print("Windows client verified against the local Worker.")


if __name__ == "__main__":
    main()
