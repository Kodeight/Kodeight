#!/usr/bin/env python3
"""Generates matrix-themed stats cards (SVG) for a GitHub profile README.

Uses only the Python standard library.
Env vars:  GH_TOKEN (required unless --placeholder), GH_LOGIN (default: Kodeight)
Usage:     python3 scripts/generate_stats.py [--placeholder]
"""
import os, sys, json, html, datetime as dt, urllib.request, collections

LOGIN = os.environ.get("GH_LOGIN", "Kodeight")
OUT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets"))
G, GL, GD, BG = "#00ff41", "#9dffb0", "#0b6b24", "#000000"
W = 800


# ------------------------------------------------------------------ data
def gql(query):
    token = os.environ.get("GH_TOKEN")
    if not token:
        raise SystemExit("GH_TOKEN is required; set a GitHub token with read access, or use --placeholder.")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query}).encode(),
        headers={"Authorization": "bearer " + token,
                 "Content-Type": "application/json", "User-Agent": "profile-stats"})
    with urllib.request.urlopen(req, timeout=90) as r:
        d = json.load(r)
    if d.get("errors"):
        raise SystemExit(json.dumps(d["errors"], indent=2))
    return d["data"]


def fetch():
    now = dt.datetime.now(dt.timezone.utc)
    base = gql('{user(login:"%s"){createdAt followers{totalCount}}}' % LOGIN)["user"]
    first_year = int(base["createdAt"][:4])
    frags = []
    for y in range(first_year, now.year + 1):
        to = now.strftime("%Y-%m-%dT%H:%M:%SZ") if y == now.year else f"{y}-12-31T23:59:59Z"
        frags.append(
            f'y{y}:contributionsCollection(from:"{y}-01-01T00:00:00Z",to:"{to}"){{'
            "totalCommitContributions totalPullRequestContributions totalIssueContributions "
            "restrictedContributionsCount contributionCalendar{totalContributions "
            "weeks{contributionDays{date contributionCount}}}}")
    cols = gql('{user(login:"%s"){%s}}' % (LOGIN, " ".join(frags)))["user"]

    days, commits, prs, issues, total = {}, 0, 0, 0, 0
    for c in cols.values():
        commits += c["totalCommitContributions"] + c["restrictedContributionsCount"]
        prs += c["totalPullRequestContributions"]
        issues += c["totalIssueContributions"]
        total += c["contributionCalendar"]["totalContributions"]
        for w in c["contributionCalendar"]["weeks"]:
            for d in w["contributionDays"]:
                days[d["date"]] = d["contributionCount"]

    repos = gql(
        '{user(login:"%s"){repositories(first:100,ownerAffiliations:OWNER,isFork:false,'
        "orderBy:{field:PUSHED_AT,direction:DESC}){totalCount nodes{stargazerCount "
        "languages(first:10,orderBy:{field:SIZE,direction:DESC}){edges{size node{name}}}}}}}" % LOGIN
    )["user"]["repositories"]
    langs, stars = collections.Counter(), 0
    for r in repos["nodes"]:
        stars += r["stargazerCount"]
        for e in r["languages"]["edges"]:
            langs[e["node"]["name"]] += e["size"]

    cur, longest, run_start = streak(days, now.date())
    return dict(total=total, commits=commits, prs=prs, issues=issues, repos=repos["totalCount"],
                stars=stars, followers=base["followers"]["totalCount"], since=base["createdAt"][:4],
                cur=cur, longest=longest, days=days, langs=langs.most_common(6),
                updated=now.strftime("%Y-%m-%d %H:%M UTC"))


def streak(days, today):
    ds = sorted(dt.date.fromisoformat(d) for d, n in days.items() if n > 0)
    if not ds:
        return (0, None, None), (0, None, None), None
    best, run, start = (0, None, None), 0, None
    prev = None
    for d in ds:
        if prev and (d - prev).days == 1:
            run += 1
        else:
            run, start = 1, d
        if run > best[0]:
            best = (run, start, d)
        prev = d
    last = ds[-1]
    cur = (0, None, None)
    if (today - last).days <= 1:  # today may still be empty
        n, d = 1, last
        while (d - dt.timedelta(days=1)) in set(ds):
            d -= dt.timedelta(days=1)
            n += 1
        cur = (n, d, last)
    return cur, best, None


