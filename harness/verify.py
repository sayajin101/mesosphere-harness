#!/usr/bin/env python3
"""Vault integrity gate. Run from the vault root: python3 harness/verify.py

Checks the invariants in OPERATING.md and the write rules in harness/CONTRACT.md.
Exits non-zero on any failure so agents, hooks and the weekly review job can gate on it.

Optional: --diff <ref> also audits the working tree against a git ref for
changes an agent is never allowed to make (tier 1, raw/, status: fields).
"""
import os, re, sys, subprocess, pathlib, argparse, unicodedata, datetime

VALID_STATUS = {"mined-unverified", "draft", "interviewed", "signed"}
VALID_TYPE = {"heuristic", "taste", "voice", "value", "decision", "person", "skill", "episode"}
TIER2 = ("heuristics", "taste", "voice", "people", "decisions", "skills", "episodic")
PROTECTED = ("SOUL.md", "IDENTITY.md")

fail = []
warn = []
passed = []  # a check that ran and passed: reported, never counted as a warning


def notes():
    for p in sorted(pathlib.Path(".").rglob("*.md")):
        # .ledger holds live task ledgers: machine-local working state, gitignored,
        # carrying raw command output. It is not vault content and must not be linted,
        # or an open ledger fails the vault gate for quoting a tool's own dashes.
        if {".git", ".obsidian", ".ledger"} & set(p.parts):
            continue
        yield p


def frontmatter(lines):
    """Return (start, end) line indices of the YAML block, or None."""
    if not lines or lines[0].strip() != "---":
        return None
    try:
        return 0, lines.index("---", 1)
    except ValueError:
        return None


def sources_block(lines, fm):
    start = next((i for i in range(fm[0] + 1, fm[1]) if re.match(r"^sources:\s*$", lines[i])), None)
    if start is None:
        return []
    out, i = [], start + 1
    while i < fm[1] and re.match(r"^\s+-", lines[i]):
        out.append((i, lines[i]))
        i += 1
    return out


def check_frontmatter_and_sources():
    by_base = {}
    for p in notes():
        by_base.setdefault(p.stem, p)

    for p in notes():
        lines = p.read_text(encoding="utf-8", errors="replace").split("\n")
        fm = frontmatter(lines)
        rel = p.as_posix()  # str() is raw\x.md on Windows, so raw/ tests missed it (round 14)

        if fm is None:
            if rel.startswith(TIER2) or rel in PROTECTED:
                fail.append(f"{rel}: tier 1/2 page has no YAML frontmatter (SCHEMA.md requires it)")
            continue

        head = "\n".join(lines[fm[0] + 1:fm[1]])
        m = re.search(r"^status:\s*(\S+)", head, re.M)
        if not m:
            fail.append(f"{rel}: no status: field")
        elif m.group(1) not in VALID_STATUS:
            fail.append(f"{rel}: status '{m.group(1)}' is not one of {sorted(VALID_STATUS)}")

        m = re.search(r"^type:\s*(\S+)", head, re.M)
        if m and m.group(1) not in VALID_TYPE and "|" not in head.split("type:")[1][:60]:
            fail.append(f"{rel}: type '{m.group(1)}' is not one of {sorted(VALID_TYPE)}")

        for ln, raw in sources_block(lines, fm):
            v = raw.strip()[2:].strip()
            if v.startswith("[["):
                fail.append(f"{rel}:{ln+1}: unquoted wikilink in YAML, parses as a nested list: {v}")
            elif v.startswith('"[['):
                if not v.endswith(']]"'):
                    fail.append(f"{rel}:{ln+1}: malformed wikilink source: {v}")
                else:
                    tgt = v[3:-3]
                    if not pathlib.Path(tgt).exists():
                        fail.append(f"{rel}:{ln+1}: source target does not exist: {tgt}")
            else:
                # An entry may be a bare path, or prose with one or more paths embedded
                # ("episodic/foo.md (the digest committed earlier today)"). Validate every
                # path-like token so a mixed entry is not silently unchecked. Report one
                # line once, however many paths it carries, so a long list stays readable.
                loose = []
                for tok in re.findall(r"[\w./-]+\.md", v):
                    if "*" in tok or "<" in tok:
                        continue
                    if pathlib.Path(tok).exists():
                        loose.append(tok)
                    elif "/" not in tok and tok[:-3] in by_base:
                        # bare filename shorthand that resolves to exactly one note
                        loose.append(f"{tok} (shorthand for {by_base[tok[:-3]]})")
                    else:
                        fail.append(f"{rel}:{ln+1}: source path does not exist: {tok}")
                if loose and not rel.startswith("raw/"):
                    kind = "a plain path, not a wikilink" if len(loose) == 1 and loose[0] == v \
                           else f"{len(loose)} path{'s' if len(loose) > 1 else ''} in prose, not a wikilink"
                    warn.append(f"{rel}:{ln+1}: source is {kind}: {', '.join(loose[:3])}"
                                + (" ..." if len(loose) > 3 else ""))


