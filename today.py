"""Render the GitHub profile card (dark_mode.svg, light_mode.svg). Stdlib only."""
import calendar
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
CACHE = HERE / "cache.json"
START = date(2023, 1, 1)  # first full-time job
COLS = 60  # width of the info column, in characters
ART_COLS, ART_ROWS, ART_LINE = 86, 58, 8  # portrait: 7px font, 8px line height
THEMES = {
    "dark_mode.svg": dict(bg="#161b22", fg="#c9d1d9", key="#ffa657", value="#a5d6ff", dim="#8b949e"),
    "light_mode.svg": dict(bg="#f6f8fa", fg="#24292f", key="#953800", value="#0a3069", dim="#57606a"),
}
ZERO = dict.fromkeys(("repos", "contributed", "stars", "followers", "commits", "added", "deleted"), 0)

REPOS = """query($login: String!, $after: String) { user(login: $login) { id followers { totalCount }
  repos: repositories(first: 100, after: $after, ownerAffiliations: [OWNER, COLLABORATOR, ORGANIZATION_MEMBER]) { %s } } }"""
CONTRIBUTED = """query($login: String!, $after: String) { user(login: $login) {
  repos: repositoriesContributedTo(first: 100, after: $after, contributionTypes: [COMMIT]) { %s } } }"""
REPO_FIELDS = """pageInfo { hasNextPage endCursor }
  nodes { nameWithOwner isFork stargazerCount owner { id } defaultBranchRef { target { id oid } } }"""
HISTORY = """query($head: ID!, $me: ID!, $after: String) { node(id: $head) { ... on Commit {
  history(first: 100, after: $after, author: {id: $me}) {
    pageInfo { hasNextPage endCursor } nodes { additions deletions } } } } }"""


def gql(query, **variables):
    """POST one query. Any failure exits non-zero, without printing details that may name a private repo."""
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        json.dumps({"query": query, "variables": variables}).encode(),
        {"Authorization": "bearer " + os.environ["ACCESS_TOKEN"], "User-Agent": "profile-card"},
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as res:
                body = json.load(res)
            if body.get("errors"):
                sys.exit("GraphQL error: " + ", ".join(str(e.get("type", "unknown")) for e in body["errors"]))
            return body["data"]
        except urllib.error.HTTPError as e:
            problem = f"HTTP {e.code}"
            if e.code < 500:
                break
        except (OSError, ValueError) as e:  # network trouble, timeout, truncated JSON
            problem = type(e).__name__
        if attempt < 2:
            time.sleep(5 * (attempt + 1))
    sys.exit(f"GitHub request failed: {problem}")


def pages(query, parent, field, **variables):
    """Yield (parent object, nodes) for every page of parent.field."""
    after = None
    while True:
        obj = gql(query, after=after, **variables)[parent]
        if not obj:
            sys.exit(f"GitHub returned no {parent}")
        yield obj, [n for n in obj[field]["nodes"] if n]
        if not obj[field]["pageInfo"]["hasNextPage"]:
            return
        after = obj[field]["pageInfo"]["endCursor"]


def fetch_stats(login):
    repos = {}
    for user, nodes in pages(REPOS % REPO_FIELDS, "user", "repos", login=login):
        me, followers = user["id"], user["followers"]["totalCount"]
        repos.update((r["nameWithOwner"], r) for r in nodes)
    for _, nodes in pages(CONTRIBUTED % REPO_FIELDS, "user", "repos", login=login):
        repos.update((r["nameWithOwner"], r) for r in nodes)

    try:
        old = json.loads(CACHE.read_text())
    except (FileNotFoundError, ValueError):
        old = {}
    new, stats = {}, dict(ZERO, followers=followers)
    for name, repo in repos.items():
        mine = repo["owner"]["id"] == me
        if mine:
            stats["repos"] += 1
            stats["stars"] += repo["stargazerCount"]
        # Forks are skipped so commits merged upstream are not counted twice.
        if repo["isFork"] or not repo["defaultBranchRef"]:
            continue
        # Keyed with the token: a plain hash of a private repo name could be guessed.
        key = hmac.new(os.environ["ACCESS_TOKEN"].encode(), name.encode(), hashlib.sha256).hexdigest()
        head = repo["defaultBranchRef"]["target"]
        entry = old.get(key)
        if not entry or entry[0] != head["oid"]:
            commits = [c for _, nodes in pages(HISTORY, "node", "history", head=head["id"], me=me) for c in nodes]
            entry = [head["oid"], len(commits), sum(c["additions"] for c in commits), sum(c["deletions"] for c in commits)]
        new[key] = entry
        for field, n in zip(("commits", "added", "deleted"), entry[1:]):
            stats[field] += n
        stats["contributed"] += not mine and entry[1] > 0
    CACHE.write_text(json.dumps(new, indent=1, sort_keys=True) + "\n")
    return stats


