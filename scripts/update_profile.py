#!/usr/bin/env python3
"""Regenerates the dynamic parts of the profile README.

Runs in GitHub Actions (see .github/workflows/update-profile.yml) every few hours:
  * assets/stats-{light,dark}.svg      contributions, commits, PRs, streaks, stars ...
  * assets/languages-{light,dark}.svg  top languages across public repositories
  * assets/activity-{light,dark}.svg   contributions per week over the last year
  * README.md sections between <!--NAME:start--> and <!--NAME:end--> markers:
      RECENT_REPOS, RECENT_ACTIVITY, UPDATED

Standard library only. Needs GH_TOKEN (the workflow's GITHUB_TOKEN is enough; a
personal token with read:user also counts private contributions in the totals).
Only public repositories are ever listed by name.
"""
import datetime as dt
import html
import json
import os
import re
import sys
import urllib.request

LOGIN = os.environ.get("PROFILE_LOGIN", "abhijai7088")
TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "assets")
README = os.path.join(ROOT, "README.md")
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
NOW = dt.datetime.now(dt.timezone.utc)

# Notebook outputs inflate byte counts, so they are left out of the language mix.
IGNORED_LANGUAGES = {"Jupyter Notebook"}
# Repositories never listed under "recently updated".
HIDDEN_REPOS = {LOGIN, "healing-agent-toy-repo"}

THEMES = {
    "light": dict(bg="#ffffff", border="#d0d7de", text="#1f2328", muted="#59636e",
                  accent="#257de0", track="#eaeef2", grid="#eaeef2"),
    "dark": dict(bg="#0d1117", border="#30363d", text="#e6edf3", muted="#9198a1",
                 accent="#338ced", track="#21262d", grid="#21262d"),
}
FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif"


# ---------------------------------------------------------------- GitHub API
def api(url, payload=None):
    req = urllib.request.Request(url, data=None if payload is None else json.dumps(payload).encode(),
                                 headers={"Accept": "application/vnd.github+json",
                                          "User-Agent": "profile-readme-updater"})
    if TOKEN:
        req.add_header("Authorization", f"Bearer {TOKEN}")
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


QUERY = """
query($login: String!) {
  user(login: $login) {
    createdAt
    followers { totalCount }
    pullRequests { totalCount }
    issues { totalCount }
    repositoriesContributedTo(contributionTypes: [COMMIT, PULL_REQUEST, ISSUE], includeUserRepositories: false) { totalCount }
    repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC,
                 orderBy: {field: PUSHED_AT, direction: DESC}) {
      totalCount
      nodes {
        name description url stargazerCount forkCount pushedAt isArchived
        primaryLanguage { name color }
        languages(first: 12, orderBy: {field: SIZE, direction: DESC}) { edges { size node { name color } } }
      }
    }
    contributionsCollection {
      totalCommitContributions restrictedContributionsCount
      totalPullRequestContributions totalIssueContributions totalPullRequestReviewContributions
      contributionCalendar { totalContributions weeks { contributionDays { date contributionCount } } }
    }
  }
}"""


def fetch():
    data = api("https://api.github.com/graphql", {"query": QUERY, "variables": {"login": LOGIN}})
    if data.get("errors"):
        raise SystemExit("GraphQL error: " + json.dumps(data["errors"])[:500])
    user = data["data"]["user"]
    try:
        events = api(f"https://api.github.com/users/{LOGIN}/events/public?per_page=100")
    except Exception as e:  # activity feed is optional
        print("events skipped:", e)
        events = []
    return user, events


# ---------------------------------------------------------------- helpers
def esc(s):
    return html.escape(str(s), quote=True)


def fmt(n):
    return f"{n:,}"


