#!/usr/bin/env python3
"""The vendor neutral core of the every-session vault load (contract section 1).

What to inject (SOUL, IDENTITY, INDEX, CONTRACT in full), what to say when the vault
cannot be read, and the optional review reminder all live here, so every engine's
session start hook builds the same context. An engine's adapter only wraps the
result in that engine's own output format: Claude Code's hook prints the JSON its
SessionStart event expects; another engine's hook prints whatever its own expects,
or a plain loader (a global instructions file) points the agent at the same files.
"""
import json, os, pathlib, re, time
from datetime import date

CORE = ("SOUL.md", "IDENTITY.md", "INDEX.md", "harness/CONTRACT.md")
# For an engine that caps what a session start hook may inject: SOUL and IDENTITY in full,
# plus the short form of the contract. INDEX and the full contract are then read by the
# agent as its first step. Which engines need this is an adapter fact (CAPABILITIES.md).
COMPACT_CORE = ("SOUL.md", "IDENTITY.md", "harness/CONTRACT-CORE.md")


def loaded_context(root, source):
    parts = [
        f"VAULT LOADED BY THE SESSIONSTART HOOK (source: {source}). The persona vault at "
        f"{root.as_posix()} is injected below, in full, so the load cannot be skipped. SOUL and "
        "IDENTITY are always in context. INDEX is a map: pull its pages just in time from that "
        "path. CONTRACT is obeyed exactly, including the task ledger for substantial work and "
        "the dash rule. Do not re-read these four files; they are already here."
    ]
    for rel in CORE:
        # A stray byte must not stop the whole vault loading (round 9 review).
        text = (root / rel).read_text(encoding="utf-8", errors="replace").strip()
        parts.append(f"===== {rel} =====\n{text}")
    return "\n\n".join(parts)


def compact_context(root, source):
    parts = [
        f"VAULT LOADED BY THE SESSIONSTART HOOK (source: {source}). The persona vault is at "
        f"{root.as_posix()}. SOUL and IDENTITY are injected below in full and are always in "
        "context: do not re-read them. The contract is injected in its short form. Before "
        "anything else, read INDEX.md from that path as a map (pull its pages just in time). "
        "Read harness/CONTRACT.md in full before any vault write or substantial work."
    ]
    for rel in COMPACT_CORE:
        text = (root / rel).read_text(encoding="utf-8", errors="replace").strip()
        parts.append(f"===== {rel} =====\n{text}")
    return "\n\n".join(parts)


def missing_context(root, missing):
    return (f"VAULT NOT loaded: the SessionStart hook could not read {', '.join(missing)} under "
            f"{root.as_posix()}. The owner's persona, red lines and contract are NOT in context. "
            "Tell the owner before doing substantial work, and load the vault by hand if it exists "
            "elsewhere on this machine.")


def outstanding(root):
    """What is waiting on the owner: unarchived digests, unverified pages, waiting lessons."""
    digests = sorted(re.match(r"review-digest-(\d{4}-\d{2}-\d{2})", p.name).group(1)
                     for p in (root / "episodic").glob("review-digest-*.md")
                     if re.match(r"review-digest-\d{4}-\d{2}-\d{2}", p.name))
    unverified = 0
    for d in ("heuristics", "taste", "voice", "people", "decisions", "skills"):
        for p in (root / d).rglob("*.md"):
            # One stray byte in one page must not silence the reminder (round 19).
            if re.search(r"^status:\s*mined-unverified\s*$", p.read_text(encoding="utf-8", errors="replace"), re.M):
                unverified += 1
    waiting = 0
    tracker = root / "episodic" / "lesson-outcomes.md"
    if tracker.is_file():
        for line in tracker.read_text(encoding="utf-8", errors="replace").split("\n"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if line.startswith("| L-") and len(cells) == 7 and cells[3] == "waiting" \
                    and cells[0] != "L-example":
                waiting += 1
    return digests, unverified, waiting


def reminder(root, source, now=None):
    """Return the reminder line, or None. Writes the throttle state only when it fires."""
    try:
        cfg_path = root / "review-reminders.json"
        if source != "startup" or not cfg_path.is_file():
            return None
        cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))  # a BOM must not switch reminders off
        after_days = int(cfg.get("remind_after_days", 7))
        every_hours = float(cfg.get("at_most_every_hours", 24))
        now = time.time() if now is None else now
        state = root / ".reminder-state"
        if state.is_file():
            last = float(state.read_text(encoding="utf-8").strip() or 0)
            if now - last < every_hours * 3600:
                return None
        digests, unverified, waiting = outstanding(root)
        if not digests:
            return None
        oldest = digests[0]
        age = (date.fromtimestamp(now) - date.fromisoformat(oldest)).days
        if age < after_days:
            return None
        state.write_text(str(int(now)), encoding="utf-8")
        return (f"Review waiting: {len(digests)} digest(s), oldest {oldest} ({age} days), "
                f"{unverified} unverified page(s), {waiting} waiting lesson(s). "
                "Ask this session to walk you through the oldest digest.")
    except Exception:
        return None