def uptime(start, today):
    months = (today.year - start.year) * 12 + today.month - start.month - (today.day < start.day)
    y, m = divmod(start.year * 12 + start.month - 1 + months, 12)
    anchor = date(y, m + 1, min(start.day, calendar.monthrange(y, m + 1)[1]))
    parts = (months // 12, "year"), (months % 12, "month"), ((today - anchor).days, "day")
    return ", ".join(f"{n} {unit}{'' if n == 1 else 's'}" for n, unit in parts)


def row(key, value):
    """(key, dot leader, value), padded so every value ends at column COLS."""
    dots = COLS - len(key) - len(value) - 3
    if dots < 1:
        raise ValueError(f"card line too long: {key}")
    return key + ":", " " + "." * dots + " ", value


def card(stats, today):
    """List of rows: a (key, dots, value) tuple, a section title, or '' for a gap."""
    n = {k: f"{v:,}" for k, v in stats.items()}
    return [
        "prince@machal",
        row("OS", "macOS, Linux"),
        row("Uptime", uptime(START, today)),
        row("Host", "Idea Clan (FabFunnel)"),
        row("Kernel", "Software Development Engineer (Gen AI backends)"),
        row("Focus", "LLM agents, RAG, LLM cost reduction"),
        row("IDE", "VS Code, Claude Code"),
        "",
        row("Languages.Programming", "Python, JavaScript, C++"),
        row("Languages.Computer", "HTML, CSS, SQL, GraphQL"),
        row("Languages.Real", "English, Hindi"),
        "",
        row("Stack.GenAI", "LangGraph, LangChain, MCP, RAG"),
        row("Stack.Backend", "FastAPI, Celery, PostgreSQL, ClickHouse"),
        row("Projects.Live", "cronexpress.com"),
        "",
        "Contact",
        row("Email", "work.princemachal171@gmail.com"),
        row("LinkedIn", "princemachal171"),
        row("X", "princemachal171"),
        row("GitHub.Second", "prince-machal"),
        "",
        "GitHub Stats",
        row("Repos", n["repos"]),
        row("Contributed to", n["contributed"]),
        row("Stars", n["stars"]),
        row("Followers", n["followers"]),
        row("Commits", n["commits"]),
        row("Lines of code", f"+{n['added']} / -{n['deleted']}"),
    ]


def load_art():
    art = (HERE / "portrait.txt").read_text().expandtabs().rstrip().splitlines()
    if len(art) > ART_ROWS or any(len(line.rstrip()) > ART_COLS for line in art):
        sys.exit(f"portrait.txt must fit {ART_COLS} columns x {ART_ROWS} rows")
    return [line.rstrip() for line in art]


def render(rows, art, theme):
    height = 20 * len(rows) + 30

    def text(x, y, spans):
        body = "".join(f'<tspan class="{c}">{escape(s)}</tspan>' for c, s in spans)
        return f'<text xml:space="preserve" x="{x}" y="{y:g}">{body}</text>'

    top = (height - ART_LINE * len(art)) / 2 + ART_LINE - 1  # first baseline of the centred portrait
    out = ['<g class="art">', *(text(15, top + ART_LINE * i, [("fg", s)]) for i, s in enumerate(art) if s), "</g>"]
    for i, r in enumerate(rows):
        if isinstance(r, tuple):
            out.append(text(390, 30 + 20 * i, zip(("key", "dim", "value"), r)))
        elif r:
            out.append(text(390, 30 + 20 * i, [("fg", r), ("dim", " " + "─" * (COLS - len(r) - 1))]))
    colors = "".join(f".{c}{{fill:{theme[c]}}}" for c in ("fg", "key", "value", "dim"))
    return "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="985" height="{height}" viewBox="0 0 985 {height}" role="img">',
        "<title>Prince Machal: profile card</title>",
        f"<style>text{{font:16px Consolas,Menlo,'DejaVu Sans Mono',monospace;white-space:pre}}.art text{{font-size:7px}}{colors}</style>",
        f'<rect width="985" height="{height}" rx="15" fill="{theme["bg"]}"/>',
        *out, "</svg>", ""])


def test():
    assert uptime(date(2023, 1, 1), date(2023, 1, 1)) == "0 years, 0 months, 0 days"
    assert uptime(date(2023, 1, 1), date(2024, 2, 2)) == "1 year, 1 month, 1 day"
    assert uptime(date(2023, 1, 1), date(2025, 12, 31)) == "2 years, 11 months, 30 days"
    assert uptime(date(2023, 1, 31), date(2023, 3, 1)) == "0 years, 1 month, 1 day"
    for stats in (ZERO, dict.fromkeys(ZERO, 123_456_789)):
        rows = card(stats, date(2030, 12, 30))
        assert all(len("".join(r)) == COLS for r in rows if isinstance(r, tuple))
        for theme in THEMES.values():
            ET.fromstring(render(rows, load_art(), theme))
    full = ET.fromstring(render(rows, ["@" * ART_COLS] * ART_ROWS, theme))
    ys = [float(t.get("y")) for t in full.iterfind(".//{*}g/{*}text")]
    assert len(ys) == ART_ROWS and ys[0] >= ART_LINE and ys[-1] < int(full.get("height"))
    svg = ET.fromstring(render([row("a<b", "&\"'")], ["<&>"], theme))
    assert "<&>" in "".join(svg.itertext()) and "a<b:" in "".join(svg.itertext())
    try:
        row("k", "v" * COLS)
    except ValueError:
        pass
    else:
        raise AssertionError("overlong line accepted")
    print("ok")


def main():
    args = sys.argv[1:]
    if args == ["--test"]:
        return test()
    if args not in ([], ["--offline"]):
        sys.exit("usage: today.py [--offline | --test]")
    if args:
        stats = ZERO
    elif os.environ.get("ACCESS_TOKEN"):
        stats = fetch_stats(os.environ.get("USER_NAME") or "princemachal171")
    else:
        sys.exit("ACCESS_TOKEN is not set")
    rows, art = card(stats, date.today()), load_art()
    # Render everything before writing, so a failure leaves the old cards in place.
    for path, svg in [(HERE / name, render(rows, art, theme)) for name, theme in THEMES.items()]:
        path.write_text(svg, encoding="utf-8")
    print("stats:", stats)


if __name__ == "__main__":
    main()
