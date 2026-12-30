#!/usr/bin/env python3
"""verify.py refuses characters a reader cannot see and a model still reads.

Zero width characters, direction overrides, tag characters and stray selectors are
how an instruction gets hidden inside text that looks clean in an editor, a diff and
a review. The vault takes in mined and pasted text, so the gate has to catch them
mechanically rather than trust an agent to notice what cannot be seen.

Every hidden character here is built with chr(), never typed, so this file passes
the check it tests.

Read-only with respect to the repo: temp directories and verify.py.
"""
import pathlib, subprocess, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
VERIFY = ROOT / "harness" / "verify.py"

fails = []
cases = 0


def expect(cond, label, out=""):
    global cases
    cases += 1
    print(("ok   " if cond else "FAIL ") + label)
    if not cond:
        print("     " + str(out).strip().replace("\n", "\n     ")[-600:])
        fails.append(label)


def vault(d):
    """A vault small enough to pass every other check, so a failure is the plant's."""
    (d / "notes").mkdir()
    (d / "harness").mkdir()
    (d / "outcomes.md").write_bytes(b"| L-1 | a lesson | 2026-01-01 | parked | | | none |\n")
    (d / "notes" / "clean.md").write_bytes(b"# Clean\n\nNothing hidden here.\n")


def run(d):
    r = subprocess.run([sys.executable, str(VERIFY), "--no-wrappers", "--outcomes", "outcomes.md"],
                       capture_output=True, text=True, timeout=120, cwd=d, encoding="utf-8",
                       errors="replace")
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def plant(rel, text):
    """Run verify.py on a fresh vault holding one extra file."""
    with tempfile.TemporaryDirectory() as tmp:
        d = pathlib.Path(tmp)
        vault(d)
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode("utf-8"))
        return run(d)


# The control: without a plant the small vault passes, so every refusal below is
# caused by the character and by nothing else.
with tempfile.TemporaryDirectory() as tmp:
    d = pathlib.Path(tmp)
    vault(d)
    code, out = run(d)
    expect(code == 0 and ", 0 failures" in out, "a vault with nothing hidden passes", out)

# One sample from every class in the table, each on line 3 at column 4.
SAMPLES = (
    (0x200B, "zero width space"),
    (0x200C, "zero width non joiner"),
    (0x2060, "word joiner"),
    (0x2062, "invisible times"),
    (0xFEFF, "byte order mark in the middle of a file"),
    (0x202E, "right to left override"),
    (0x2066, "direction isolate"),
    (0x200E, "left to right mark"),
    (0x061C, "arabic letter mark"),
    (0xE0041, "tag character"),
    (0xE0100, "supplementary variation selector"),
    (0x00AD, "soft hyphen"),
    (0x034F, "combining grapheme joiner"),
    (0x3164, "hangul filler"),
    (0x115F, "hangul choseong filler"),
    (0xFFA0, "halfwidth hangul filler"),
    (0x180E, "mongolian vowel separator"),
    (0x2028, "line separator"),
    (0x206A, "deprecated format control"),
    (0xFFF9, "interlinear annotation anchor"),
    (0x1D173, "musical format control"),
    (0x1B, "escape control character"),
    (0x08, "backspace control character"),
    (0x85, "next line control character"),
    (0x2065, "unassigned invisible format character"),
    (0xFFF0, "unassigned special"),
    (0x1BCA0, "shorthand format control"),
    (0xE0080, "unassigned invisible in the tag block"),
    (0xE0FFF, "last invisible in the tag block"),
)
for cp, name in SAMPLES:
    code, out = plant("notes/planted.md", "# Note\n\nabc" + chr(cp) + "def\n")
    expect(code != 0 and "notes/planted.md:3:4:" in out and f"U+{cp:04X}" in out,
           f"refuses a {name} and names file, line, column and code point", out)