def ago(iso):
    t = dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    s = (NOW - t).total_seconds()
    for unit, size in (("year", 31536000), ("month", 2592000), ("week", 604800), ("day", 86400), ("hour", 3600)):
        if s >= size:
            n = int(s // size)
            return f"{n} {unit}{'s' if n > 1 else ''} ago"
    return "just now"


def streaks(days):
    counts = [(d["date"], d["contributionCount"]) for d in days]
    longest = run = 0
    for _, c in counts:
        run = run + 1 if c > 0 else 0
        longest = max(longest, run)
    current = 0
    i = len(counts) - 1
    if i >= 0 and counts[i][1] == 0:  # today not counted yet
        i -= 1
    while i >= 0 and counts[i][1] > 0:
        current += 1
        i -= 1
    return current, longest


def write(name, text):
    os.makedirs(ASSETS, exist_ok=True)
    with open(os.path.join(ASSETS, name), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def card(w, h, t, title, body):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            f'role="img" aria-label="{esc(title)}" font-family="{FONT}">'
            f'<title>{esc(title)}</title>'
            f'<rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="10" fill="{t["bg"]}" stroke="{t["border"]}"/>'
            f'<text x="24" y="36" font-size="16" font-weight="600" fill="{t["text"]}">{esc(title)}</text>'
            f'{body}</svg>')


# ---------------------------------------------------------------- SVG cards
def stats_svg(user, t):
    cc = user["contributionsCollection"]
    days = [d for w in cc["contributionCalendar"]["weeks"] for d in w["contributionDays"]]
    current, longest = streaks(days)
    stars = sum(r["stargazerCount"] for r in user["repositories"]["nodes"])
    items = [
        ("Contributions (last 12 months)", fmt(cc["contributionCalendar"]["totalContributions"])),
        ("Commits (last 12 months)", fmt(cc["totalCommitContributions"] + cc["restrictedContributionsCount"])),
        ("Pull requests (all time)", fmt(user["pullRequests"]["totalCount"])),
        ("Code reviews (last 12 months)", fmt(cc["totalPullRequestReviewContributions"])),
        ("Current streak", f'{current} day{"s" if current != 1 else ""}'),
        ("Longest streak", f'{longest} day{"s" if longest != 1 else ""}'),
        ("Public repositories", fmt(user["repositories"]["totalCount"])),
        ("Contributed to", f'{fmt(user["repositoriesContributedTo"]["totalCount"])} repos'),
        ("Stars earned", fmt(stars)),
        ("Followers", fmt(user["followers"]["totalCount"])),
    ]
    w, row = 480, 26
    body = []
    for i, (label, value) in enumerate(items):
        col, r = i % 2, i // 2
        x, y = 24 + col * 228, 70 + r * row
        body.append(f'<text x="{x}" y="{y}" font-size="12" fill="{t["muted"]}">{esc(label)}</text>'
                    f'<text x="{x + 210}" y="{y}" font-size="13" font-weight="600" text-anchor="end" '
                    f'fill="{t["text"]}">{esc(value)}</text>')
    h = max(210, 70 + (len(items) // 2) * row + 4)
    return card(w, h, t, "GitHub activity", "".join(body))


def languages_svg(user, t, top=8):
    sizes, colors = {}, {}
    for repo in user["repositories"]["nodes"]:
        for e in repo["languages"]["edges"]:
            name = e["node"]["name"]
            if name in IGNORED_LANGUAGES:
                continue
            sizes[name] = sizes.get(name, 0) + e["size"]
            colors[name] = e["node"]["color"] or "#8b949e"
    ranked = sorted(sizes.items(), key=lambda kv: -kv[1])
    total = sum(sizes.values()) or 1
    shown = ranked[:top]
    rest = sum(s for _, s in ranked[top:])
    if rest:
        shown.append(("Other", rest))
        colors["Other"] = t["muted"]
    w = 480
    bar_x, bar_w, bar_y = 24, w - 48, 54
    parts, x = [], bar_x
    for name, size in shown:  # segments with a 2px surface gap
        seg = bar_w * size / total
        if seg > 2:
            parts.append(f'<rect x="{x:.1f}" y="{bar_y}" width="{seg - 2:.1f}" height="10" rx="2" fill="{colors[name]}">'
                         f'<title>{esc(name)} {100 * size / total:.1f}%</title></rect>')
        x += seg
    for i, (name, size) in enumerate(shown):
        col, r = i % 2, i // 2
        lx, ly = 24 + col * 228, 92 + r * 24
        parts.append(f'<circle cx="{lx + 5}" cy="{ly - 4}" r="5" fill="{colors[name]}"/>'
                     f'<text x="{lx + 16}" y="{ly}" font-size="12" fill="{t["text"]}">{esc(name)}</text>'
                     f'<text x="{lx + 210}" y="{ly}" font-size="12" text-anchor="end" fill="{t["muted"]}">'
                     f'{100 * size / total:.1f}%</text>')
    h = max(210, 92 + ((len(shown) + 1) // 2) * 24 - 4)
    return card(w, h, t, "Languages across public repositories", "".join(parts))


def activity_svg(user, t):
    weeks = user["contributionsCollection"]["contributionCalendar"]["weeks"]
    values = [sum(d["contributionCount"] for d in w["contributionDays"]) for w in weeks]
    starts = [w["contributionDays"][0]["date"] for w in weeks]
    w, h = 980, 230
    left, right, top, bottom = 48, 24, 56, 34
    pw, ph = w - left - right, h - top - bottom
    vmax = max(values + [1])
    step = max(1, -(-vmax // 4))  # 4 gridlines, rounded up
    ymax = step * 4
    n = len(values)
    slot = pw / n
    bw = max(2.0, slot - 3)
    parts = []
    for k in range(5):
        y = top + ph - ph * k / 4
        parts.append(f'<line x1="{left}" x2="{w - right}" y1="{y:.1f}" y2="{y:.1f}" stroke="{t["grid"]}"/>'
                     f'<text x="{left - 8}" y="{y + 4:.1f}" font-size="11" text-anchor="end" fill="{t["muted"]}">{step * k}</text>')
    last_month = None
    for i, (v, start) in enumerate(zip(values, starts)):
        x = left + i * slot + (slot - bw) / 2
        bh = ph * v / ymax
        label = dt.date.fromisoformat(start).strftime("%d %b %Y")
        if v:
            r = min(2.0, bw / 2, bh)
            parts.append(f'<path d="M{x:.1f},{top + ph:.1f} v{-(bh - r):.1f} q0,{-r:.1f} {r:.1f},{-r:.1f} '
                         f'h{bw - 2 * r:.1f} q{r:.1f},0 {r:.1f},{r:.1f} v{bh - r:.1f} z" fill="{t["accent"]}">'
                         f'<title>Week of {label}: {v} contribution{"s" if v != 1 else ""}</title></path>')
        month = start[:7]
        if month != last_month and dt.date.fromisoformat(start).day <= 7:
            parts.append(f'<text x="{x:.1f}" y="{h - 12}" font-size="11" fill="{t["muted"]}">'
                         f'{dt.date.fromisoformat(start).strftime("%b")}</text>')
            last_month = month
    total = sum(values)
    title = f"Contributions per week - last 12 months ({fmt(total)} total)"
    return card(w, h, t, title, "".join(parts))


# ---------------------------------------------------------------- README sections
def recent_repos(user, count=6):
    rows = ["| Repository | What it is | Language | Updated |", "|---|---|---|---|"]
    shown = 0
    for r in user["repositories"]["nodes"]:
        if r["name"] in HIDDEN_REPOS or r["isArchived"]:
            continue
        desc = " ".join((r["description"] or "").replace("|", "/").split())
        if len(desc) > 90:
            desc = desc[:87].rsplit(" ", 1)[0] + "..."
        lang = r["primaryLanguage"]["name"] if r["primaryLanguage"] else "-"
        stars = f' ★ {r["stargazerCount"]}' if r["stargazerCount"] else ""
        rows.append(f'| [**{r["name"]}**]({r["url"]}){stars} | {desc or "-"} | {lang} | {ago(r["pushedAt"])} |')
        shown += 1
        if shown == count:
            break
    return "\n".join(rows)


def recent_activity(events, count=8):
    lines = []
    for e in events:
        if not e.get("public"):  # never name private repositories
            continue
        repo = e["repo"]["name"]
        link = f"[{repo}](https://github.com/{repo})"
        p, kind, line = e.get("payload", {}), e["type"], None
        if kind == "PushEvent":
            n = p.get("size") or len(p.get("commits") or [])
            line = (f"⬆️ Pushed {n} commit{'s' if n != 1 else ''} to {link}" if n
                    else f"⬆️ Pushed to {link}")
        elif kind == "PullRequestEvent" and p.get("action") in ("opened", "closed"):
            pr = p.get("pull_request", {})
            num = p.get("number") or pr.get("number")
            verb = "🔀 Merged" if pr.get("merged") else ("✅ Closed" if p["action"] == "closed" else "🔃 Opened")
            line = f'{verb} PR [#{num}](https://github.com/{repo}/pull/{num}) in {link}'
        elif kind == "CreateEvent" and p.get("ref_type") == "repository":
            line = f"🆕 Created repository {link}"
        elif kind == "ReleaseEvent":
            rel = p.get("release", {})
            tag = rel.get("tag_name")
            line = f'🏷️ Released [{tag}](https://github.com/{repo}/releases/tag/{tag}) of {link}'
        elif kind == "IssuesEvent" and p.get("action") in ("opened", "closed"):
            num = p.get("issue", {}).get("number")
            line = f'{"❗ Opened" if p["action"] == "opened" else "✔️ Closed"} issue [#{num}](https://github.com/{repo}/issues/{num}) in {link}'
        if line and (not lines or lines[-1][0] != line):
            lines.append((line, e["created_at"]))
        if len(lines) == count:
            break
    if not lines:
        return "_No public events from the last 90 days yet - see **Recently updated** above._"
    return "\n".join(f"{i + 1}. {l} <sub>· {ago(at)}</sub>" for i, (l, at) in enumerate(lines))


def replace(text, name, content):
    pattern = re.compile(rf"(<!--{name}:start-->).*?(<!--{name}:end-->)", re.S)
    if not pattern.search(text):
        print(f"marker {name} not found in README - skipped")
        return text
    return pattern.sub(lambda m: f"{m.group(1)}\n{content}\n{m.group(2)}", text)


def main():
    if not TOKEN:
        sys.exit("Set GH_TOKEN (or GITHUB_TOKEN).")
    user, events = fetch()
    for mode, theme in THEMES.items():
        write(f"stats-{mode}.svg", stats_svg(user, theme))
        write(f"languages-{mode}.svg", languages_svg(user, theme))
        write(f"activity-{mode}.svg", activity_svg(user, theme))
    with open(README, encoding="utf-8") as f:
        text = f.read()
    text = replace(text, "RECENT_REPOS", recent_repos(user))
    text = replace(text, "RECENT_ACTIVITY", recent_activity(events))
    stamp = NOW.astimezone(IST).strftime("%d %b %Y, %H:%M IST")
    text = replace(text, "UPDATED", f"<sub>Auto-updated by GitHub Actions · last run {stamp}</sub>")
    with open(README, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print("profile updated:", stamp)


if __name__ == "__main__":
    main()
