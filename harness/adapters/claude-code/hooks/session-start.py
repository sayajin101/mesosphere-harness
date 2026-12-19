#!/usr/bin/env python3
"""Claude Code SessionStart hook: make the vault load observable instead of trusted.

Injects SOUL.md and IDENTITY.md in full and harness/CONTRACT-CORE.md (the short form of
the contract) as additionalContext, so a session wears the vault whether or not it follows
the loader instruction in ~/.claude/CLAUDE.md. Claude Code caps this string at 10,000
characters and hands the session a 2,000 character preview of anything longer, so INDEX.md
and the full contract are read by the agent as its first step, and a load that is still
over the cap says so to the model and to the user. A session on 2026-10-07 skipped that
instruction and then asserted a hardware fact about the owner's machine that the
vault plainly contradicted, ran substantial work with no ledger, and broke the
write rules. Nothing noticed, because an instruction is not observable.

Wire it in the USER-level settings (it applies to every repo on the machine), with
that machine's clone path, and confirm the field names against the current hooks
reference:

  "hooks": {
    "SessionStart": [{"matcher": "startup|resume|clear|compact",
                      "hooks": [{"type": "command", "timeout": 15,
                        "command": "python3 \"<clone>/harness/adapters/claude-code/hooks/session-start.py\""}]}]
  }

`compact` is in the matcher because contract section 1.4 asks for a re-read after
compaction. The vault is located from this file's own path, or MESOSPHERE_DIR when set.
A missing vault never blocks a session: it exits 0 and says, to the model and to the
user, that the persona was NOT loaded, because a silent hook looks exactly like one
that worked.

Review reminders (optional, off unless the owner opts in): when the vault root holds
review-reminders.json, a fresh session (source "startup") counts what is waiting on
the owner and, if the oldest unarchived review digest is at least remind_after_days
old, tells them, at most once every at_most_every_hours. A digest counts as reviewed
once it is moved to episodic/archive/. The last reminder time lives in .reminder-state
at the vault root, which is gitignored. Example config:

  {"remind_after_days": 7, "at_most_every_hours": 24}

Any error in the reminder is swallowed: a reminder must never stop the vault loading.

Review job health (always on where the job runs): a fresh session (source "startup"
or "clear") reads the weekly review job's status files under MESOSPHERE_STATE, default
~/schedules/mesosphere-review, and tells the owner when the last run failed or no run
has finished in over 8 days. It is not throttled and stops only when a run succeeds.
A machine without that folder gets nothing. See harness/review-job/README.md.
"""
import json, os, pathlib, sys

# The context itself is built by the vendor neutral core in harness/session_context.py;
# this hook only wraps it in the JSON Claude Code's SessionStart event expects.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3]))
from session_context import COMPACT_CORE, compact_context, missing_context, reminder, review_job_health  # noqa: E402

# Claude Code saves a hook string longer than this to a file and hands the session a 2,000
# character preview of it, so an over-long load is a load that did not happen.
CAP = 10000

def vault_root():
    override = os.environ.get("MESOSPHERE_DIR")
    return pathlib.Path(override) if override else pathlib.Path(__file__).resolve().parents[4]


def source_of_payload():
    try:
        return json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}").get("source", "unknown")
    except (json.JSONDecodeError, OSError, AttributeError):
        return "unknown"


def emit(context, warning=None):
    out = {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": context}}
    if warning:
        out["systemMessage"] = warning
    # ASCII-only: Windows decodes a hook's stdout with the locale codec, which mangles UTF-8.
    sys.stdout.write(json.dumps(out, ensure_ascii=True))


def main():
    source = source_of_payload()
    root = vault_root()
    missing = [rel for rel in COMPACT_CORE if not (root / rel).is_file()]
    if missing:
        emit(missing_context(root, missing),
             f"Vault NOT loaded: vault files missing under {root.as_posix()}")
        return 0
    try:
        context = compact_context(root, source)
        nudge = reminder(root, source)
        if nudge:
            context += ("\n\nREVIEW REMINDER: " + nudge + " Mention this to the owner once, then "
                        "offer to go through the oldest digest item by item; never decide for them.")
        health = review_job_health(source)
        if health:
            context += ("\n\nREVIEW JOB: " + health + " Tell the owner this at the start of your "
                        "first reply, once, before anything else.")
        over = None
        if len(context) > CAP:
            over = (f"Vault load is {len(context)} characters, over Claude Code's {CAP} cap, so it was "
                    "cut to a preview. Shorten SOUL.md or IDENTITY.md, or the session must read them by hand.")
            context = ("VAULT LOAD CUT SHORT: " + over + " Read SOUL.md, IDENTITY.md and "
                       f"harness/CONTRACT.md from {root.as_posix()} in full now, and tell the owner.\n\n" + context)
        emit(context, " | ".join(x for x in (over, health, nudge) if x) or None)
    except OSError as exc:
        emit(missing_context(root, [str(exc)]), "Vault NOT loaded: the vault could not be read")
    return 0


if __name__ == "__main__":
    sys.exit(main())