def strip_code(text):
    """Remove fenced blocks and inline code so documentation examples are not read as content."""
    out, infence = [], False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            infence = not infence
            continue
        out.append("" if infence else re.sub(r"`[^`]*`", "", line))
    return "\n".join(out)


def check_links():
    by_base = {}
    for p in notes():
        by_base.setdefault(p.stem, p)
    for p in notes():
        for raw in re.findall(r"\[\[([^\]|#]+)", strip_code(p.read_text(encoding="utf-8", errors="replace"))):
            raw = raw.strip()
            if "<" in raw or ">" in raw:      # SCHEMA.md placeholders
                continue
            cand = pathlib.Path(raw if raw.endswith(".md") else raw + ".md")
            if not cand.exists() and raw not in by_base:
                warn.append(f"{p}: unresolved wikilink [[{raw}]]")


def check_line_endings():
    """LF only, on disk, whatever wrote the file. .gitattributes normalises on commit,
    but a CRLF working copy still shows as modified with an empty diff and makes every
    commit print a warning. Found 2026-09-29: the ledger engine wrote CRLF on Windows,
    and an old note was rewritten with CRLF by something never identified."""
    for p in notes():
        try:
            p.read_bytes().decode("utf-8")
        except UnicodeDecodeError as e:
            # Reported, not a crash: the other checks read on with a replacement character
            # (round 20 review: one bad byte crashed the whole linter).
            fail.append(f"{p.as_posix()}: not valid UTF-8 (byte {e.start}); re-save it as UTF-8")
        if b"\r\n" in p.read_bytes():
            fail.append(f"{p.as_posix()}: CRLF line endings on disk. The vault is LF only; "
                        f"convert it (the content is unchanged, only the endings)")


def check_dashes():
    for p in notes():
        # raw/ is immutable verbatim evidence (documents, transcripts). Its dashes are the
        # source's, not the vault's prose, and no agent may edit them anyway.
        if p.as_posix().startswith("raw/"):  # as_posix: str() has backslashes on Windows
            continue
        infence = False
        for i, line in enumerate(p.read_text(encoding="utf-8", errors="replace").split("\n"), 1):
            if line.lstrip().startswith("```"):
                infence = not infence
                continue
            if infence or line.strip() == "---":
                continue
            if re.fullmatch(r"[|\s:-]+", line):             # markdown table separator row
                continue
            stripped = re.sub(r"`[^`]*`", "", line)          # ignore inline code
            stripped = re.sub(r"https?://\S+", "", stripped)  # ignore urls
            stripped = re.sub(r"--[a-z][a-z0-9-]*", "", stripped)  # cli long flags are identifiers
            for bad, name in (("\u2014", "em-dash"), ("\u2013", "en-dash"), ("--", "double-hyphen")):
                if bad in stripped:
                    fail.append(f"{p}:{i}: {name} in prose (banned by OPERATING.md)")


