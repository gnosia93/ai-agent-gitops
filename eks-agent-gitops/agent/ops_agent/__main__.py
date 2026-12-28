"""CLI

  python -m ops_agent detect                         # 규칙 기반 감지만 (LLM 호출 없음)
  python -m ops_agent investigate "증상 설명"          # 사람이 직접 조사 요청
  python -m ops_agent investigate --dry-run "..."    # PR/이슈를 만들지 않고 diff 만 출력
  python -m ops_agent watch                          # 주기적으로 감지 → 조사 (클러스터 안에서 실행)
"""

import argparse
import dataclasses
import sys
import time

from . import audit, config, detect, gitea_tools, k8s_tools, runner


def main() -> int:
    ap = argparse.ArgumentParser(prog="ops_agent")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("detect")
    inv = sub.add_parser("investigate")
    inv.add_argument("incident")
    inv.add_argument("--dry-run", action="store_true")
    w = sub.add_parser("watch")
    w.add_argument("--dry-run", action="store_true")
    w.add_argument("--once", action="store_true", help="한 번만 감지/조사하고 종료")
    args = ap.parse_args()

    cfg = config.load()
    if getattr(args, "dry_run", False):
        cfg = dataclasses.replace(cfg, dry_run=True)

    if args.cmd == "detect":
        k8s_tools.load_kube()
        for inc in detect.detect(cfg):
            print(f"[{inc.fingerprint}] {inc.app}\n  " + "\n  ".join(inc.signals))
        return 0

    if args.cmd == "investigate":
        res = runner.investigate(cfg, args.incident)
        print("\n" + "=" * 60 + f"\n{res.report}\n" + "=" * 60)
        return 0 if res.stop_reason == "end_turn" else 1

    # watch
    k8s_tools.load_kube()
    git = gitea_tools.Gitea(cfg)
    # fingerprint -> 처리 완료 시각 / 시도 횟수. 프로세스가 재시작되면 브랜치 존재 여부로 중복을 막는다.
    handled: dict[str, float] = {}
    attempts: dict[str, tuple[int, float]] = {}
    audit.log("watch_start", dry_run=cfg.dry_run, interval=cfg.watch_interval_s)
    while True:
        try:
            for inc in detect.detect(cfg):
                fp = inc.fingerprint
                if fp in handled or attempts.get(fp, (0, 0))[0] >= 3 or git.branch_exists(f"ops-agent/{fp}"):
                    continue
                audit.log("incident_detected", fingerprint=fp, app=inc.app, signals=inc.signals)
                n, first = attempts.get(fp, (0, time.time()))
                attempts[fp] = (n + 1, first)
                try:
                    runner.investigate(cfg, inc.to_prompt(), fingerprint=fp)
                    handled[fp] = time.time()  # 끝까지 조사한 것만 처리 완료로 기록 (실패하면 다음 주기에 재시도, 최대 3회)
                except Exception as e:
                    audit.log("investigation_error", fingerprint=fp, attempt=n + 1, error=repr(e))
        except Exception as e:  # watch 루프는 죽지 않는다
            audit.log("watch_error", error=repr(e))
        if args.once:
            return 0
        # 오래된 기록은 정리 (같은 문제가 6시간 뒤 다시 나면 다시 조사)
        now = time.time()
        handled = {k: v for k, v in handled.items() if now - v < 6 * 3600}
        attempts = {k: v for k, v in attempts.items() if now - v[1] < 6 * 3600}
        time.sleep(cfg.watch_interval_s)


if __name__ == "__main__":
    sys.exit(main())
