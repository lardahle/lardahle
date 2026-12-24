"""Draws the topic sky and refreshes the table in README.md.

Each topic in topics.json is a constellation. Its named stars are public repos,
sized by how many separate days had a commit in the last 90. Standard library only.

  python sky.py               read commit dates from the GitHub API
  python sky.py --days FILE   use {"owner/repo": ["2026-12-01", ...]} instead, and leave the stats alone

The stats strip (stats.svg) is the past year from GitHub's contribution calendar, one star per day.
"""
import datetime as dt
import json
import math
import os
import random
import re
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent

# Points are in a 100 x 90 box. The first points are the repo stars, in topics.json order.
FIGURES = {
    "book": ([(5, 18), (95, 18), (50, 30), (50, 82), (5, 70), (95, 70)],
             [(0, 2), (2, 1), (1, 5), (5, 3), (3, 4), (4, 0), (2, 3)]),
    "chip": ([(26, 14), (74, 14), (74, 76), (26, 76), (38, 27),
              (26, 34), (26, 56), (74, 34), (74, 56), (6, 34), (6, 56), (94, 34), (94, 56)],
             [(0, 1), (1, 7), (7, 8), (8, 2), (2, 3), (3, 6), (6, 5), (5, 0), (5, 9), (6, 10), (7, 11), (8, 12)]),
    "moon": ([(20, 42), (78, 76), (62, 4), (34, 16), (28, 67), (51, 83), (56, 62), (46, 43), (49, 22)],
             [(2, 3), (3, 0), (0, 4), (4, 5), (5, 1), (1, 6), (6, 7), (7, 8), (8, 2)]),
    "rocket": ([(71, 6), (55, 79), (13, 52), (70, 30), (51, 18), (51, 59), (33, 47), (60, 44), (42, 33), (34, 67)],
               [(0, 3), (0, 4), (3, 7), (7, 5), (4, 8), (8, 6), (5, 6), (7, 1), (1, 5), (8, 2), (2, 6), (5, 9), (9, 6)]),
    "key": ([(4, 44), (96, 44), (14, 24), (32, 24), (42, 44), (32, 64), (14, 64), (78, 44), (78, 64), (96, 66)],
            [(0, 2), (2, 3), (3, 4), (4, 5), (5, 6), (6, 0), (4, 7), (7, 1), (7, 8), (1, 9)]),
    "house": ([(50, 4), (6, 42), (94, 42), (20, 42), (80, 42), (20, 84), (80, 84), (42, 84), (42, 60), (58, 60), (58, 84)],
              [(0, 1), (0, 2), (1, 3), (3, 4), (4, 2), (3, 5), (4, 6), (5, 7), (7, 10), (10, 6), (7, 8), (8, 9), (9, 10)]),
}
# Canvas size, then the top-left corner of each figure, its scale, and whether to name stars.
LAYOUTS = {
    "sky.svg": (1200, 700, [(120, 60), (505, 88), (880, 48), (130, 392), (490, 412), (880, 384)], 2.0, True),
    "sky-narrow.svg": (600, 960, [(65, 45), (355, 65), (60, 355), (360, 345), (60, 650), (360, 665)], 1.8, False),
}
COLOURS = ["#cfe0ff", "#fff3df", "#ffd9a6", "#ffffff", "#ffe9c9", "#bcd2ff"]
SHORT = {"LumenPnP-PCB-Stand-and-Discrete-Tray-Generator": "LumenPnP stands", "oneiro": "Oneiro", "skywall": "Skywall",
         "kicad-design-automation": "KiCad automation", "cognitive-os": "Cognitive OS", "unexpected-cyberdeck": "Unexpected Cyberdeck"}


def fetch_days(repo, cfg, since):
    days, page = set(), 1
    while True:
        url = f"https://api.github.com/repos/{repo}/commits?since={since}T00:00:00Z&per_page=100&page={page}"
        req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
        if os.environ.get("GITHUB_TOKEN"):
            req.add_header("Authorization", "Bearer " + os.environ["GITHUB_TOKEN"])
        with urllib.request.urlopen(req, timeout=30) as r:
            batch = json.load(r)
        for c in batch:
            login = (c.get("author") or {}).get("login")
            if login == cfg["login"] or c["commit"]["author"]["name"] in cfg["author_names"]:
                days.add(c["commit"]["author"]["date"][:10])
        if len(batch) < 100:
            return days
        page += 1


