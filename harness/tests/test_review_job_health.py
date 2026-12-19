#!/usr/bin/env python3
"""A failed or overdue review job reaches the owner in every new session.

In November 2026 the weekly review job failed twice (an expired login, then no
credits) and missed a third run with the machine off. Each outcome was written to a
status file that nobody read, so three weeks passed in silence. This proves the
session start core reads that record, for both the Windows and the Mac layouts, and
that every engine's hook shows the line, run against a throwaway vault so the real
one is never touched.

  python harness/tests/test_review_job_health.py
    -> "REVIEW JOB HEALTH: ALL PASSED", exit 0
"""
import json, os, pathlib, shutil, subprocess, sys, tempfile, time

HARNESS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
import session_context as sc  # noqa: E402

failures = []


def check(name, cond, why=""):
    if not cond:
        failures.append(f"{name}: {why}")
        print(f"FAIL {name}: {why}")
    return cond


def status(state, date, text, age_days, now):
    logs = state / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    p = logs / f"status-{date}.txt"
    # The real wrapper writes a BOM (Out-File -Encoding utf8 under PowerShell 5.1).
    p.write_text(chr(0xFEFF) + text + "\n", encoding="utf-8")
    os.utime(p, (now - age_days * 86400, now - age_days * 86400))


def mac_status(state, text, age_days, now):
    state.mkdir(parents=True, exist_ok=True)
    p = state / "last-run.status"
    p.write_text(text + "\n", encoding="utf-8")
    os.utime(p, (now - age_days * 86400, now - age_days * 86400))


tmp = pathlib.Path(tempfile.mkdtemp(prefix="review-health-"))
try:
    now = time.time()
    ok = True

    # Windows layout: a good run, then a failed one. The failure is named, with its
    # detail and the last good date.
    win = tmp / "win"
    status(win, "2026-11-04", "committed 2026-11-04 20:11:42 episodic/review-digest-2026-11-04.md", 22, now)
    status(win, "2026-11-11", "failed 2026-11-11 20:00:15 the headless run exited 1. Not committing anything from a failed run.", 15, now)
    line = sc.review_job_health("startup", win, now) or ""
    ok &= check("windows-failed", "Review job FAILED" in line and "2026-11-11 20:00:15" in line
                and "headless run exited 1" in line and "Last good run: 2026-11-04" in line, line)

    # Mac layout, one file.
    mac = tmp / "mac"
    mac_status(mac, "2026-11-13 10:00:41 outcome=fail detail=engine exited 1", 1, now)
    line = sc.review_job_health("startup", mac, now) or ""
    ok &= check("mac-failed", "Review job FAILED" in line and "engine exited 1" in line
                and "Last good run: none on record" in line, line)
    mac2 = tmp / "mac2"
    mac_status(mac2, "2026-11-13 10:00:41 outcome=partial detail=none", 1, now)
    line = sc.review_job_health("startup", mac2, now) or ""
    ok &= check("mac-partial", "Review job FAILED" in line and "'partial'" in line, line)

    # Overdue: the last run was good, but it is 10 days old. Missed runs leave no file.
    late = tmp / "late"
    status(late, "2026-11-04", "committed 2026-11-04 20:11:42 x.md", 10, now)
    line = sc.review_job_health("startup", late, now) or ""
    ok &= check("overdue", "Review job overdue" in line and "2026-11-04 (10 days)" in line, line)

    # Healthy: good runs on both layouts say nothing, and a quiet week is good.
    fine = tmp / "fine"
    status(fine, "2026-11-11", "failed 2026-11-11 20:00:15 boom", 9, now)
    status(fine, "2026-11-18", "nothing-new 2026-11-18 20:05:00", 2, now)
    ok &= check("healthy-windows", sc.review_job_health("startup", fine, now) is None,
                str(sc.review_job_health("startup", fine, now)))
    macok = tmp / "macok"
    mac_status(macok, "2026-11-20 10:03:00 outcome=ok detail=digest", 2, now)
    ok &= check("healthy-mac", sc.review_job_health("startup", macok, now) is None,
                str(sc.review_job_health("startup", macok, now)))

    # Absent: no state folder, or one with no run recorded, says nothing.
    ok &= check("absent", sc.review_job_health("startup", tmp / "nope", now) is None)
    (tmp / "empty").mkdir()
    ok &= check("empty", sc.review_job_health("startup", tmp / "empty", now) is None)

    # Only fresh sessions: a resume or a compaction does not repeat it.
    ok &= check("resume-quiet", sc.review_job_health("resume", win, now) is None)
    ok &= check("clear-fires", sc.review_job_health("clear", win, now) is not None)

    # The default folder comes from the environment variable, else the home folder.
    saved = os.environ.pop(sc.STATE_ENV, None)
    try:
        ok &= check("default-state", sc.default_state() == pathlib.Path.home().joinpath(*sc.STATE_DEFAULT),
                    str(sc.default_state()))
        os.environ[sc.STATE_ENV] = str(win)
        ok &= check("env-state", sc.review_job_health("startup", None, now) is not None)
    finally:
        os.environ.pop(sc.STATE_ENV, None)
        if saved is not None:
            os.environ[sc.STATE_ENV] = saved
    if ok:
        print("ok health: failed, overdue, healthy and absent cases all right")

    # The hooks, each run as the engine runs it, against a throwaway vault.
    vault = tmp / "vault"
    for rel in sorted(set(sc.CORE) | set(sc.COMPACT_CORE)):
        (vault / rel).parent.mkdir(parents=True, exist_ok=True)
        (vault / rel).write_text("# " + rel + "\n\nA stub, so the hook loads a vault.\n", encoding="utf-8")
    vault_env = "MESOSPHERE_DIR"
    env = dict(os.environ, **{vault_env: str(vault), sc.STATE_ENV: str(win)})
    hooks_ok = True
    for engine in ("claude-code", "cursor", "gemini"):
        hook = HARNESS / "adapters" / engine / "hooks" / "session-start.py"
        r = subprocess.run([sys.executable, str(hook)], input=json.dumps({"source": "startup"}),
                           capture_output=True, text=True, env=env, timeout=60)
        try:
            out = json.loads(r.stdout)
        except json.JSONDecodeError:
            out = {}
        ctx = out.get("additional_context") or out.get("hookSpecificOutput", {}).get("additionalContext", "")
        shown = out.get("systemMessage", "")
        good = "Review job FAILED" in ctx and (engine == "cursor" or "Review job FAILED" in shown)
        hooks_ok &= check(f"hook-{engine}", r.returncode == 0 and good,
                          f"rc={r.returncode} context has it: {'Review job FAILED' in ctx}, "
                          f"systemMessage: {shown!r}, stderr: {r.stderr[-300:]}")
    # And a healthy machine adds nothing to what the owner sees.
    env_fine = dict(env, **{sc.STATE_ENV: str(fine)})
    r = subprocess.run([sys.executable, str(HARNESS / "adapters" / "claude-code" / "hooks" / "session-start.py")],
                       input=json.dumps({"source": "startup"}), capture_output=True, text=True, env=env_fine, timeout=60)
    hooks_ok &= check("hook-healthy-quiet", "Review job" not in r.stdout, r.stdout[-300:])
    if hooks_ok:
        print("ok hooks: claude-code, cursor and gemini show the failure")
finally:
    shutil.rmtree(tmp, ignore_errors=True)

if failures:
    print(f"REVIEW JOB HEALTH: {len(failures)} FAILED")
    sys.exit(1)
print("REVIEW JOB HEALTH: ALL PASSED")