# ------------------------------------------------------------------ svg
def esc(s):
    return html.escape(str(s))


def num(v):
    return "—" if v is None else f"{v:,}"


def fmt_range(a, b):
    if not a:
        return "—"
    f = lambda d: d.strftime("%b %d")
    return f(a) if a == b else f"{f(a)} – {f(b)}"


def card(height, title, body, updated):
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{height}" viewBox="0 0 {W} {height}" role="img" aria-labelledby="svg-title svg-description">
<title id="svg-title">{esc(title)}</title><desc id="svg-description">GitHub profile statistics for {esc(LOGIN)}.</desc>
<defs><filter id="glow" x="-20%" y="-50%" width="140%" height="200%"><feGaussianBlur stdDeviation="2.5" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
<linearGradient id="area" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{G}" stop-opacity="0.45"/><stop offset="1" stop-color="{G}" stop-opacity="0"/></linearGradient></defs>
<style>text{{font-family:'Courier New',Courier,monospace}}.t{{fill:{G}}}.l{{fill:{GL}}}.d{{fill:{GD}}}.w{{fill:#eafff0}}@keyframes b{{0%,49%{{opacity:1}}50%,100%{{opacity:0}}}}.cur{{animation:b 1s infinite}}@media (prefers-reduced-motion: reduce){{.cur{{animation:none}}}}</style>
<rect x="1" y="1" width="{W-2}" height="{height-2}" rx="8" fill="{BG}" stroke="{G}" stroke-opacity="0.45"/>
<rect x="1" y="1" width="{W-2}" height="34" rx="8" fill="#031a09"/><rect x="1" y="26" width="{W-2}" height="9" fill="#031a09"/>
<circle cx="20" cy="18" r="5" fill="{G}" fill-opacity="0.9"/><circle cx="38" cy="18" r="5" fill="{G}" fill-opacity="0.55"/><circle cx="56" cy="18" r="5" fill="{G}" fill-opacity="0.25"/>
<text x="76" y="23" class="t" font-size="14">kodeight@github:~$ {esc(title)}<tspan class="cur">_</tspan></text>
{body}
<text x="{W-16}" y="{height-10}" class="d" font-size="11" text-anchor="end">updated {esc(updated)}</text>
</svg>'''


def stats_card(d):
    p = d is None
    d = d or {}
    cur = d.get("cur", (None, None, None))
    lon = d.get("longest", (None, None, None))
    b = []
    cols = [(133, num(d.get("total")), "Total Contributions", f"since {d.get('since', '—')}"),
            (667, num(lon[0] if d else None), "Longest Streak", fmt_range(lon[1], lon[2]))]
    for x, v, l, s in cols:
        b.append(f'<text x="{x}" y="112" class="w" font-size="44" font-weight="bold" text-anchor="middle" filter="url(#glow)">{v}</text>'
                 f'<text x="{x}" y="146" class="t" font-size="15" text-anchor="middle">{esc(l)}</text>'
                 f'<text x="{x}" y="166" class="d" font-size="12" text-anchor="middle">{esc(s)}</text>')
    b.append(f'<circle cx="400" cy="96" r="46" fill="none" stroke="{G}" stroke-width="5" filter="url(#glow)"/>'
             f'<text x="400" y="110" class="w" font-size="40" font-weight="bold" text-anchor="middle">{num(cur[0])}</text>'
             f'<text x="400" y="164" class="t" font-size="15" text-anchor="middle" font-weight="bold">Current Streak</text>'
             f'<text x="400" y="182" class="d" font-size="12" text-anchor="middle">{esc(fmt_range(cur[1], cur[2]))}</text>')
    b.append(f'<path d="M266 62V176M534 62V176" stroke="{G}" stroke-opacity="0.3"/><path d="M24 200H{W-24}" stroke="{G}" stroke-opacity="0.2"/>')
    small = [("Commits", d.get("commits")), ("Pull Requests", d.get("prs")), ("Issues", d.get("issues")),
             ("Repositories", d.get("repos")), ("Stars", d.get("stars")), ("Followers", d.get("followers"))]
    for i, (l, v) in enumerate(small):
        x = 67 + i * 133
        b.append(f'<text x="{x}" y="232" class="w" font-size="22" font-weight="bold" text-anchor="middle">{num(v)}</text>'
                 f'<text x="{x}" y="250" class="t" font-size="11" text-anchor="middle">{l}</text>')
    if p:
        b.append(f'<text x="{W/2}" y="64" class="l" font-size="12" text-anchor="middle">waiting for the first workflow run…</text>')
    return card(284, "git stats --all", "\n".join(b), d.get("updated", "never"))


def langs_card(d):
    d = d or {}
    langs = d.get("langs") or []
    tot = sum(s for _, s in langs) or 1
    rows = []
    for i, (name, size) in enumerate(langs):
        y = 62 + i * 30
        pct = size / tot * 100
        wbar = max(4, 480 * pct / 100 / (max(s for _, s in langs) / tot))
        op = max(0.35, 1 - i * 0.12)
        rows.append(f'<text x="24" y="{y+12}" class="l" font-size="14">{esc(name)}</text>'
                    f'<rect x="170" y="{y}" width="480" height="14" rx="3" fill="#052e0f"/>'
                    f'<rect x="170" y="{y}" width="{wbar:.0f}" height="14" rx="3" fill="{G}" fill-opacity="{op:.2f}" filter="url(#glow)"/>'
                    f'<text x="{W-24}" y="{y+12}" class="t" font-size="14" text-anchor="end">{pct:.1f}%</text>')
    if not langs:
        rows.append(f'<text x="24" y="80" class="l" font-size="14">waiting for the first workflow run…</text>')
    h = 62 + max(len(langs), 1) * 30 + 30
    return card(h, "top-languages --public", "\n".join(rows), d.get("updated", "never"))


def activity_card(d):
    d = d or {}
    days = d.get("days") or {}
    today = dt.date.today()
    weeks = []
    for w in range(52):
        end = today - dt.timedelta(days=7 * (51 - w))
        weeks.append(sum(days.get((end - dt.timedelta(days=k)).isoformat(), 0) for k in range(7)))
    x0, x1, y0, y1 = 50, W - 30, 70, 180
    mx = max(max(weeks), 1)
    pts = [(x0 + (x1 - x0) * i / 51, y1 - (y1 - y0) * v / mx) for i, v in enumerate(weeks)]
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    b = [f'<path d="M{x0} {y1}H{x1}" stroke="{G}" stroke-opacity="0.3"/>',
         f'<polygon points="{x0},{y1} {line} {x1},{y1}" fill="url(#area)"/>',
         f'<polyline points="{line}" fill="none" stroke="{G}" stroke-width="2.5" stroke-linejoin="round" filter="url(#glow)"/>',
         f'<text x="{x0-8}" y="{y0+4}" class="d" font-size="11" text-anchor="end">{mx}</text>',
         f'<text x="{x0-8}" y="{y1+4}" class="d" font-size="11" text-anchor="end">0</text>',
         f'<text x="{x0}" y="{y1+22}" class="d" font-size="11">52 weeks ago</text>',
         f'<text x="{x1}" y="{y1+22}" class="d" font-size="11" text-anchor="end">this week</text>',
         f'<text x="{W/2}" y="56" class="l" font-size="12" text-anchor="middle">contributions per week</text>']
    return card(240, "tail -f ./activity.log", "\n".join(b), d.get("updated", "never"))


def main():
    os.makedirs(OUT, exist_ok=True)
    data = None if "--placeholder" in sys.argv else fetch()
    for name, fn in (("stats", stats_card), ("langs", langs_card), ("activity", activity_card)):
        with open(os.path.join(OUT, name + ".svg"), "w", encoding="utf-8") as f:
            f.write(fn(data))
    print("done:", "placeholder" if data is None else f"{data['total']} contributions")


if __name__ == "__main__":
    main()