STATS_QUERY = """query($login: String!) { user(login: $login) {
  contributionsCollection {
    totalCommitContributions totalPullRequestContributions totalIssueContributions
    contributionCalendar { totalContributions weeks { contributionDays { date weekday contributionCount } } }
  }
  repositories(first: 100, ownerAffiliations: OWNER, privacy: PUBLIC, isFork: false) { nodes { stargazerCount } }
} }"""


def fetch_stats(cfg):
    body = json.dumps({"query": STATS_QUERY, "variables": {"login": cfg["login"]}}).encode()
    req = urllib.request.Request("https://api.github.com/graphql", data=body,
                                 headers={"Authorization": "Bearer " + os.environ["GITHUB_TOKEN"]})
    with urllib.request.urlopen(req, timeout=30) as r:
        answer = json.load(r)
    if answer.get("errors"):
        raise SystemExit(f"GitHub refused the stats query: {answer['errors']}")
    user = answer["data"]["user"]
    c = user["contributionsCollection"]
    return {
        "totals": [("contributions", c["contributionCalendar"]["totalContributions"]),
                   ("public commits", c["totalCommitContributions"]),
                   ("pull requests", c["totalPullRequestContributions"]),
                   ("issues", c["totalIssueContributions"]),
                   ("stars earned", sum(n["stargazerCount"] for n in user["repositories"]["nodes"]))],
        "weeks": [[(d["date"], d["weekday"], d["contributionCount"]) for d in w["contributionDays"]]
                  for w in c["contributionCalendar"]["weeks"]],
    }


def draw_stats(name, stats, w, h, per_row, n_weeks, step):
    weeks = stats["weeks"][-n_weeks:]
    counts = sorted(n for week in weeks for _, _, n in week if n)
    top = counts[int(len(counts) * .95)] if counts else 1  # one huge day shouldn't dim the rest
    totals = ", ".join(f"{n:,} {label}" for label, n in stats["totals"])
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" role="img" aria-label="Past year on GitHub: {totals}">',
           '<style>text{font-family:-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;text-anchor:middle}</style>',
           f'<rect width="{w}" height="{h}" rx="14" fill="#04060c"/>']
    for i, (label, n) in enumerate(stats["totals"]):
        row = i // per_row
        in_row = min(per_row, len(stats["totals"]) - row * per_row)
        x, y = w / 2 + w / per_row * (i % per_row - (in_row - 1) / 2), 72 + 96 * row
        label = {"stars earned": "star earned", "issues": "issue", "pull requests": "pull request"}.get(label, label) if n == 1 else label
        out.append(f'<text x="{x:.0f}" y="{y}" font-size="42" font-weight="600" fill="#fff6e6">{n:,}</text>')
        out.append(f'<text x="{x:.0f}" y="{y + 30}" font-size="20" fill="#93a9da">{label}</text>')
    left, y0 = (w - step * (len(weeks) - 1)) / 2, h - 44 - step * 6
    month = None
    for i, week in enumerate(weeks):
        x = left + i * step
        m = week[0][0][5:7]
        if m != month and month is not None and i < len(weeks) - 1:
            out.append(f'<text x="{x:.0f}" y="{y0 - 22:.0f}" font-size="17" fill="#6f90d8">{dt.date(2000, int(m), 1):%b}</text>')
        month = m
        for _, day, n in week:
            glow = math.sqrt(min(1, n / top))
            r, colour = (1.8 + glow * step * .3, "#fff1d6") if n else (1.6, "#3a4a70")
            out.append(f'<circle cx="{x:.1f}" cy="{y0 + day * step:.1f}" r="{r:.1f}" fill="{colour}" opacity="{.45 + .55 * glow if n else 1:.2f}"/>')
    out.append("</svg>")
    (HERE / name).write_text("\n".join(out) + "\n", encoding="utf-8")


