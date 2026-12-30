#!/usr/bin/env python3
"""Nothing personal and nothing hidden ships in the public repo.

Two leaks are easy to make and easy to miss when a harness built on one person's
machine is published for everyone:

· a personal home path, which names the account it was written on. A path pasted
  from a terminal into a doc, a test or a settings example carries the username.
· a hidden character, which a reviewer cannot see in a diff and a model still reads.
  verify.py refuses these inside a vault; this test applies the same rule to every
  file the repo ships, so a contribution cannot carry one in.

It reads every file git tracks or would add (tracked, plus untracked and not
ignored), and the staged copy of any file whose working copy differs from it, so a
leak is caught before the commit, not after the push.

It leans toward reporting. A URL path or a made up account can be flagged when no
person is behind it; reword the line or use a stand in (~, <you>, $HOME). A leak that
is missed costs more than a line that is reworded.

In a private vault the root is not a public repo: its paths are its owner's own and
verify.py already checks it for hidden characters. There the scan is skipped, and
says so, while the detector's own cases still run.

Every path and hidden character below is assembled from pieces, never typed whole,
so this file passes the scan it runs.

Read-only with respect to the repo: git ls-files, git show, file reads and temp
directories.
"""
import importlib.util, os, pathlib, re, subprocess, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
VERIFY = ROOT / "harness" / "verify.py"

spec = importlib.util.spec_from_file_location("verify_for_hygiene", VERIFY)
verify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify)

# A name that is plainly a stand in or a shared system account, not a person.
# Compared in lower case, after trailing dots and dashes are dropped.
PLACEHOLDERS = {"you", "user", "username", "yourname", "your-name", "yourusername", "your-username",
                "me", "name", "example", "owner", "someone", "public", "shared", "default", "all",
                "alice", "bob", "runner", "linuxbrew"}
# Any separator a path is written with: a slash either way, doubled or escaped, or
# percent encoded inside a URL.
SEP = r"(?:[\\/]|%5C|%2F)"
# The folder that holds accounts, then the account. No anchor on what comes before,
# so a drive letter, a mount (/mnt/c, /c, /cygdrive/c), a network share, a variable,
# a colon separated list and a file URL are all caught by the same rule.
HOME = re.compile(SEP + r"+(?:Users|home)" + SEP + r"+(\w[\w.-]*)", re.I)
# The same path as some tools store it, with every separator turned into a dash.
SLUG = re.compile(r"(?:^|(?<=[\s\"'`=/\\]))(?:[A-Za-z]-)?-(?:Users|home)-([^\W_][\w.]*)")
WEB = re.compile(r"https?://\S+", re.I)
SKIP_DIRS = {".git", ".ledger", "__pycache__", "node_modules"}

fails = []
cases = 0


def expect(cond, label, out=""):
    global cases
    cases += 1
    print(("ok   " if cond else "FAIL ") + label)
    if not cond:
        print("     " + str(out).strip().replace("\n", "\n     ")[-900:])
        fails.append(label)


def personal_paths(text):
    """Return [(line, the path as written)] for every home path naming an account."""
    found = []
    for n, line in enumerate(text.split("\n"), 1):
        line = WEB.sub("", line)  # a web address has /home/ in it for other reasons
        for rx in (HOME, SLUG):
            for m in rx.finditer(line):
                if m.group(1).rstrip(".-").lower() not in PLACEHOLDERS:
                    found.append((n, m.group(0)))
    return found


