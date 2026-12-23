#!/usr/bin/env python3
"""Compare traces of two public apps, at fixed commits, with hand-checked labels."""
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "skills/legacy-java-explainer/scripts"))
from trace import Tracer  # noqa: E402


def main():
    failed = False
    for case in json.loads((HERE / "labels.json").read_text()):
        with tempfile.TemporaryDirectory() as folder:
            for args in (["init", "-q"], ["fetch", "-q", "--depth", "1", f"https://github.com/{case['name']}", case["commit"]],
                         ["checkout", "-q", "FETCH_HEAD"]):
                subprocess.run(["git", "-C", folder, *args], check=True)
            traces = Tracer(folder).run()["traces"]
        right = 0
        for t in traces:
            path = (t["endpoint"] or " ").split(" ", 1)[1]
            sent = re.split(r"[?#]", t["request"].split(" ", 1)[1])[0].removesuffix(".do")
            shape = "/".join("{*}" if s.startswith("{") else s for s in path.split("/"))
            ok = sent == shape and t["tables"] == case["tables"].get(path)
            right += ok
            if not ok:
                print(f"  wrong: {t['action']} -> {t['endpoint']} {t['tables']} {t['reason']}")
        print(f"{case['name']}: {right}/{case['actions']} correct")
        failed |= right != case["actions"] or len(traces) != case["actions"]
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
