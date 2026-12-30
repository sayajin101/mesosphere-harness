# Changelog

## Unreleased

- Fixed: `harness/verify.py --diff` missed any file whose name holds a space or a character outside plain ASCII. Such a page could be moved to `status: signed`, or a file under `raw/` edited, and the audit passed. File names now arrive from git unquoted and whole. Four more gaps in the same audit are closed: git set to colour its output, or told a page is binary, hid the status change; a file name holding `[`, `*` or `?` was read as a pattern; a page with no status line could gain `status: signed`; and a folder name passed as the ref limited the audit to that folder. A git call that fails now fails the audit instead of reading as nothing changed. Still open: run it from the vault root, since from a subfolder it misses changes outside that folder, and names are matched by exact case. If your vault has pages with names like that, run `python3 harness/verify.py --diff <ref>` again against a ref you trust. New test: `harness/tests/test_diff_audit_names.py`.

- Vault linter: `harness/verify.py` now fails on a hidden character (zero width characters, direction overrides, tag characters, stray variation selectors, control characters), in notes and in the code and config beside them, and names the file, line, column and code point. These are how an instruction is hidden in text that looks clean in a review. Emoji stay legal. Known cost: text in a script that needs these characters to be written correctly (Persian, Hindi, some Hebrew, Arabic and CJK) will fail; a file that is not UTF-8 fails as unchecked; and a hidden character in `raw/` fails with advice to clean it before its first commit. If your vault already carries one, the linter will name it the first time you run it after updating.
- Vault linter: `harness/verify.py` now reads the `Verified: YYYY-MM-DD` line in each adapter's `CAPABILITIES.md` and warns when it is more than 60 days old or missing. A date it cannot read fails. A warning does not fail the vault. The shipped Claude Code file has no such line, on purpose: it was verified when this template was extracted, not on your machine, so the linter asks you to verify it and add the line. The other four shipped files are dated 2026-10-27 and will warn too.
- New test, `harness/tests/test_repo_hygiene.py`: fails when a file this repo ships carries a personal path such as a home folder with a real account name, or a hidden character. It leans toward reporting, so a web path or a made up account can be flagged; reword the line or use a stand in. In a private vault it skips the repo scan and says so.
- `harness/ledger.py` and two tests now write their line separator and fixture path as escapes, so the files pass the checks above. No behaviour change.

- Claude Code session start hook: the vault load now fits under the engine's 10,000 character cap on hook context. Before, the session received a 2,000 character preview and nothing else. The hook injects SOUL and IDENTITY in full plus the new short contract (`harness/CONTRACT-CORE.md`), and warns the model and the user when a load is still over the cap. If you changed your contract, change your copy of the short one to match.

## 0.1.0, first public release

- Task ledger: request split into asks, each mapped to a frozen, hash-checked gate that must fail first; a stop hook and a lock guard enforce it (`harness/ledger.py`, `harness/LEDGER.md`).
- Contract template, engineering rules and autonomy ladder (`harness/CONTRACT.md`, `harness/ENGINEERING.md`, `harness/MATURITY.md`).
- Adapters for Claude Code, Codex CLI, Cursor, Antigravity CLI and Gemini CLI, plus an adapter template.
- Weekly review job for macOS and Windows, with self tests, and an ongoing history mining step.
- Vault template and linter (`vault-template/`, `harness/verify.py`).
- Eval template with blind runner and scorer (`eval-template/`).
- `BOOTSTRAP.md`, the prompt that builds a harness for its owner.
- Licensed under PolyForm Shield 1.0.0: free to use and change, not to compete with.