# An adapter's CAPABILITIES.md describes an engine as it was on one day, and engines
# change faster than anything else here. So each file states the day it was last
# verified on a line of its own, and that day is read here instead of trusted to be
# recent. A stale or undated file is a warning, not a failure: it says go and look,
# it does not say the vault is broken.
ADAPTERS = "harness/adapters"
ADAPTER_STALE_DAYS = 60
ADAPTER_VERIFIED = re.compile(r"^Verified:[ \t]*(\S+)", re.M)


def check_adapter_dates(today, base=ADAPTERS):
    """Warn when an adapter's capabilities were last verified too long ago to trust.

    The date is the first thing after `Verified:` at the start of a line. A folder
    whose name starts with an underscore is a template, not an adapter. A date that
    is not a real day fails, because a check that cannot read the date has not
    checked it.
    """
    root = pathlib.Path(base)
    if not root.is_dir():
        return  # no adapters beside this vault: nothing to be stale
    for f in sorted(root.glob("*/CAPABILITIES.md")):
        if f.parent.name.startswith("_"):
            continue
        rel = f.as_posix()
        try:
            text = f.read_bytes().decode("utf-8", errors="replace")
        except OSError as e:
            fail.append(f"{rel}: could not be read ({e}), so its verified date was not checked")
            continue
        m = ADAPTER_VERIFIED.search(text)
        if not m:
            warn.append(f"{rel}: no `Verified: YYYY-MM-DD` line, so nobody can tell how old it is. "
                        f"Undated is not the same as fresh: verify it and add the line")
            continue
        stamp = m.group(1).rstrip(",.;")
        try:
            day = datetime.date.fromisoformat(stamp)
        except ValueError:
            fail.append(f"{rel}: its Verified line reads '{stamp}', which is not a date written "
                        f"YYYY-MM-DD, so its age was not checked")
            continue
        age = (today - day).days
        if age < 0:
            warn.append(f"{rel}: verified {day}, which is {-age} days in the future. Check the date")
        elif age > ADAPTER_STALE_DAYS:
            warn.append(f"{rel}: verified {day}, {age} days ago. That is past {ADAPTER_STALE_DAYS} days, "
                        f"and engines change faster than that: verify it again and update the date")
        else:
            passed.append(f"{rel}: verified {day}, {age} days ago")


# Characters a reader cannot see and a model still reads. They are how an instruction
# is hidden inside text that looks clean in an editor, a diff or a review: zero width
# characters between letters, direction overrides that reorder what is shown, tag
# characters that spell words nobody sees, selectors that carry bits. Written as code
# points, never as literals, so this file passes its own check.
HIDDEN_RANGES = (
    (0x00AD, 0x00AD, "soft hyphen"),
    (0x034F, 0x034F, "invisible joiner"),
    (0x061C, 0x061C, "direction mark"),
    (0x115F, 0x1160, "invisible filler"),
    (0x17B4, 0x17B5, "invisible filler"),
    (0x180B, 0x180F, "invisible separator"),
    (0x200B, 0x200D, "zero width character"),
    (0x200E, 0x200F, "direction mark"),
    (0x2028, 0x2029, "line or paragraph separator"),
    (0x202A, 0x202E, "direction override"),
    (0x2060, 0x2065, "zero width character"),
    (0x2066, 0x2069, "direction override"),
    (0x206A, 0x206F, "format control"),
    (0x3164, 0x3164, "invisible filler"),
    (0xFE00, 0xFE0F, "variation selector"),
    (0xFEFF, 0xFEFF, "zero width character"),
    (0xFFA0, 0xFFA0, "invisible filler"),
    (0xFFF0, 0xFFFB, "format control"),
    (0x1BCA0, 0x1BCA3, "format control"),
    (0x1D173, 0x1D17A, "format control"),
    (0xE0000, 0xE007F, "tag character"),
    # The rest of that block is invisible too, assigned or not: about 3,800 values,
    # which is a ready made replacement for the tag characters if left open.
    (0xE0080, 0xE0FFF, "variation selector"),
)
# Suffixes that are always text. A file with one of these that cannot be read as
# UTF-8 is a failure, because it could not be checked; any other file that cannot be
# read as text is taken to be binary and left alone.
HIDDEN_TEXT_SUFFIXES = {".md", ".py", ".sh", ".ps1", ".psm1", ".bat", ".cmd", ".json", ".jsonl",
                        ".yml", ".yaml", ".toml", ".txt", ".template", ".cfg", ".ini", ".js", ".ts",
                        ".html", ".xml", ".plist", ".csv", ".canvas", ".mdc", ".env"}