def git(root, *args):
    """Run git on this folder and nothing else: a GIT_DIR left in the environment by
    a hook would point every call at another repository."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", *args], cwd=root, capture_output=True, timeout=60, env=env)


def shipped_files(root):
    """(files, staged copies, problems, how they were listed).

    A folder that is itself a checkout is listed by git: tracked, plus untracked and
    not ignored. Anything else is walked. A folder inside someone else's checkout is
    walked too, so where a temp directory happens to live changes nothing."""
    problems = []
    if (root / ".git").exists():
        try:
            r = git(root, "ls-files", "-co", "--exclude-standard", "-z")
            if r.returncode == 0:
                files = []
                for n in (x for x in r.stdout.decode("utf-8", errors="replace").split("\0") if x):
                    p = root / n
                    if p.is_dir():
                        problems.append(f"{n}: a folder git lists as one entry (a submodule or a nested "
                                        f"checkout), so nothing in it was checked")
                    elif p.is_file():
                        files.append(p)
                staged = []
                d = git(root, "diff", "--name-only", "-z")
                for n in (x for x in d.stdout.decode("utf-8", errors="replace").split("\0") if x):
                    s = git(root, "show", ":" + n)
                    if s.returncode == 0:
                        staged.append((n + " (staged copy)", s.stdout))
                return files, staged, problems, "git"
            problems.append(f"git could not list this checkout (exit {r.returncode}), so it was walked instead")
        except (OSError, subprocess.TimeoutExpired) as e:
            problems.append(f"git could not be run ({e}), so the folder was walked instead")

    def unlisted(e):
        problems.append(f"{e.filename}: could not be listed ({e.strerror}), so nothing in it was checked")

    out = []
    for base, dirs, files in os.walk(root, onerror=unlisted):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        out += [pathlib.Path(base) / f for f in sorted(files)]
    return out, [], problems, "walk"


def scan_bytes(rel, raw, problems):
    """Check one file's bytes. Returns 'text' or 'binary'."""
    suffix = pathlib.PurePosixPath(rel.split(" (")[0]).suffix.lower()
    name = pathlib.PurePosixPath(rel.split(" (")[0]).name
    textlike = suffix in verify.HIDDEN_TEXT_SUFFIXES or name in verify.HIDDEN_TEXT_NAMES
    if b"\0" in raw:
        if textlike:
            problems.append(f"{rel}: holds NUL bytes, so it is not UTF-8 text (UTF-16, perhaps) "
                            f"and could not be checked. Re-save it as UTF-8")
        return "binary"
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        # Still searched, with the bad bytes replaced: a leak beside one bad byte is a leak.
        problems.append(f"{rel}: not valid UTF-8 (byte {e.start}), so it was only partly checked. "
                        f"Re-save it as UTF-8")
        text = raw.decode("utf-8", errors="replace")
    for line, path in personal_paths(text):
        problems.append(f"{rel}:{line}: personal path {path}. Write it with a stand in "
                        f"such as ~ or <you>, or keep it in an untracked local file")
    for line, col, cp, kind in verify.hidden_characters(text)[:5]:
        problems.append(f"{rel}:{line}:{col}: hidden character U+{cp:04X} ({kind})")
    return "text"


def scan(root):
    """Return (problems, files read as text, files skipped as binary, how listed)."""
    files, staged, problems, how = shipped_files(root)
    read = binary = 0
    for p in files:
        rel = p.relative_to(root).as_posix()
        shown = rel.encode("ascii", "backslashreplace").decode("ascii")
        for _line, path in personal_paths(rel):
            problems.append(f"{shown}: personal path {path} in the file's own name")
        for _line, _col, cp, kind in verify.hidden_characters(rel)[:1]:
            problems.append(f"{shown}: hidden character U+{cp:04X} ({kind}) in the file's own name")
        try:
            raw = p.read_bytes()
        except OSError as e:
            problems.append(f"{shown}: could not be read ({e}), so it was not checked")
            continue
        if scan_bytes(shown, raw, problems) == "text":
            read += 1
        else:
            binary += 1
    for rel, raw in staged:
        scan_bytes(rel.encode("ascii", "backslashreplace").decode("ascii"), raw, problems)
    return problems, read, binary, how