# The weekly review job records each run's outcome in its state folder, outside the
# clone. That record reached nobody: in November 2026 one run failed on an expired
# login, the next on exhausted credits, and the one after never started because the
# machine was off, and three weeks passed before anyone looked. So every new session
# reads the record and says so when the job is not healthy.
STATE_ENV = "MESOSPHERE_STATE"
STATE_DEFAULT = ("schedules", "mesosphere-review")
GOOD_OUTCOMES = {"committed", "nothing-new", "ok", "no-op"}  # Windows words, then the Mac's
OVERDUE_DAYS = 8  # a weekly job plus a day of slack


def default_state():
    override = os.environ.get(STATE_ENV)
    return pathlib.Path(override).expanduser() if override else pathlib.Path.home().joinpath(*STATE_DEFAULT)


def review_runs(state):
    """Every recorded run as (mtime, outcome, when, detail), oldest first.

    Windows keeps one logs/status-DATE.txt per run, "<outcome> <date> <time> <detail>";
    the Mac keeps a single last-run.status, "<date> <time> outcome=<word> detail=<text>".
    """
    runs = []
    for p in (state / "logs").glob("status-*.txt") if (state / "logs").is_dir() else []:
        if not re.fullmatch(r"status-\d{4}-\d{2}-\d{2}\.txt", p.name):
            continue
        first = (p.read_text(encoding="utf-8-sig", errors="replace").strip().split("\n") or [""])[0]
        m = re.match(r"(\S+)\s+(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\s*(.*)", first)
        if m:
            runs.append((p.stat().st_mtime, m.group(1), m.group(2), m.group(3).strip()))
    mac = state / "last-run.status"
    if mac.is_file():
        first = (mac.read_text(encoding="utf-8-sig", errors="replace").strip().split("\n") or [""])[0]
        m = re.match(r"(\S+ \S+) outcome=(\S+)(?: detail=(.*))?", first)
        if m:
            detail = (m.group(3) or "").strip()
            runs.append((mac.stat().st_mtime, m.group(2), m.group(1), "" if detail == "none" else detail))
    return sorted(runs)


def review_job_health(source, state=None, now=None):
    """Return a line for the owner when the review job is unhealthy, else None.

    Fires on a fresh session ("startup" or "clear") and on every one of them, not
    throttled: it stops only when a run succeeds. A machine without the job (no state
    folder, or no run recorded) gets nothing.
    """
    if source not in ("startup", "clear"):
        return None
    state = pathlib.Path(state) if state else default_state()
    try:
        if not state.is_dir():
            return None
        runs = review_runs(state)
        if not runs:
            return None
        now = time.time() if now is None else now
        good = [r for r in runs if r[1] in GOOD_OUTCOMES]
        last_good = good[-1][2][:10] if good else "none on record"
        last = runs[-1]
        if last[1] not in GOOD_OUTCOMES:
            detail = (last[3] or "no detail recorded")[:300]
            return (f"Review job FAILED: its last run ({last[2]}) ended '{last[1]}': {detail} "
                    f"Last good run: {last_good}. Logs: {state.as_posix()}. Fix the cause, then "
                    "run the job by hand or wait for the next scheduled run.")
        days = int((now - good[-1][0]) // 86400)
        if days > OVERDUE_DAYS:
            return (f"Review job overdue: no run has finished since {last_good} ({days} days). "
                    "The machine may have been off or asleep at run time, or the schedule is "
                    f"broken. Logs: {state.as_posix()}.")
        return None
    except Exception as exc:  # a health check must never stop the vault loading
        return f"Review job state could not be read ({exc.__class__.__name__}); check {state.as_posix()} by hand."