# A selector or a joiner that is not doing an emoji's job is a carrier, not an emoji.
for text, name in (
    ("a" + chr(0xFE0F) + "b", "variation selector after a plain letter"),
    ("a" + chr(0xFE01) + "b", "an uncommon variation selector"),
    (chr(0x2764) + chr(0xFE0F) + chr(0xFE0F), "second selector in a row"),
    ("a" + chr(0x200D) + "b", "zero width joiner between plain letters"),
    (" " + chr(0xFE0F), "selector after a space"),
    (chr(0x4E2D) + chr(0xFE0F), "selector after a CJK letter"),
    (chr(0xE9) + chr(0xFE0E), "selector after an accented letter"),
    (chr(0x2019) + chr(0xFE0F), "selector after a curly quote"),
    (chr(0xFFFD) + chr(0xFE0F), "selector after the replacement character"),
    (chr(0xF0000) + chr(0x200D) + chr(0xF0001), "joiner between private use characters"),
    (chr(0x1F3F4) + "".join(chr(0xE0000 + ord(c)) for c in "hello") + chr(0xE007F),
     "black flag carrying tag characters that are not a real flag"),
    ("x" + "".join(chr(0xE0000 + ord(c)) for c in "gbeng") + chr(0xE007F), "flag tags with no flag"),
):
    code, out = plant("notes/planted.md", "# Note\n\n" + text + "\n")
    expect(code != 0 and "notes/planted.md:3:" in out and "hidden character" in out,
           f"refuses a {name}", out)

# Ordinary uses stay legal: banning them would ban emoji, which is not this check's job.
for text, name in (
    (chr(0x2764) + chr(0xFE0F), "an emoji with its picture selector"),
    (chr(0x26A0) + chr(0xFE0E), "a symbol with its text selector"),
    ("1" + chr(0xFE0F) + chr(0x20E3), "a keycap"),
    (chr(0x1F469) + chr(0x200D) + chr(0x1F4BB), "two pictographs joined into one"),
    (chr(0x1F44B) + chr(0x1F3FD) + chr(0x200D) + chr(0x1F9B1), "a join after a skin tone"),
    (chr(0x2764) + chr(0xFE0F) + chr(0x200D) + chr(0x1F525), "a join after a selector"),
    (chr(0x1F642) + chr(0x200D) + chr(0x2194) + chr(0xFE0F), "a join onto an arrow"),
    (chr(0x203C) + chr(0xFE0F) + " " + chr(0x2139) + chr(0xFE0F), "punctuation and a letter that have picture forms"),
    (chr(0x1F3F4) + "".join(chr(0xE0000 + ord(c)) for c in "gbeng") + chr(0xE007F)
     + " " + chr(0x1F3F4) + "".join(chr(0xE0000 + ord(c)) for c in "gbsct") + chr(0xE007F),
     "the England and Scotland flags"),
    ("caf" + chr(0xE9) + " na" + chr(0xEF) + "ve " + chr(0x4E2D) + chr(0x6587) + "\ttab", "accents, CJK and a tab"),
):
    code, out = plant("notes/planted.md", "# Note\n\n" + text + "\n")
    expect(code == 0 and "hidden character" not in out, f"allows {name}", out)

code, out = plant("notes/bom.md", chr(0xFEFF) + "# Note\n\nabc\n")
expect(code == 0 and "hidden character" not in out, "allows a byte order mark as the first character", out)

# Where it hides does not matter.
ZW = chr(0x200B)
code, out = plant("notes/planted.md", "# Note\n\n```\nabc" + ZW + "def\n```\n")
expect(code != 0 and "notes/planted.md:4:4:" in out, "refuses one inside a fenced block", out)
code, out = plant("notes/planted.md", "# Note\n\nsee `abc" + ZW + "def` here\n")
expect(code != 0 and "notes/planted.md:3:9:" in out, "refuses one inside inline code", out)
code, out = plant("notes/planted.md", "---\ntype: epi" + ZW + "sode\nstatus: draft\n---\n\n# Note\n")
expect(code != 0 and "notes/planted.md:2:10:" in out, "refuses one inside frontmatter", out)

# Code and config beside the notes are read by a model and run by a machine.
for rel in ("harness/hook.py", "harness/job.sh", "harness/job.ps1", "settings.json", ".gitattributes",
            "harness/run.bat", "harness/page.html", "harness/job.plist", "harness/Makefile", "tool"):
    code, out = plant(rel, "x = 1\ny = " + chr(0x202E) + "2\n")
    expect(code != 0 and f"{rel}:2:5:" in out and "U+202E" in out, f"refuses one in {rel}", out)

# Working state that is not vault content stays out of the scan.
for rel in (".ledger/live.md", ".git/notes.md", ".obsidian/workspace.json"):
    code, out = plant(rel, "abc" + ZW + "def\n")
    expect(code == 0 and "hidden character" not in out, f"does not scan {rel}", out)