# --- the detector, on strings built from pieces -------------------------------------
U, H, S, B = "Users", "home", "/", "\\"
ACCT = "j" + "smith"
LEAKS = (
    (S + U + S + ACCT + "/Projects/x", "a macOS home"),
    (S + H + S + ACCT + "/.config", "a Linux home"),
    ("C:" + B + U + B + ACCT + B + "Projects", "a Windows home"),
    ("c:" + S + U + S + ACCT + "/Projects", "a Windows home written with forward slashes"),
    ("D:" + B + B + U + B + B + ACCT + B + B + "x", "a Windows home with escaped backslashes"),
    ('"cwd": "' + S + U + S + ACCT + '"', "a home inside a JSON string"),
    ("cd " + S + H + S + "a.b-c_9" + " && ls", "an account name with dots and dashes"),
    ("/mnt/c" + S + U + S + ACCT, "a Windows home seen from WSL"),
    ("/c" + S + U + S + ACCT + "/x", "a Windows home seen from Git Bash"),
    ("/cygdrive/c" + S + U + S + ACCT, "a Windows home seen from Cygwin"),
    (B + B + "host" + B + U + B + ACCT, "a network share"),
    (B + B + "wsl$" + B + "Ubuntu" + B + H + B + ACCT, "a WSL share"),
    ("PATH=/usr/bin:" + S + H + S + ACCT + "/bin", "a home after a colon in a list"),
    ("file://" + S + H + S + ACCT + "/x", "a file URL"),
    ("C:%5C" + U + "%5C" + ACCT, "a percent encoded Windows home"),
    ("%2F" + U + "%2F" + ACCT, "a percent encoded macOS home"),
    (B + S + U + B + S + ACCT, "a home with JSON escaped slashes"),
    (S + U + S + chr(0xC1) + "lvaro", "an account that starts with an accented letter"),
    (S + H + S + "_svc", "an account that starts with an underscore"),
    (S + "users" + S + ACCT, "a lower case users folder"),
    (S + U + S + S + ACCT, "a doubled separator"),
    (B + U + B + ACCT, "a Windows home with no drive letter"),
    ("-I" + S + H + S + ACCT + "/include", "a home straight after a compiler flag"),
    ("$ROOT" + S + H + S + ACCT, "a home after a variable"),
    ("/var" + S + H + S + ACCT, "a home under /var"),
    ("/Volumes/Mac" + S + U + S + ACCT, "a home on a mounted volume"),
    ("~/.claude/projects/-" + U + "-" + ACCT + "-Projects-x", "a path stored as a dashed slug"),
    ('"C--' + U + "-" + ACCT + '-Projects"', "a Windows path stored as a dashed slug"),
)
for text, name in LEAKS:
    got = personal_paths("first line\n" + text + "\n")
    expect(len(got) >= 1 and got[0][0] == 2, f"finds {name}, on its line", got)

CLEAN = (
    ("~/Projects/x and $HOME/.config and %USERPROFILE%" + B + "x", "tilde and variable forms"),
    (S + U + S + "<you>/vault and C:" + B + U + B + "<name>" + B + "vault", "angle bracket stand ins"),
    (S + U + S + "you/vault, " + S + H + S + "user/x, C:" + B + U + B + "YourName" + B + "x", "stand in names"),
    ("Put it in " + S + U + S + "you.", "a stand in that ends a sentence"),
    ("https://example.com" + S + H + S + "page and http://x.test" + S + U + S + "list", "a web address"),
    ("the " + U + " table and the " + H + " page", "the bare words"),
    (S + U + S + " " + S + H + S, "a home root with no account"),
    (S + H + S + "runner/work and " + S + H + S + "linuxbrew and C:" + B + U + B + "All " + U, "shared system accounts"),
    ("pass --" + H + "-dir and --" + U.lower() + "-file", "command line flags that hold the words"),
)
for text, name in CLEAN:
    expect(personal_paths(text) == [], f"leaves {name} alone", personal_paths(text))