HIDDEN_TEXT_NAMES = {".gitattributes", ".gitignore"}
HIDDEN_SKIP_DIRS = {".git", ".obsidian", ".ledger", "__pycache__", "node_modules"}
HIDDEN_SHOWN_PER_FILE = 5
# Punctuation and letters that have a picture form and so may take a selector.
SELECTOR_BASES = {0x203C, 0x2049, 0x2139, 0x3030, 0x303D}
# The only flags built from tag characters: England, Scotland, Wales. Spelled out
# rather than allowed by shape, because "a black flag, then any tags" is a channel.
_TAG_FLAGS = tuple(chr(0x1F3F4) + "".join(chr(0xE0000 + ord(c)) for c in region) + chr(0xE007F)
                   for region in ("gbeng", "gbsct", "gbwls"))


def hidden_kind(cp):
    """Name the class of a hidden code point, or None when it is ordinary text."""
    if cp in (0x09, 0x0A, 0x0D):
        return None
    if cp < 0x20 or 0x7F <= cp <= 0x9F:
        return "control character"
    for lo, hi, kind in HIDDEN_RANGES:
        if lo <= cp <= hi:
            return kind
    return None


def _symbol(ch):
    """A character that can have a picture form: a symbol, or anything in the block
    emoji live in. Letters, punctuation and private use characters are not, so a
    selector or a joiner beside them is carrying something rather than drawing it."""
    cp = ord(ch)
    if cp < 0xA9 or cp in (0xFFFD, 0x2800):
        return False
    return (unicodedata.category(ch) in ("So", "Sm") or 0x1F000 <= cp <= 0x1FAFF
            or cp in SELECTOR_BASES)


def hidden_characters(text):
    """Return [(line, column, code point, kind)] for every hidden character in text.

    Four uses are ordinary and stay legal, because banning them would ban emoji, which
    is a taste rule and not a safety one:
    · a byte order mark as the very first character of a file;
    · U+FE0E or U+FE0F straight after a symbol (the selector that picks its text or
      picture form), or inside a keycap;
    · U+200D joining two symbols into one picture (a family, a profession);
    · the tag characters inside the England, Scotland and Wales flags.
    Anything else in the table is reported, wherever it sits: prose, frontmatter, a
    fenced block or code. Hiding it in a code block does not make it visible.

    Known cost: a few scripts need these characters to be written correctly (Persian
    and Hindi use the zero width joiners, Hebrew and Arabic sometimes carry a direction
    mark, some CJK names carry a variation selector). Text in those scripts fails here.
    Columns count characters, so an editor that counts another way can differ.
    """
    allowed = set()
    for flag in _TAG_FLAGS:
        at = text.find(flag)
        while at != -1:
            allowed.update(range(at + 1, at + len(flag)))
            at = text.find(flag, at + 1)
    found, line, col = [], 1, 0
    n = len(text)
    for i, ch in enumerate(text):
        nxt = text[i + 1] if i + 1 < n else ""
        if ch == "\n" or (ch == "\r" and nxt != "\n"):
            line, col = line + 1, 0
            continue
        col += 1
        cp = ord(ch)
        kind = hidden_kind(cp)
        if kind is None or i in allowed:
            continue
        if cp == 0xFEFF and i == 0:
            continue
        prev = text[i - 1] if i else ""
        if cp in (0xFE0E, 0xFE0F) and prev:
            if _symbol(prev):
                continue
            if prev in "0123456789#*" and nxt == "\u20e3":
                continue
        if cp == 0x200D and nxt and _symbol(nxt):
            j = i - 1
            while j >= 0 and (ord(text[j]) == 0xFE0F or 0x1F3FB <= ord(text[j]) <= 0x1F3FF):
                j -= 1
            if j >= 0 and _symbol(text[j]):
                continue
        found.append((line, col, cp, kind))
    return found


