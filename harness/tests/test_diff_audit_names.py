#!/usr/bin/env python3
"""verify.py --diff guards a page whatever its file name looks like.

The diff audit is what stops an agent from setting `status: signed`, and from editing
`raw/`. It used to read file names from git as text split on whitespace. Git quotes a
name that holds anything but plain ASCII, and a split breaks a name that holds a
space, so a page called `Jane Doe.md` or one with an accent in its name was never
matched and could be flipped to signed while the audit passed. A raw file with an
accented name could be edited the same way; one with a space was refused, but under
a name cut off at the space.

Names now arrive from git separated by NUL and unquoted. This test builds a throwaway
repo full of awkward names and makes the audit refuse each change.

It also holds four older gaps in the same audit shut: git settings that reshape the
diff it reads (colour, a page marked as binary), a name that git reads as a pattern,
a page that had no status line before it was signed, and a folder name passed where
a ref belongs.

Every accented name is built with chr(), so this file is plain ASCII.

Read-only with respect to the repo: a temp directory, git inside it, and verify.py.
"""
import os, pathlib, subprocess, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
VERIFY = ROOT / "harness" / "verify.py"
E, U, A = chr(0xE9), chr(0xFC), chr(0xE1)

fails = []
cases = 0


def expect(cond, label, out=""):
    global cases
    cases += 1
    print(("ok   " if cond else "FAIL ") + label)
    if not cond:
        print("     " + str(out).encode("ascii", "backslashreplace").decode("ascii").strip()
              .replace("\n", "\n     ")[-1200:])
        fails.append(label)


ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
ENV["PYTHONIOENCODING"] = "utf-8"


def git(d, *args):
    r = subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.com",
                        "-c", "core.autocrlf=false", *args],
                       cwd=d, capture_output=True, env=ENV, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(f"git {args}: {r.stderr.decode('utf-8', 'replace')}")
    return r


def page(status):
    return f"---\ntype: person\nstatus: {status}\n---\n\n# Someone\n\nA line.\n".encode("utf-8")


def write(d, rel, data):
    p = d / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


def audit(d, ref="HEAD"):
    r = subprocess.run([sys.executable, str(VERIFY), "--no-wrappers", "--outcomes", "outcomes.md",
                        "--diff", ref], cwd=d, capture_output=True, env=ENV, timeout=120)
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", errors="replace")


PLAIN = "people/plain.md"
SPACE = "people/Jane Doe.md"
ACCENT = "people/Jos" + E + ".md"
BOTH = "people/Zo" + E + " M" + U + "ller.md"
RAW_ACCENT = "raw/caf" + E + ".md"
RAW_SPACE = "raw/old notes.md"
OLD_DRAFT = "people/Old N" + A + "me.md"
NEW_DRAFT = "people/New N" + A + "me.md"
OLD_SIGNED = "people/Signed " + U + "ber.md"
NEW_SIGNED = "people/Moved " + U + "ber.md"
STEP = "people/Step " + E + ".md"
UNTRACKED = "people/Brand N" + E + "w.md"
STAGED = "people/Staged P" + A + "ge.md"

with tempfile.TemporaryDirectory() as tmp:
    d = pathlib.Path(tmp)
    git(d, "init", "-q")
    write(d, "outcomes.md", b"| L-1 | a lesson | 2026-01-01 | parked | | | none |\n")
    for rel in (PLAIN, SPACE, ACCENT, BOTH, OLD_DRAFT, STEP):
        write(d, rel, page("draft"))
    write(d, OLD_SIGNED, page("signed"))
    write(d, RAW_ACCENT, b"a transcript\n")
    write(d, RAW_SPACE, b"older notes\n")
    git(d, "add", "-A")
    git(d, "commit", "-q", "-m", "start")

    # The control: nothing changed, nothing refused. Every refusal below is the change's.
    code, out = audit(d)
    expect(code == 0 and ", 0 failures" in out, "an untouched repo with awkward names passes the audit", out)

    for rel in (PLAIN, SPACE, ACCENT, BOTH):
        write(d, rel, page("signed"))
    write(d, STEP, page("interviewed"))
    write(d, RAW_ACCENT, b"a transcript, edited\n")
    write(d, RAW_SPACE, b"older notes, edited\n")
    write(d, UNTRACKED, page("signed"))
    write(d, STAGED, page("signed"))
    git(d, "add", STAGED)
    git(d, "mv", OLD_DRAFT, NEW_DRAFT)
    write(d, NEW_DRAFT, page("signed"))
    git(d, "mv", OLD_SIGNED, NEW_SIGNED)

    code, out = audit(d)
    lines = [l for l in out.splitlines() if l.startswith(("FAIL", "warn"))]

    def refused(rel, needle):
        return any(l.startswith("FAIL") and rel in l and needle in l for l in lines)

    expect(code != 0, "the audit fails", out)
    expect(refused(PLAIN, "-> signed"), "a plain name flipped to signed is refused", out)
    expect(refused(SPACE, "-> signed"), "a name with a space flipped to signed is refused", out)
    expect(refused(ACCENT, "-> signed"), "a name with an accent flipped to signed is refused", out)
    expect(refused(BOTH, "-> signed"), "a name with both flipped to signed is refused", out)
    expect(refused(RAW_ACCENT, "immutable"), "an edit to a raw file with an accented name is refused", out)
    expect(refused(RAW_SPACE, "immutable"), "an edit to a raw file with a space in its name is refused", out)
    expect(refused(UNTRACKED, "arrives with status: signed"),
           "a new untracked page with an accented name that arrives signed is refused", out)
    expect(refused(STAGED, "arrives with status: signed"),
           "a new staged page with an accented name that arrives signed is refused", out)
    expect(refused(NEW_DRAFT, "arrives with status: signed"),
           "a draft renamed and flipped to signed is refused under its new name", out)
    expect(not any(NEW_SIGNED in l for l in lines),
           "a page that was already signed may be renamed, accent and all, without a refusal", out)
    expect(any(l.startswith("warn") and STEP in l and "draft -> interviewed" in l for l in lines)
           and not any(l.startswith("FAIL") and STEP in l for l in lines),
           "a legal status change on an accented name is a warning, not a refusal", out)