def draw(name, topics, days):
    w, h, spots, scale, name_stars = LAYOUTS[name]
    rnd = random.Random(420)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" role="img" aria-label="A night sky where each constellation is one of my interests">',
           '<style>text{font-family:-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;text-anchor:middle}'
           '@keyframes t{50%{opacity:.35}}@keyframes s{0%,92%{opacity:0;transform:translate(0,0)}93%{opacity:1}98%,100%{opacity:0;transform:translate(-300px,130px)}}'
           '.t{animation:t 5s ease-in-out infinite}.m{opacity:0;animation:s 19s linear 3s infinite}'
           '@media(prefers-reduced-motion:reduce){.t,.m{animation:none}}</style>',
           '<defs><radialGradient id="g"><stop offset="0" stop-color="#ffe3b8" stop-opacity=".55"/><stop offset="1" stop-color="#ffe3b8" stop-opacity="0"/></radialGradient></defs>',
           f'<rect width="{w}" height="{h}" rx="14" fill="#04060c"/>']
    for i in range(w * h // 3000):
        x, y, m = rnd.uniform(8, w - 8), rnd.uniform(8, h - 8), rnd.random()
        out.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{.5 + m * m * 1.1:.1f}" fill="{rnd.choice(COLOURS)}" opacity="{.2 + m * .4:.2f}"/>')
    out.append(f'<path class="m" d="M{w * .8:.0f} {h * .07:.0f}l64 -28" stroke="#fff" stroke-width="2" stroke-linecap="round"/>')
    for (ox, oy), t in zip(spots, topics):
        pts, edges = FIGURES[t["figure"]]
        at = [(ox + x * scale, oy + y * scale) for x, y in pts]
        path = "".join(f"M{at[a][0]:.0f} {at[a][1]:.0f}L{at[b][0]:.0f} {at[b][1]:.0f}" for a, b in edges)
        lit = .5 + .5 * min(1, len(t["days"]) / 20)
        out.append(f'<path d="{path}" stroke="#6f90d8" stroke-width="1.6" fill="none" opacity="{lit:.2f}"/>')
        for i, (x, y) in enumerate(at):
            n = len(days[t["repos"][i]]) if i < len(t["repos"]) else 0
            if i >= len(t["repos"]):
                out.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="2.4" fill="#dbe6ff"/>')
                continue
            r = 3.4 + 1.5 * math.sqrt(n)
            if n:
                out.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{r * 3.4:.1f}" fill="url(#g)" class="t" style="animation-delay:-{rnd.uniform(0, 5):.1f}s"/>')
            out.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{r:.1f}" fill="{"#fff6e6" if n else "#8fa3cc"}"/>')
        cx, by = ox + 50 * scale, oy + 90 * scale
        out.append(f'<text x="{cx:.0f}" y="{by + 38:.0f}" font-size="27" font-weight="600" fill="#e8eefc">{t["name"]}</text>')
        if name_stars:
            top = max(t["repos"], key=lambda r: len(days[r])).split("/")[1]
            out.append(f'<text x="{cx:.0f}" y="{by + 66:.0f}" font-size="19" fill="#93a9da">brightest: {SHORT.get(top, top.replace("NZ-University-", "").replace("-", " "))}</text>')
    out.append("</svg>")
    (HERE / name).write_text("\n".join(out) + "\n", encoding="utf-8")


def main():
    cfg = json.loads((HERE / "topics.json").read_text(encoding="utf-8"))
    since = dt.date.today() - dt.timedelta(days=cfg["window_days"])
    repos = [r for t in cfg["topics"] for r in t["repos"]]
    if "--days" in sys.argv:
        given = json.loads(Path(sys.argv[sys.argv.index("--days") + 1]).read_text())
        days = {r: {d for d in given.get(r, []) if d >= str(since)} for r in repos}
    else:
        days = {r: fetch_days(r, cfg, since) for r in repos}
        stats = fetch_stats(cfg)
        draw_stats("stats.svg", stats, 1200, 350, 5, 53, 21)
        draw_stats("stats-narrow.svg", stats, 600, 470, 3, 26, 21)
    for t in cfg["topics"]:
        t["days"] = set().union(*(days[r] for r in t["repos"]))
    topics = sorted(cfg["topics"], key=lambda t: -len(t["days"]))
    for name in LAYOUTS:
        draw(name, topics, days)
    most = max(1, max(len(t["days"]) for t in topics))
    rows = ["| Lately | Days I worked on it | Start here |", "|:--|:--|:--|"]
    for t in topics:
        n = len(t["days"])
        fill = max(1, round(10 * n / most)) if n else 0
        rows.append(f'| **{t["name"]}** | `{"█" * fill}{"░" * (10 - fill)}` {n} | {t["start"]} |')
    readme = HERE / "README.md"
    text = readme.read_text(encoding="utf-8")
    new = re.sub(r"(<!-- topics -->).*?(<!-- /topics -->)", lambda m: m[1] + "\n\n" + "\n".join(rows) + "\n\n" + m[2], text, flags=re.S)
    readme.write_text(new, encoding="utf-8")


if __name__ == "__main__":
    main()