def hidden_scan_files(unlisted=None):
    """Every file the check opens: the notes, and whatever sits beside them. A hook or
    a job script is read by a model too, and run by a machine. A folder that cannot be
    listed is handed to `unlisted`, because a folder nobody could open was not checked."""
    for root, dirs, files in os.walk(".", onerror=unlisted):
        dirs[:] = sorted(d for d in dirs if d not in HIDDEN_SKIP_DIRS)
        for name in sorted(files):
            yield pathlib.Path(root) / name


def check_hidden_characters():
    def unlisted(e):
        where = pathlib.Path(e.filename).as_posix() if e.filename else "a folder"
        fail.append(f"{where}: could not be listed ({e.strerror}), so nothing in it was checked "
                    f"for hidden characters")

    for p in hidden_scan_files(unlisted):
        rel = p.as_posix()
        shown = rel.encode("ascii", "backslashreplace").decode("ascii")
        textlike = p.suffix.lower() in HIDDEN_TEXT_SUFFIXES or p.name in HIDDEN_TEXT_NAMES
        for _ln, _col, cp, kind in hidden_characters(rel)[:1]:
            fail.append(f"{shown}: hidden character U+{cp:04X} ({kind}) in the file's own name. Rename it")
        try:
            raw = p.read_bytes()
        except OSError as e:
            # Could not look is not the same fact as looked and found nothing.
            fail.append(f"{shown}: could not be read ({e}), so it was not checked for hidden characters")
            continue
        if b"\0" in raw:
            if textlike:
                fail.append(f"{shown}: holds NUL bytes, so it is not UTF-8 text (UTF-16, perhaps) and "
                            f"was not checked for hidden characters. Re-save it as UTF-8")
            continue  # anything else with a NUL in it is binary
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as e:
            # A note's bad byte is already reported by the line endings check.
            if textlike and p.suffix.lower() != ".md":
                fail.append(f"{shown}: not valid UTF-8 (byte {e.start}), so it was only partly checked "
                            f"for hidden characters. Re-save it as UTF-8")
            text = raw.decode("utf-8", errors="replace")
        hits = hidden_characters(text)
        # raw/ is immutable once committed, so "remove it" is not advice an agent may follow there.
        advice = ("raw/ is immutable once committed: clean a new file before its first commit, and take "
                  "one already committed to the owner" if rel.startswith("raw/")
                  else "A reader cannot see it and a model still reads it; remove it")
        for ln, col, cp, kind in hits[:HIDDEN_SHOWN_PER_FILE]:
            fail.append(f"{shown}:{ln}:{col}: hidden character U+{cp:04X} ({kind}). {advice}")
        if len(hits) > HIDDEN_SHOWN_PER_FILE:
            fail.append(f"{shown}: and {len(hits) - HIDDEN_SHOWN_PER_FILE} more hidden characters "
                        f"in this file ({len(hits)} in all)")


def git_names(*args, check=False):
    """File names from git, exactly as they are on disk.

    Every caller passes -z, which makes git end each name with NUL and leave it
    unquoted. Read as text and split on whitespace, a name holding a space came back
    in two pieces and a name holding anything but plain ASCII came back quoted, so
    neither matched its file and the audit below let the change through.
    """
    r = subprocess.run(["git", *args], capture_output=True, check=check)
    if r.returncode != 0:
        # A git call that failed found nothing because it could not look.
        why = r.stderr.decode("utf-8", errors="replace").strip().splitlines()
        fail.append(f"git {args[0]} failed (exit {r.returncode}), so part of the diff audit could not "
                    f"look: {why[-1] if why else 'no message'}")
        return []
    return [n for n in r.stdout.decode("utf-8", errors="surrogateescape").split("\0") if n]


