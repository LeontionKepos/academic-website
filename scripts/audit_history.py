"""Read-only heuristic audit of tracked file contents across reachable Git history.

Never print the matched value. Commit-author metadata and PDF/image contents
are outside this text audit. A pass is not proof that no secrets exist.
"""
import collections
import json
import re
import subprocess
import sys
from pathlib import PurePosixPath

def git(*args):
    return subprocess.check_output(["git", *args])

patterns = {
    "private_key": re.compile(rb"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"),
    "github_token": re.compile(rb"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{50,})\b"),
    "aws_key": re.compile(rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "google_key": re.compile(rb"\bAIza[A-Za-z0-9_-]{35}\b"),
    "slack_token": re.compile(rb"\bxox[baprs]-[A-Za-z0-9-]{15,}\b"),
    "jwt": re.compile(rb"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{12,}\b"),
    "literal_credential": re.compile(rb"""(?im)^[ \t]*["']?(?:password|passwd|api[_-]?key|client[_-]?secret|access[_-]?token|tina[_-]?token|token|secret)["']?[ \t]*[:=][ \t]*["'][^"'\r\n]{8,}["']"""),
}
email_pattern = re.compile(rb"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
private_fields = {"passport", "passport_number", "national_id", "identity_number",
                  "phone", "telephone", "mobile", "home_address", "street_address",
                  "date_of_birth", "birth_date", "bank_account", "tax_id",
                  "cedula", "dni", "rut", "nit", "telefono", "domicilio",
                  "fecha_de_nacimiento"}

def private_keys(obj):
    if isinstance(obj, dict):
        for key, val in obj.items():
            if key.lower() in private_fields and val:
                yield key.lower()
            yield from private_keys(val)
    elif isinstance(obj, list):
        for val in obj:
            yield from private_keys(val)

def main():
    commits = git("rev-list", "--all").decode().splitlines()
    blobs = collections.defaultdict(set)
    for commit in commits:
        for entry in git("ls-tree", "-rz", commit).split(b"\0"):
            if not entry:
                continue
            meta, path = entry.split(b"\t", 1)
            mode, kind, sha = meta.decode().split()
            if kind == "blob":
                blobs[sha].add(path.decode("utf-8", errors="replace"))
    findings = collections.defaultdict(set)
    email_files = set()
    skipped = set()
    for sha, paths in blobs.items():
        for path in paths:
            name = PurePosixPath(path).name.lower()
            if (name == ".env" or (name.startswith(".env.") and name not in {".env.example", ".env.sample"})
                or name.endswith((".pem", ".key", ".p12", ".pfx", ".kdbx"))
                or name in {"id_rsa", "id_ed25519", "credentials.json"}):
                findings["sensitive_filename"].add(path)
        data = git("cat-file", "blob", sha)
        if b"\0" in data or len(data) > 2_000_000:
            skipped.update(paths)
            continue
        for label, pattern in patterns.items():
            if pattern.search(data):
                findings[label].update(paths)
        if email_pattern.search(data):
            email_files.update(paths)
        if any(p.endswith(".json") and (p.startswith("src/data/") or p == "content/site.json") for p in paths):
            try:
                obj = json.loads(data)
            except (UnicodeError, ValueError):
                findings["unreadable_data_json"].update(paths)
            else:
                if list(private_keys(obj)):
                    findings["private_data_fields"].update(paths)
    print(f"Reachable commits: {len(commits)}; unique blobs: {len(blobs)}")
    print(f"Potential credential/private-field finding categories: {len(findings)}")
    for label, paths in sorted(findings.items()):
        print(f"{label}: {len(paths)} path(s)")
        for path in sorted(paths):
            print(f"  {path}")
    print(f"Paths containing email-like text (review separately): {len(email_files)}")
    for path in sorted(email_files):
        print(f"  {path}")
    print(f"Binary or oversized paths not text-scanned: {len(skipped)}")
    for path in sorted(skipped):
        print(f"  {path}")
    return int(bool(findings))

if __name__ == "__main__":
    sys.exit(main())