# --- the scan, on a throwaway folder --------------------------------------------------
with tempfile.TemporaryDirectory() as tmp:
    d = pathlib.Path(tmp)
    (d / "docs").mkdir()
    (d / "docs" / "clean.md").write_bytes(b"# Fine\n\nRun it from ~/vault.\n")
    (d / "image.bin").write_bytes(b"\x89PNG\x00\x00binary\x00")
    problems, read, binary, how = scan(d)
    expect(problems == [] and read == 1 and binary == 1 and how == "walk",
           "a clean folder passes, and binary files are counted, not read", (problems, read, binary, how))

    (d / "docs" / "leak.md").write_bytes(("# Setup\n\ncd " + S + U + S + ACCT + "/vault\n").encode())
    problems, _, _, _ = scan(d)
    expect(len(problems) == 1 and problems[0].startswith("docs/leak.md:3: personal path"),
           "a doc carrying a home path fails, named with its line", problems)
    (d / "docs" / "leak.md").unlink()

    (d / "hook.py").write_bytes(("x = 1" + chr(0x200B) + "\n").encode("utf-8"))
    problems, _, _, _ = scan(d)
    expect(len(problems) == 1 and problems[0].startswith("hook.py:1:6: hidden character U+200B"),
           "a script carrying a hidden character fails, named with line and column", problems)
    (d / "hook.py").unlink()

    # A text file that cannot be read as text was not checked, and that is a failure.
    (d / "old.md").write_bytes(b"caf\xe9 at " + (S + H + S + ACCT).encode() + b"\n")
    problems, _, _, _ = scan(d)
    expect(any("not valid UTF-8" in p for p in problems) and any("personal path" in p for p in problems),
           "a file with a bad byte fails, and its path is still found", problems)
    (d / "old.md").unlink()
    (d / "wide.md").write_bytes(("see " + S + H + S + ACCT + "\n").encode("utf-16"))
    problems, _, _, _ = scan(d)
    expect(len(problems) == 1 and "wide.md" in problems[0] and "could not be checked" in problems[0],
           "a UTF-16 doc fails as unchecked rather than passing as binary", problems)
    (d / "wide.md").unlink()

    (d / "__pycache__").mkdir()
    (d / "__pycache__" / "x.txt").write_bytes((S + U + S + ACCT).encode())
    problems, _, _, _ = scan(d)
    expect(problems == [], "build leftovers outside what ships are not scanned", problems)

    (d / (ACCT + "-notes" + chr(0x200B) + ".md")).write_bytes(b"# Fine\n")
    problems, _, _, _ = scan(d)
    expect(len(problems) == 1 and "in the file's own name" in problems[0],
           "a hidden character in a file name fails", problems)

# A git checkout is listed by git: an ignored file is not shipped, an untracked one is.
with tempfile.TemporaryDirectory() as tmp:
    d = pathlib.Path(tmp)
    if git(d, "init", "-q").returncode == 0:
        (d / ".gitignore").write_bytes(b"local.json\n")
        (d / "local.json").write_bytes(('{"dir": "' + S + U + S + ACCT + '"}').encode())
        (d / "new note.md").write_bytes(b"# New\n")
        problems, read, _, how = scan(d)
        expect(how == "git" and problems == [] and read == 2,
               "in a checkout an ignored local file is not scanned", (how, problems, read))
        (d / "new note.md").write_bytes(("see " + S + H + S + ACCT + "\n").encode())
        problems, _, _, _ = scan(d)
        expect(len(problems) == 1 and problems[0].startswith("new note.md:1:"),
               "in a checkout an untracked file that would be added is scanned", problems)
        # Staged with the leak, then cleaned only in the working copy: the commit would carry it.
        git(d, "add", "new note.md")
        (d / "new note.md").write_bytes(b"# Cleaned\n")
        problems, _, _, _ = scan(d)
        expect(len(problems) == 1 and problems[0].startswith("new note.md (staged copy):1:"),
               "a leak that is staged but cleaned in the working copy is still found", problems)
        # A folder inside this checkout is walked on its own, whatever git says about the parent.
        (d / "sub").mkdir()
        (d / "sub" / "a.md").write_bytes(b"# A\n")
        problems, read, _, how = scan(d / "sub")
        expect(how == "walk" and problems == [] and read == 1,
               "a folder inside someone else's checkout is walked, not listed by the parent", (how, problems))
    else:
        print("note git init failed here, so the four checkout cases did not run")

# --- the repo itself -----------------------------------------------------------------
if (ROOT / "SOUL.md").is_file():
    print("SKIPPED the repo scan: this root is a private vault, where the owner's own paths "
          "belong and verify.py checks hidden characters. The detector cases above still ran.")
else:
    problems, read, binary, how = scan(ROOT)
    expect(read > 0, f"the repo scan read {read} text files (listed by {how}, {binary} binary skipped)",
           "no file was read, so nothing was checked")
    expect(problems == [], "no shipped file carries a personal path or a hidden character",
           "\n".join(problems[:40]))

if fails:
    print(f"\nREPO HYGIENE TEST FAILED ({len(fails)} of {cases} cases)")
    sys.exit(1)
print(f"\nREPO HYGIENE TEST OK ({cases} cases)")