def check_diff(ref):
    try:
        changed = git_names("diff", "--name-only", "--no-renames", "-z", ref, "--", check=True)
    except subprocess.CalledProcessError:
        fail.append(f"cannot diff against '{ref}'")
        return
    for f in changed:
        if f in PROTECTED:
            fail.append(f"{f}: tier 1 modified. Only the owner edits SOUL.md and IDENTITY.md (contract 3.3)")
        if f.startswith("raw/"):
            fail.append(f"{f}: raw/ is immutable evidence and was modified (contract 3.3)")
    # A new page legitimately introduces a status: line, but never `signed`: an agent's
    # new page that arrives signed skipped the owner as surely as a flipped one (issue 7).
    # For an existing page, only flag a status that CHANGED, which means the same file's
    # diff carries both a removed and an added status line.
    # A page renamed with its status flipped is an add here, and an agent's new page is
    # usually still untracked mid task, which git diff never lists.
    added = set(git_names("diff", "--name-only", "--no-renames", "--diff-filter=A", "-z", ref, "--"))
    added |= set(git_names("ls-files", "--others", "--exclude-standard", "-z"))
    # A page that was already signed may move: git's rename pairing names where from.
    moved = {}
    fields = git_names("diff", "-M", "--name-status", "--diff-filter=R", "-z", ref, "--")
    for i in range(0, len(fields) - 2, 3):  # with -z: the status, the old name, the new name
        if fields[i].startswith("R"):
            moved[fields[i + 2]] = fields[i + 1]
    for f in sorted(set(changed) | added):
        if not f.endswith(".md"):
            continue
        if f in added:
            try:
                page = pathlib.Path(f).read_text(encoding="utf-8", errors="replace")
            except OSError as e:
                # Could not look is not the same fact as looked and found it unsigned.
                fail.append(f"{f}: new page could not be read ({e}), so its status was not checked")
                continue
            front = page.split("\n---", 1)[0] if page.startswith("---") else ""
            was = subprocess.run(["git", "show", f"{ref}:{moved[f]}"], capture_output=True,
                                 encoding="utf-8", errors="replace").stdout if f in moved else ""
            was_signed = re.search(r"^status:\s*signed\b", was.split("\n---", 1)[0], re.M)
            if re.search(r"^status:\s*signed\b", front, re.M) and not was_signed:
                fail.append(f"{f}: new page arrives with status: signed. Only the owner sets signed (SCHEMA.md, contract 3.2)")
            continue
        # The diff is read for its status lines, so nothing in the owner's git settings may
        # reshape it: no colour codes, no outside diff tool, no text filter, and a page git
        # was told to treat as binary is still diffed as text. The name is taken literally,
        # because a name holding [ ] * or ? is otherwise a pattern that matches other pages.
        r = subprocess.run(["git", "--literal-pathspecs", "diff", "--no-renames", "--no-color",
                            "--no-ext-diff", "--no-textconv", "--text", ref, "--", f],
                           capture_output=True, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            fail.append(f"{f}: git could not diff it against '{ref}', so its status was not checked")
            continue
        d = r.stdout
        old = re.findall(r"^-status:\s*(\S+)", d, re.M)
        new = re.findall(r"^\+status:\s*(\S+)", d, re.M)
        if new and old != new:
            # SCHEMA.md reserves only `signed` for the owner, and contract 3.2 permits agent drafts and
            # enrichments on tier 2 provided they never set `signed`. So a move TO signed is a hard
            # failure; any other status change is legal and only worth surfacing for review.
            if "signed" in new:
                fail.append(f"{f}: status changed {old[0] if old else 'no status'} -> signed. Only the owner sets signed (SCHEMA.md, contract 3.2)")
            elif old:
                warn.append(f"{f}: status changed {old[0]} -> {new[0]}; permitted under contract 3.2, confirm it was intended")


# The selftest runs on EVERY verify.py invocation, because a check behind an
# opt-in flag is an instruction to remember to call it, and an instruction is
# read by the same process that decides whether it was followed. That is the form
# contract section 9 exists to replace with a mechanism.
# The mutation test is 92s against the selftest's 14s, so it waits for a flag.
#
# Each machine runs its own OS's suites: zsh on macOS, Windows PowerShell on win32
# (so the Windows wrapper's fixes have a permanent guard too). Anywhere else neither applies and the check says so.
WRAPPER_BASE = "harness/review-job"
WRAPPER_SUITES = {
    "darwin": {"dir": "macos", "default": ("selftest.sh",),
               "full": ("selftest.sh", "mutationtest.sh"),
               "argv": lambda s: ["zsh", str(s)]},
    "win32": {"dir": "windows", "default": ("selftest.ps1",),
              "full": ("selftest.ps1", "mutationtest.ps1"),
              "argv": lambda s: ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(s)]},
}
# The Windows mutation test runs a dozen copies of a selftest that starts seven
# powershell.exe processes at about 6s each, so it takes minutes, not seconds.
WRAPPER_TIMEOUT = {"mutationtest.ps1": 3600}