# A line ended by a bare carriage return still counts as a line.
code, out = plant("notes/planted.md", "# Note\rabc" + ZW + "def\n")
expect(code != 0 and "notes/planted.md:2:4:" in out, "counts a bare carriage return as a line end", out)

# raw/ is immutable once committed, so the advice there is not "remove it".
code, out = plant("raw/pasted.md", "pasted" + ZW + "text\n")
expect(code != 0 and "raw/pasted.md:1:7:" in out and "immutable" in out and "remove it" not in out,
       "names one in raw/ and says raw/ is immutable instead of telling an agent to edit it", out)

# A hidden character in a file's own name is reported too.
try:
    code, out = plant("notes/na" + ZW + "me.md", "# Fine\n")
    expect(code != 0 and "in the file's own name" in out and "U+200B" in out,
           "refuses one in a file name", out)
except OSError as e:
    print(f"note this filesystem refused the name ({e}), so the file name case did not run")

# A text file that cannot be read as text was not checked, and says so.
with tempfile.TemporaryDirectory() as tmp:
    d = pathlib.Path(tmp)
    vault(d)
    (d / "harness" / "job.ps1").write_bytes(("x = 1" + ZW + "\n").encode("utf-16"))
    code, out = run(d)
    expect(code != 0 and "harness/job.ps1" in out and "NUL bytes" in out and "was not checked" in out,
           "a UTF-16 script fails as unchecked rather than passing as binary", out)
with tempfile.TemporaryDirectory() as tmp:
    d = pathlib.Path(tmp)
    vault(d)
    (d / "harness" / "hook.py").write_bytes(b"x = 'caf\xe9'\n")
    code, out = run(d)
    expect(code != 0 and "harness/hook.py" in out and "not valid UTF-8" in out,
           "a script that is not UTF-8 fails as only partly checked", out)
with tempfile.TemporaryDirectory() as tmp:
    d = pathlib.Path(tmp)
    vault(d)
    (d / "picture.jpg").write_bytes(b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + ZW.encode("utf-8"))
    code, out = run(d)
    expect(code == 0 and "picture.jpg" not in out, "a binary file is left alone", out)

# A file full of them is reported in a few lines, with the count, not a wall.
code, out = plant("notes/planted.md", "# Note\n\n" + ("a" + ZW) * 40 + "\n")
shown = out.count("notes/planted.md:3:")
expect(code != 0 and shown == 5 and "and 35 more hidden characters" in out and "(40 in all)" in out,
       "caps what it prints for one file and gives the full count", out)

# Bytes that are not text do not crash the gate.
with tempfile.TemporaryDirectory() as tmp:
    d = pathlib.Path(tmp)
    vault(d)
    (d / "harness" / "blob.json").write_bytes(b"\xff\xfe\x00\x01 not utf-8 \xc3\x28\n")
    code, out = run(d)
    expect("Traceback" not in out and "failures" in out, "a file that is not valid UTF-8 does not crash it", out)

# The gate's own source carries none, or it would fail every vault it ships to.
src = VERIFY.read_bytes().decode("utf-8")
sys.path.insert(0, str(VERIFY.parent))
import importlib.util
spec = importlib.util.spec_from_file_location("verify_under_test", VERIFY)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
# A folder that cannot be listed was not checked, and says so.
real_walk, mod.fail[:] = mod.os.walk, []


def locked_walk(top, onerror=None, **kw):
    onerror(PermissionError(13, "Permission denied", "./locked"))
    return iter(())


mod.os.walk = locked_walk
try:
    mod.check_hidden_characters()
finally:
    mod.os.walk = real_walk
expect(any("locked" in f and "could not be listed" in f for f in mod.fail),
       "a folder that cannot be listed is a failure, not a silent skip", mod.fail)

expect(mod.hidden_characters(src) == [], "verify.py itself carries no hidden character", mod.hidden_characters(src)[:3])
expect(mod.hidden_characters(pathlib.Path(__file__).read_bytes().decode("utf-8")) == [],
       "this test carries no hidden character")

if fails:
    print(f"\nHIDDEN CHARACTER TEST FAILED ({len(fails)} of {cases} cases)")
    sys.exit(1)
print(f"\nHIDDEN CHARACTER TEST OK ({cases} cases)")
