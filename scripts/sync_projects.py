"""Refresh the public project table with Python 3 and gh.

Run without arguments to preview. Use --write to update profile/README.md
on main. For a new project, optionally pass --add SLUG TITLE DESCRIPTION.
The rendered table holds the curated titles and descriptions on later runs.
"""

import argparse
import base64
import difflib
import json
import re
import subprocess
from urllib.parse import quote

ORG = "deepsearchapp"
BASE = f"https://github.com/{ORG}/"
FILE = f"repos/{ORG}/.github/contents/profile/README.md"
HEADER = "## Open-source projects"
COLUMNS = "| Project | What you can do | Latest release |\n| --- | --- | --- |"
SLUG = r"[a-zA-Z0-9_.-]+"
ROW = re.compile(
    r"\| (\[[^\n|]+?\]\(" + re.escape(BASE) + r"(" + SLUG + r")\) \| [^|]+)"
    r"(?: \| \[[^|]+\]\([^)]+\))? \|"
)


def api(path, payload=None, pages=False):
    args = ["gh", "api", "--hostname", "github.com", path]
    if pages:
        args += ["--paginate", "--slurp"]
    if payload is not None:
        args += ["--method", "PUT", "--input", "-"]
    raw = subprocess.check_output(args, input=json.dumps(payload).encode() if payload else None)
    result = json.loads(raw)
    return [item for page in result for item in page] if pages else result


def catalog():
    repos = api(f"orgs/{ORG}/repos?type=public&per_page=100", pages=True)
    for repo in repos:
        name = repo["name"]
        if (repo["visibility"] != "public" or repo["private"] or name == ".github"
                or repo["owner"]["login"].lower() != ORG or not re.fullmatch(SLUG, name)):
            continue
        releases = api(f"repos/{ORG}/{name}/releases?per_page=100", pages=True)
        published = [r for r in releases if not r["draft"] and r["published_at"]]
        if published:
            last = max(published, key=lambda r: (r["published_at"], r["id"]))
            yield name, repo.get("description"), last


def plain(text):
    # Treat repository metadata as text, never as Markdown or HTML.
    clean = " ".join(text.split())
    return re.sub(r"[\\|<>&\[\]`*_~@!]", lambda m: f"&#{ord(m[0])};", clean)


def render(source, entries, additions):
    if source.count(HEADER + "\n") != 1:
        raise ValueError("Expected exactly one project section")
    start = source.index(HEADER + "\n") + len(HEADER) + 2
    end = source.index("\n\n", start)
    lines = source[start:end].splitlines()
    if lines[:2] not in (COLUMNS.splitlines(), ["| Project | What you can do |", "| --- | --- |"]):
        raise ValueError("Unexpected project table header")
    existing = {}
    for line in lines[2:]:
        match = ROW.fullmatch(line)
        if not match or match[2] in existing:
            raise ValueError("Unexpected or duplicate project row")
        existing[match[2]] = match[1]

    rows = {}
    for slug, description, release in entries:
        if slug in rows:
            raise ValueError("Duplicate repository in catalog")
        if slug in existing:
            copy = existing[slug]
        else:
            title, summary = additions.get(slug, (slug, description))
            if not title or not summary or not title.strip() or not summary.strip():
                raise ValueError(f"Supply --add for {slug}")
            copy = f"[{plain(title)}]({BASE}{slug}) | {plain(summary)}"
        tag = release["tag_name"]
        url = BASE + slug + "/releases/tag/" + quote(tag, safe="")
        label = plain(tag) + (" (pre-release)" if release["prerelease"] else "")
        rows[slug] = (release["published_at"], f"| {copy} | [{label}]({url}) |")
    if not rows or (set(existing) | set(additions)) - set(rows):
        raise ValueError("Missing public release. Refusing to drop a project or add an unpublished one.")
    ordered = sorted(rows, key=lambda slug: (rows[slug][0], slug), reverse=True)
    table = "\n".join([COLUMNS] + [rows[slug][1] for slug in ordered])
    return source[:start] + table + source[end:]


def read_profile():
    data = api(FILE + "?ref=main")
    return base64.b64decode(data["content"]).decode(), data["sha"]


def sync(write, additions):
    old, sha = read_profile()
    new = render(old, catalog(), additions)
    if old == new:
        print("Project table is current.")
        return
    print("".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                       "profile/README.md", "profile/README.md")))
    if write:
        # GitHub rejects this write if someone edited the README since our read.
        result = api(FILE, {"branch": "main", "sha": sha,
                            "message": "Refresh public project releases",
                            "content": base64.b64encode(new.encode()).decode()})
        print(result["commit"]["html_url"])
        if read_profile()[0] != new:
            raise RuntimeError("Remote profile differs after write. Check main.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--add", nargs=3, action="append", default=[],
                        metavar=("SLUG", "TITLE", "DESCRIPTION"))
    args = parser.parse_args()
    sync(args.write, {slug: (title, summary) for slug, title, summary in args.add})
