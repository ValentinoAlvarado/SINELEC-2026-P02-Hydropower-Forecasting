"""Fail if local credential files or non-placeholder COES/Jupyter secrets are tracked by Git."""
from __future__ import annotations
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN_NAMES = {"cookie.txt", "cookies.txt", ".env"}
SECRET_ASSIGNMENT = re.compile(r"(?im)^\s*(?:COES_COOKIE|COES_PORTAL_COOKIE|JUPYTER_TOKEN)\s*=\s*([^\s#]+)")
SAFE_PLACEHOLDERS = {"replace-with-a-long-random-token", "replace-me", "changeme"}

def main() -> int:
    output = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
    tracked = [Path(item.decode("utf-8")) for item in output.split(b"\0") if item]
    failures: list[str] = []
    for relative in tracked:
        if relative.name.lower() in FORBIDDEN_NAMES or relative.name.lower().endswith(".cookie"):
            failures.append(f"credential-like tracked path: {relative.as_posix()}")
        path = ROOT / relative
        if not path.is_file():
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for match in SECRET_ASSIGNMENT.finditer(content):
            value = match.group(1).strip("\"'")
            if value and value.lower() not in SAFE_PLACEHOLDERS:
                failures.append(f"non-placeholder credential assignment in {relative.as_posix()}")
                break
    if failures:
        for failure in failures:
            print(f"FAIL {failure}")
        return 1
    print(f"Credential audit PASS: {len(tracked)} tracked paths; no cookie files or credential values.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
