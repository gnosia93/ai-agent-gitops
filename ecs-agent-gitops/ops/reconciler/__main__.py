"""python -m reconciler [plan|apply] [--service NAME]"""

import argparse
import os
import sys

from .engine import Reconciler, log
from .source import GitSource


def main() -> int:
    ap = argparse.ArgumentParser(prog="reconciler")
    ap.add_argument("cmd", choices=["plan", "apply"], nargs="?", default="apply")
    ap.add_argument("--service")
    a = ap.parse_args()

    region = os.getenv("AWS_REGION", "ap-northeast-2")
    rev, specs = GitSource().load_specs()
    rec = Reconciler(region)
    log("reconcile_start", revision=rev[:12], services=list(specs), mode=a.cmd)
    rc = 0
    for name, spec in specs.items():
        if a.service and name != a.service:
            continue
        try:
            rec.apply_one(spec, rev, dry_run=(a.cmd == "plan"))
        except Exception as e:  # 한 서비스 실패가 다른 서비스 reconcile 을 막지 않게
            log("error", service=name, error=repr(e))
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
