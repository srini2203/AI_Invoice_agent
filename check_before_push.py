"""Pre-push safety check: fails loudly if secrets, .env, or .db files are tracked or staged."""

import os
import re
import subprocess
import sys

SECRET_PATTERN = re.compile(r"AIza[0-9A-Za-z_-]{20,}|AQ\.Ab[0-9A-Za-z_-]{20,}")


def _git_lines(args: list[str]) -> list[str]:
    out = subprocess.check_output(["git"] + args, text=True, stderr=subprocess.STDOUT)
    return [line.strip() for line in out.splitlines() if line.strip()]


def main() -> int:
    try:
        tracked = _git_lines(["ls-files"])
        staged = _git_lines(["diff", "--cached", "--name-only"])
    except subprocess.CalledProcessError as exc:
        print(f"ERROR: git command failed: {exc.output}", file=sys.stderr)
        return 1

    candidates = sorted(set(tracked + staged))
    failures: list[str] = []

    # Read local .env key value (never printed) so we can detect accidental copies
    env_key = ""
    if os.path.exists(".env"):
        with open(".env", "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                if line.strip().startswith("GEMINI_API_KEY="):
                    env_key = line.split("=", 1)[1].strip().strip("\"'")
                    break

    for path in candidates:
        lower = path.lower()
        if os.path.basename(lower) == ".env" or lower.endswith((".db", ".sqlite", ".sqlite3")):
            failures.append(f"Forbidden file tracked/staged: {path}")
            continue

        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()
            if SECRET_PATTERN.search(content) or (env_key and env_key in content):
                failures.append(f"Possible API key found in tracked/staged file: {path}")

    if failures:
        print("PRE-PUSH CHECK FAILED:", file=sys.stderr)
        for msg in failures:
            print(f"  - {msg}", file=sys.stderr)
        return 1

    print(f"OK: {len(candidates)} tracked/staged file(s) checked; no .env, .db, or API keys found.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
