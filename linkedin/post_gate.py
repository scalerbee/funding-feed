"""Decide whether this run may publish, so the workflow can run often without over-posting.

GitHub's scheduled runs are often hours late or skipped, so the workflow fires every 15 minutes
in the daytime and this gate picks when to actually post:
  * only inside the posting window (IST), so nothing goes out at 2-6 am;
  * at least MIN_GAP_MIN minutes after the previous post (spaces posts out, drains any backlog);
  * only if some queue item is due (post_after has passed and its id is not in posted.json).
Stdlib only, so the workflow can run it before installing anything.

Usage: python linkedin/post_gate.py   -> prints the reason, writes due=true|false to $GITHUB_OUTPUT
Set FORCE=1 to skip the window/gap rules (manual run).
"""
import datetime as dt
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
LOG_FILE = os.path.join(HERE, "posted.json")
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
WINDOW = (dt.time(8, 30), dt.time(21, 0))  # IST
MIN_GAP_MIN = 90


def _ts(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def load():
    log = json.load(open(LOG_FILE, encoding="utf-8")) if os.path.exists(LOG_FILE) else []
    queue = []
    for qf in sorted(glob.glob(os.path.join(HERE, "queue*.json"))):  # queue.json, queue_investors.json
        queue += json.load(open(qf, encoding="utf-8"))
    return log, queue


def closed_ids(today):
    """Queue ids whose opportunity in data.json has closed (archived, or deadline before today IST)."""
    path = os.path.join(HERE, "..", "data.json")
    try:
        data = json.load(open(path, encoding="utf-8"))
    except Exception:
        return set()
    shut = {i["id"] for i in data.get("archive", [])}
    shut |= {i["id"] for i in data.get("items", []) if i.get("deadline") and i["deadline"] < today}
    return shut


def is_closed(q, shut):
    qid = q.get("id") or ""
    return len(qid) > 11 and qid[11:] in shut  # ids look like YYYY-MM-DD-<item id>


def pending_all(log, queue, now):
    """Unposted, still-open queue items (due or not yet due)."""
    done = {e.get("id") for e in log}
    shut = closed_ids(now.astimezone(IST).date().isoformat())
    return [q for q in queue if q.get("id") not in done and not is_closed(q, shut)]


def next_post(log, queue, now=None, force=False):
    """Return (item or None, reason)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    pending = [q for q in pending_all(log, queue, now)
               if not q.get("post_after") or _ts(q["post_after"]) <= now]
    if not pending:
        return None, "nothing due"
    item = sorted(pending, key=lambda q: q.get("post_after") or "")[0]
    if force:
        return item, f"forced; {len(pending)} due"
    local = now.astimezone(IST).time()
    if not (WINDOW[0] <= local <= WINDOW[1]):
        return None, f"outside posting window ({local:%H:%M} IST); {len(pending)} due"
    times = [_ts(e["posted_at"]) for e in log if e.get("posted_at")]
    if times:
        gap = (now - max(times)).total_seconds() / 60
        if gap < MIN_GAP_MIN:
            return None, f"last post {gap:.0f} min ago (< {MIN_GAP_MIN}); {len(pending)} due"
    return item, f"{len(pending)} due"


if __name__ == "__main__":
    log, queue = load()
    if "--any-pending" in sys.argv:  # exit 0 if anything is still waiting to be posted (now or later)
        sys.exit(0 if pending_all(log, queue, dt.datetime.now(dt.timezone.utc)) else 1)
    item, why = next_post(log, queue, force=os.environ.get("FORCE") == "1")
    print(("POST " + item["id"] + " — " if item else "SKIP — ") + why)
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as f:
            f.write(f"due={'true' if item else 'false'}\n")
    sys.exit(0)
