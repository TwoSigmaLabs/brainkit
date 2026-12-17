# Contributing

Bug reports, fixes for Linux, and design feedback are all welcome.

## Before you open an issue

- Search existing issues first.
- For design feedback, name the file and behaviour you are responding to.
- Do not paste brain content, transcripts, tokens, hostnames or personal paths. Redact them.

## Pull requests

Pull requests are welcome. For anything larger than a fix, open an issue first so work is not duplicated.

These rules apply:

- Python is standard library only, 3.11 or newer.
- Hooks must be deterministic and fast, and must never block on missing config. They print one hint and exit cleanly.
- Every behaviour change needs a fixture or a test. Hook changes need a fixture for both the allow and the deny case.
- Nothing personal in the repo: no real names, org names, board ids, hostnames or home paths. Reviewers check for this.
- Run `bash tests/test_install.sh` and `bash tests/test_scripts.sh` (both use a throwaway `HOME`), plus the hook fixtures under `tests/hooks/`.
- Commits should reference an issue.
- By contributing you agree your work is licensed under the MIT license in `LICENSE`.
