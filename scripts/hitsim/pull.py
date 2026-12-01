"""Pull this season's league timelines for the hit simulator's fit.

    python scripts/hitsim/pull.py --out ~/curling-work/hitsim [--exclude ids.txt]

Pages /api/games back to 2026-08-01, writes catalogue.json (the wanted rows,
each flagged ``excluded`` when its source id is on the --exclude list), and
fetches each wanted game's /g/{sid}/timeline.json to tl/{sid}.json, one at a
time, a second apart. A timeline already on disk is not fetched again, and an
excluded game is not fetched at all. The schema test (schema_version >= 9) is
left to reduce.mjs, which sees the document.

--exclude is one source id per line, built from
``ADMIN_TOKEN=... python scripts/flags.py list --status open --json``.
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://curling.dimmit.net"
FLOOR = "2026-08-01"        # the season's start: paging stops once a page reaches before it
RETRIES = 3                 # a 503 is tried again this many times
RETRY_WAIT_S = 5
PAUSE_S = 1


def fetch(url, opener=urllib.request.urlopen, sleep=time.sleep, timeout=60):
    """The body of ``url``; a 503 is retried RETRIES times, RETRY_WAIT_S apart."""
    for attempt in range(RETRIES + 1):
        try:
            with opener(url, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code != 503 or attempt == RETRIES:
                raise
            sleep(RETRY_WAIT_S)


def wanted(row):
    """The Data line: a 2026-2027 league, fours or doubles, a finished game."""
    return ((row.get("league") or "").endswith("2026-2027")
            and row.get("format") in ("fours", "doubles")
            and row.get("status") == "ready")


def page_catalogue(get=fetch, sleep=time.sleep):
    """Every catalogue row from the newest back to the first page that reaches before FLOOR."""
    rows, before = [], None
    while True:
        page = json.loads(get(f"{BASE}/api/games" + (f"?before={urllib.parse.quote(before)}" if before else "")))
        rows += page["games"]
        before = page.get("older")
        oldest = min((g["played_at"] for g in page["games"] if g.get("played_at")), default="")
        if not before or oldest < FLOOR:
            break
        sleep(PAUSE_S)
    seen = {}
    for r in rows:
        seen[r["source_id"]] = r
    return list(seen.values())


def _write(path, body):
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_bytes(body if isinstance(body, bytes) else body.encode())
    tmp.replace(path)


def pull(out, exclude=(), get=fetch, sleep=time.sleep):
    out = Path(out).expanduser()
    (out / "tl").mkdir(parents=True, exist_ok=True)
    exclude = set(exclude)
    rows = page_catalogue(get, sleep)
    want = [dict(r, **({"excluded": True} if r["source_id"] in exclude else {}))
            for r in rows if wanted(r) and (r.get("played_at") or "") >= FLOOR]
    _write(out / "catalogue.json", json.dumps(want))
    result = {"catalogue": len(rows), "wanted": len(want), "excluded": sum(1 for r in want if r.get("excluded")),
              "on_disk": 0, "fetched": 0, "failed": []}
    for r in want:
        if r.get("excluded"):
            continue
        dest = out / "tl" / f"{r['source_id']}.json"
        if dest.exists():
            result["on_disk"] += 1
            continue
        try:
            body = get(f"{BASE}/g/{r['source_id']}/timeline.json")
        except (urllib.error.URLError, OSError) as e:
            print(f"FAIL {r['source_id']}: {e}", file=sys.stderr, flush=True)
            result["failed"].append(r["source_id"])
            continue
        _write(dest, body)
        result["fetched"] += 1
        sleep(PAUSE_S)
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--exclude", help="a file of source ids, one per line")
    args = ap.parse_args(argv)
    ids = set()
    if args.exclude:
        ids = {ln.strip() for ln in Path(args.exclude).expanduser().read_text().splitlines()
               if ln.strip() and not ln.startswith("#")}
    result = pull(args.out, ids)
    print(json.dumps({k: (len(v) if isinstance(v, list) else v) for k, v in result.items()}))
    return 1 if result["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