def check_wrappers(d, full):
    """Run the review job's own test suites as a standing check.

    These live in a ledger's HOLD gates otherwise, and a HOLD gate dies when its
    ledger closes, so the claim "the wrapper tests are green" had no permanent
    home. Found 2026-08-24, when a closed ledger took its regression guards with it.

    Deliberately NOT wired into either wrapper itself: each selftest's end to end
    cases invoke its wrapper, so a self check there would recurse without end.
    """
    spec = WRAPPER_SUITES.get(sys.platform)
    if spec is None:
        warn.append(f"{WRAPPER_BASE}: no wrapper suites for {sys.platform}, so none were run. "
                    f"Not evidence that they pass")
        return
    d = d or f"{WRAPPER_BASE}/{spec['dir']}"
    base = pathlib.Path(d)
    if not base.is_dir():
        fail.append(f"{d}: wrapper directory not found, so the suites were not run. "
                    f"An unreadable suite is not a passing suite")
        return
    for suite in spec["full"] if full else spec["default"]:
        script = base / suite
        if not script.is_file():
            fail.append(f"{script}: wrapper suite missing, so it did not pass. "
                        f"Absent and green are different facts")
            continue
        limit = WRAPPER_TIMEOUT.get(suite, 300)
        try:
            r = subprocess.run(spec["argv"](script), capture_output=True, text=True,
                               timeout=limit, errors="replace")
        except subprocess.TimeoutExpired:
            fail.append(f"{script}: timed out after {limit}s, which is not a pass")
            continue
        except OSError as e:
            fail.append(f"{script}: could not be executed: {e}")
            continue
        if r.returncode != 0:
            last = [l for l in (r.stdout + r.stderr).splitlines() if l.strip()]
            why = last[-1] if last else "no output"
            fail.append(f"{script}: exit {r.returncode}: {why}")
        else:
            passed.append(f"{script}: passed")


OUTCOMES = "episodic/lesson-outcomes.md"
OUTCOME_VALUES = {"added", "rejected", "parked", "waiting"}
PAGE_DIRS = ("heuristics", "taste", "voice", "people", "decisions", "skills")
# Rows decided before the marker convention existed carry no marker on their page,
# so the page side of the check starts on the day the convention began.
MARKER_FROM = ""  # set to a YYYY-MM-DD to exempt rows decided before you adopted markers
MARKER = re.compile(r"Approved by the owner (\d{4}-\d{2}-\d{2})\.")


