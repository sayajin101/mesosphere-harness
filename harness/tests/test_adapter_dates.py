#!/usr/bin/env python3
"""verify.py reads each adapter's verified date instead of trusting it to be recent.

An adapter's CAPABILITIES.md describes an engine as it was on one day, and it is the
file in the harness that goes out of date fastest. Each one states the day it was last
verified on a `Verified: YYYY-MM-DD` line. verify.py warns when that day is more than
60 days back or the line is missing, and fails when the date cannot be read, because
a date nobody could read was not checked.

A warning, not a failure: a stale file says go and look, it does not say the vault is
broken, and a gate that goes red by the calendar alone teaches people to ignore it.

Read-only with respect to the repo: temp directories and verify.py.
"""
import pathlib, subprocess, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
VERIFY = ROOT / "harness" / "verify.py"
TODAY = "2026-06-30"

fails = []
cases = 0


def expect(cond, label, out=""):
    global cases
    cases += 1
    print(("ok   " if cond else "FAIL ") + label)
    if not cond:
        print("     " + str(out).strip().replace("\n", "\n     ")[-600:])
        fails.append(label)


def run(adapters, today=TODAY, extra=()):
    """Run verify.py on a small vault holding the given {adapter name: file text}."""
    with tempfile.TemporaryDirectory() as tmp:
        d = pathlib.Path(tmp)
        (d / "outcomes.md").write_bytes(b"| L-1 | a lesson | 2026-01-01 | parked | | | none |\n")
        if adapters is not None:
            (d / "harness" / "adapters").mkdir(parents=True)
        for name, text in (adapters or {}).items():
            (d / "harness" / "adapters" / name).mkdir()
            if text is not None:
                (d / "harness" / "adapters" / name / "CAPABILITIES.md").write_bytes(text.encode("utf-8"))
        args = [sys.executable, str(VERIFY), "--no-wrappers", "--outcomes", "outcomes.md", *extra]
        if today:
            args += ["--today", today]
        r = subprocess.run(args, capture_output=True, text=True, timeout=120, cwd=d,
                           encoding="utf-8", errors="replace")
        return r.returncode, (r.stdout or "") + (r.stderr or "")


def page(line):
    return "# Capabilities: Some Engine\n\nWhat it can do.\n\n" + line + "\n\n## Provides\n\nThings.\n"


F = "harness/adapters/eng/CAPABILITIES.md"

code, out = run({"eng": page("Verified: 2026-06-20, engine 1.2, macOS.")})
expect(code == 0 and f"ok    {F}: verified 2026-06-20, 10 days ago" in out and "warn  " not in out,
       "a date ten days back passes and is shown as checked", out)

code, out = run({"eng": page("Verified: 2026-05-01, engine 1.2, macOS.")})
expect(code == 0 and f"warn  {F}: verified 2026-05-01, 60 days ago" not in out
       and f"ok    {F}: verified 2026-05-01, 60 days ago" in out,
       "exactly 60 days back is still fresh", out)

code, out = run({"eng": page("Verified: 2026-04-30, engine 1.2, macOS.")})
expect(code == 0 and f"warn  {F}: verified 2026-04-30, 61 days ago" in out and ", 0 failures, 1 warnings" in out,
       "61 days back warns, names the file and the age, and does not fail the vault", out)

code, out = run({"eng": page("Last verified in the spring on a Mac.")})
expect(code == 0 and f"warn  {F}: no `Verified: YYYY-MM-DD` line" in out,
       "a file with no Verified line warns that it is undated", out)

code, out = run({"eng": page("It was Verified: 2026-06-20 in the middle of a sentence.")})
expect(code == 0 and f"warn  {F}: no `Verified: YYYY-MM-DD` line" in out,
       "a date in the middle of a line is not the fixed place", out)

code, out = run({"eng": page("Verified: 2026-13-40, engine 1.2.")})
expect(code != 0 and f"FAIL  {F}: its Verified line reads '2026-13-40'" in out,
       "a date that is not a real day fails, because its age was not checked", out)

code, out = run({"eng": page("Verified: <YYYY-MM-DD>, <engine version>.")})
expect(code != 0 and f"FAIL  {F}" in out and "not a date" in out,
       "an unfilled placeholder in a real adapter fails", out)

code, out = run({"eng": page("Verified: 2026-07-15, engine 1.2.")})
expect(code == 0 and f"warn  {F}: verified 2026-07-15, which is 15 days in the future" in out,
       "a date in the future warns", out)

code, out = run({"eng": page("Verified: 2026-06-20.\n\nVerified: 2020-01-01, an older note further down.")})
expect(code == 0 and "10 days ago" in out and "warn  " not in out, "the first Verified line is the one read", out)

code, out = run({"_template": page("Verified: <YYYY-MM-DD>, <engine version>."),
                 "eng": page("Verified: 2026-06-29.")})
expect(code == 0 and "_template" not in out and "1 days ago" in out,
       "a template folder is not an adapter and is not read", out)

code, out = run({"a": page("Verified: 2026-06-29."), "b": page("Verified: 2026-01-01."), "c": page("none")})
expect(code == 0 and "adapters/a/CAPABILITIES.md: verified" in out and "adapters/b/CAPABILITIES.md: verified 2026-01-01, 180 days ago" in out
       and "adapters/c/CAPABILITIES.md: no `Verified" in out and ", 0 failures, 2 warnings" in out,
       "each adapter is judged on its own", out)

code, out = run({"eng": None})
expect(code == 0 and "adapters" not in out, "an adapter folder with no capabilities file says nothing", out)

code, out = run(None)
expect(code == 0 and "adapters" not in out and ", 0 failures, 0 warnings" in out,
       "a vault with no adapters folder passes with nothing to say", out)

code, out = run({"eng": page("Verified: 2026-06-20.")}, today="yesterday")
expect(code == 2 and "--today must be a date" in out, "a --today that is not a date is refused, not ignored", out)

code, out = run({"eng": page("Verified: 2020-01-01.")}, today=None)
expect(code == 0 and "days ago. That is past 60 days" in out,
       "with no --today the real date is used, and an old file warns", out)

if fails:
    print(f"\nADAPTER DATE TEST FAILED ({len(fails)} of {cases} cases)")
    sys.exit(1)
print(f"\nADAPTER DATE TEST OK ({cases} cases)")