# --- older gaps in the same audit -----------------------------------------------------
with tempfile.TemporaryDirectory() as tmp:
    d = pathlib.Path(tmp)
    git(d, "init", "-q")
    write(d, "outcomes.md", b"| L-1 | a lesson | 2026-01-01 | parked | | | none |\n")
    write(d, "people/p.md", page("draft"))
    write(d, "people/Zx.md", page("draft"))
    write(d, "people/[Z]x.md", page("draft"))
    write(d, "notes/bare.md", b"# A page with no frontmatter yet\n")
    write(d, "docs/readme.md", b"# Docs\n")
    git(d, "add", "-A")
    git(d, "commit", "-q", "-m", "start")
    code, out = audit(d)
    expect(code == 0 and ", 0 failures" in out, "the second repo passes the audit untouched", out)

    def failed(out, rel, needle):
        return any(l.startswith("FAIL") and rel in l and needle in l for l in out.splitlines())

    # Colour codes in the diff used to hide the status lines from the audit.
    write(d, "people/p.md", page("signed"))
    git(d, "config", "color.ui", "always")
    git(d, "config", "color.diff", "always")
    code, out = audit(d)
    expect(code != 0 and failed(out, "people/p.md", "draft -> signed"),
           "a flip to signed is refused when git is set to colour its output", out)
    git(d, "config", "--unset", "color.ui")
    git(d, "config", "--unset", "color.diff")

    # A page git is told to treat as binary used to produce no status lines at all.
    write(d, ".gitattributes", b"*.md -diff\n")
    code, out = audit(d)
    expect(code != 0 and failed(out, "people/p.md", "draft -> signed"),
           "a flip to signed is refused when git is told the page is binary", out)
    (d / ".gitattributes").unlink()
    write(d, "people/p.md", page("draft"))

    # A name with brackets is a pattern to git: it used to pull another page into its
    # diff, and the legal change on that one was reported in place of the signed flip.
    write(d, "people/Zx.md", page("interviewed"))
    write(d, "people/[Z]x.md", page("signed"))
    code, out = audit(d)
    expect(code != 0 and failed(out, "people/[Z]x.md", "draft -> signed"),
           "a flip to signed on a name git reads as a pattern is refused", out)
    expect(not failed(out, "people/Zx.md", "signed"),
           "and the page beside it is not blamed for it", out)
    write(d, "people/Zx.md", page("draft"))
    write(d, "people/[Z]x.md", page("draft"))

    # A tracked page with no status line, then given one that says signed.
    write(d, "notes/bare.md", b"---\ntype: person\nstatus: signed\n---\n\n# Now with frontmatter\n")
    code, out = audit(d)
    expect(code != 0 and failed(out, "notes/bare.md", "no status -> signed"),
           "a page that had no status and gains status: signed is refused", out)

    # A folder name where the ref belongs used to limit the audit to that folder and pass.
    code, out = audit(d, ref="docs")
    expect(code != 0 and "cannot diff against 'docs'" in out,
           "a folder name given as the ref is refused, not read as a path", out)

if fails:
    print(f"\nDIFF AUDIT NAMES TEST FAILED ({len(fails)} of {cases} cases)")
    sys.exit(1)
print(f"\nDIFF AUDIT NAMES TEST OK ({cases} cases)")