def check_outcomes(path):
    """The record of what happened to each suggested lesson must agree with the pages.

    Without it every digest re-proposes lessons already decided. An absent or empty
    tracker fails rather than passing, because "no rows read" and "nothing to
    check" print the same zero, and the gate itself once had no zero count guard.
    """
    p = pathlib.Path(path)
    if not p.is_file():
        fail.append(f"{path}: lesson tracker not found, so no outcome was checked. "
                    f"An absent record is not an empty one")
        return
    rows, seen = [], set()
    for ln, line in enumerate(p.read_text(encoding="utf-8", errors="replace").split("\n"), 1):
        if not line.startswith("| L-"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 7:
            fail.append(f"{path}:{ln}: expected 7 columns, found {len(cells)}")
            continue
        lid, _lesson, _raised, outcome, where, decided, _record = cells
        if lid in seen:
            fail.append(f"{path}:{ln}: duplicate id {lid}")
        seen.add(lid)
        if outcome not in OUTCOME_VALUES:
            fail.append(f"{path}:{ln}: outcome '{outcome}' is not one of {sorted(OUTCOME_VALUES)}")
            continue
        page = where.strip("`")
        if outcome == "added":
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", decided):
                fail.append(f"{path}:{ln}: {lid} is added but has no decided date")
                continue
            if not page or not pathlib.Path(page).is_file():
                fail.append(f"{path}:{ln}: {lid} is added to '{page}', which does not exist")
                continue
        rows.append((ln, lid, outcome, page, decided))
    if not rows:
        fail.append(f"{path}: no lesson rows could be read, so no outcome was checked")
        return

    claimed = {}
    for ln, lid, outcome, page, decided in rows:
        if outcome == "added" and decided >= MARKER_FROM:
            claimed.setdefault((page, decided), []).append(lid)
    found = {}
    for d in PAGE_DIRS:
        for f in sorted(pathlib.Path(d).rglob("*.md")):
            for date in MARKER.findall(f.read_text(encoding="utf-8", errors="replace")):
                # as_posix, not str: tracker rows name pages with forward slashes, and str()
                # gives backslashes on Windows, so no key matched there and every row failed.
                found[(f.as_posix(), date)] = found.get((f.as_posix(), date), 0) + 1
    for key, ids in sorted(claimed.items()):
        have = found.get(key, 0)
        if have < len(ids):
            fail.append(f"{key[0]}: tracker says {len(ids)} lessons were added on {key[1]} "
                        f"but the page carries {have} approval markers for that date ({', '.join(ids)})")
    for key, have in sorted(found.items()):
        want = len(claimed.get(key, []))
        if have > want:
            warn.append(f"{key[0]}: {have} approval markers dated {key[1]} but the tracker records "
                        f"{want}, so a lesson landed without a row in {path}")


def main():
    # Notes are UTF-8 on every platform. Read with the Windows code page, a curly quote
    # crashed verify and an em dash slipped past the dash rule as mojibake (round 8).
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--diff", metavar="REF", help="also audit the working tree against a git ref")
    ap.add_argument("--wrappers-full", "--wrappers", action="store_true",
                    help="also run the slow mutation test, not just the selftest")
    ap.add_argument("--no-wrappers", action="store_true",
                    help="skip the wrapper suites entirely; use only when you know why")
    ap.add_argument("--outcomes", metavar="FILE", default=OUTCOMES,
                    help="the lesson tracker to check; overridable so the check can be proven to refuse")
    ap.add_argument("--wrappers-dir", metavar="DIR", default=None,
                    help="where this OS's suites live (default: its review-job directory); "
                         "overridable so the check can be proven to refuse")
    ap.add_argument("--today", metavar="YYYY-MM-DD", default=None,
                    help="the day to measure adapter ages from (default: today); "
                         "overridable so the check can be proven to warn")
    a = ap.parse_args()
    try:
        today = datetime.date.fromisoformat(a.today) if a.today else datetime.date.today()
    except ValueError:
        ap.error(f"--today must be a date written YYYY-MM-DD, not '{a.today}'")

    check_frontmatter_and_sources()
    check_links()
    check_dashes()
    check_line_endings()
    check_hidden_characters()
    check_adapter_dates(today)
    check_outcomes(a.outcomes)
    if a.diff:
        check_diff(a.diff)
    if not a.no_wrappers:
        check_wrappers(a.wrappers_dir, a.wrappers_full)

    n = len(list(notes()))
    for p in passed:
        print(f"ok    {p}")
    for w in warn:
        print(f"warn  {w}")
    for f in fail:
        print(f"FAIL  {f}")
    print(f"\n{n} notes checked, {len(fail)} failures, {len(warn)} warnings")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
