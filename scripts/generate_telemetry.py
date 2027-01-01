import html
import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

USERNAME = os.environ.get("GH_USERNAME", "fathiralif")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
OUTPUT_PATH = "assets/telemetry.svg"

# Repo yang tidak ingin dimunculkan di panel RECENT REPOSITORIES
EXCLUDE_REPOS = {
    USERNAME.lower(),
    # Tambahkan nama repo lain (huruf kecil) di sini jika perlu, contoh:
    # "tugas-lama-php",
}

FONT = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
MONTHS = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

LANG_COLORS = {
    "Python": "#3572A5",
    "Jupyter Notebook": "#DA5B0B",
    "TypeScript": "#3178C6",
    "JavaScript": "#F1E05A",
    "HTML": "#E34C26",
    "CSS": "#663399",
    "C++": "#F34B7D",
    "C": "#555555",
    "Java": "#B07219",
    "PHP": "#4F5D95",
    "Go": "#00ADD8",
    "Shell": "#89E051",
    "Dockerfile": "#384D54",
    "Kotlin": "#A97BFF",
    "Dart": "#00B4AB",
}

LANG_ALIASES = {
    "Jupyter Notebook": "Notebook",
}

HEATMAP_COLORS = [
    "#141d21",  # level 0
    "#134e3a",  # level 1
    "#168055",  # level 2
    "#22c55e",  # level 3
    "#4ade80",  # level 4
]


def truncate(text: str, limit: int) -> str:
    clean = " ".join((text or "").strip().split())
    return clean if len(clean) <= limit else clean[: limit - 1].rstrip() + "…"


def parse_iso(iso_str: str) -> datetime:
    return datetime.fromisoformat(iso_str.replace("Z", "+00:00"))


def format_relative_time(iso_str: str, now: datetime) -> str:
    if not iso_str:
        return "—"
    dt = parse_iso(iso_str)
    secs = max(0, int((now - dt).total_seconds()))
    if secs < 3600:
        return "<1h ago"
    if secs < 86400:
        return f"{secs // 3600}h ago"
    if secs < 86400 * 30:
        return f"{secs // 86400}d ago"
    if secs < 86400 * 365:
        return f"{MONTHS[dt.month]} {dt.day}"
    return f"{MONTHS[dt.month]} {dt.year}"


def gh_get(url: str):
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{USERNAME}-profile-telemetry",
    }
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_contributions_graphql():
    if not TOKEN:
        return None
    query = """
    query($login: String!) {
      user(login: $login) {
        contributionsCollection {
          contributionCalendar {
            totalContributions
            weeks {
              contributionDays {
                date
                contributionCount
              }
            }
          }
        }
      }
    }
    """
    payload = json.dumps({"query": query, "variables": {"login": USERNAME}}).encode("utf-8")
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {TOKEN}",
        "Content-Type": "application/json",
        "User-Agent": f"{USERNAME}-profile-telemetry",
    }
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if data.get("errors"):
            return None
        cal = data["data"]["user"]["contributionsCollection"]["contributionCalendar"]
        weeks = []
        for w in cal.get("weeks", []):
            days = [
                {"date": d["date"], "count": int(d.get("contributionCount", 0))}
                for d in w.get("contributionDays", [])
            ]
            if days:
                weeks.append(days)
        return int(cal.get("totalContributions", 0)), weeks
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, TypeError):
        return None


def fetch_contributions_fallback(now: datetime):
    day_counts = {}
    for page in range(1, 4):
        try:
            events = gh_get(
                f"https://api.github.com/users/{USERNAME}/events/public?per_page=100&page={page}"
            )
        except (urllib.error.URLError, TimeoutError, ValueError):
            break
        if not events:
            break
        for ev in events:
            created = ev.get("created_at")
            if not created:
                continue
            day_str = created[:10]
            day_counts[day_str] = day_counts.get(day_str, 0) + 1
        if len(events) < 100:
            break

    today = now.date()
    days_since_sunday = (today.weekday() + 1) % 7
    this_sunday = today - timedelta(days=days_since_sunday)
    start_date = this_sunday - timedelta(weeks=25)

    weeks = []
    for w_idx in range(26):
        week = []
        for d_idx in range(7):
            d = start_date + timedelta(days=w_idx * 7 + d_idx)
            if d > today:
                break
            d_str = d.isoformat()
            week.append({"date": d_str, "count": day_counts.get(d_str, 0)})
        if week:
            weeks.append(week)

    total = sum(day_counts.values())
    return total, weeks


def compute_streaks(all_days: list) -> tuple[int, int]:
    longest = 0
    run = 0
    for d in all_days:
        if d["count"] > 0:
            run += 1
            if run > longest:
                longest = run
        else:
            run = 0

    current = 0
    if all_days:
        idx = len(all_days) - 1
        if all_days[idx]["count"] == 0:
            idx -= 1
        while idx >= 0 and all_days[idx]["count"] > 0:
            current += 1
            idx -= 1
    return current, longest


def fetch_repos():
    repos = []
    page = 1
    while True:
        batch = gh_get(
            f"https://api.github.com/users/{USERNAME}/repos?type=owner&per_page=100&page={page}"
        )
        if not batch:
            break
        repos.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return repos


def fetch_profile_stats() -> dict:
    now = datetime.now(timezone.utc)
    repos = fetch_repos()

    non_fork = [r for r in repos if not r.get("fork", False)]
    project_repos = [
        r for r in non_fork if (r.get("name") or "").lower() not in EXCLUDE_REPOS
    ]
    ranked_repos = project_repos if project_repos else non_fork
    ranked_repos.sort(key=lambda r: r.get("pushed_at") or "", reverse=True)

    active_90d = 0
    for r in ranked_repos:
        pushed = r.get("pushed_at")
        if pushed and (now - parse_iso(pushed)).days <= 90:
            active_90d += 1

    last_push_iso = ranked_repos[0].get("pushed_at") if ranked_repos else ""
    kpi3_val = format_relative_time(last_push_iso, now)
    kpi3_sub = (
        f"{active_90d} active (90d)"
        if active_90d > 0
        else f"{len(ranked_repos)} repos"
    )

    gql = fetch_contributions_graphql()
    is_fallback = gql is None
    if not is_fallback:
        total_contrib, full_weeks = gql
        kpi1_label = "CONTRIBUTIONS (1Y)"
    else:
        total_contrib, full_weeks = fetch_contributions_fallback(now)
        kpi1_label = "PUBLIC EVENTS (90D)"

    weeks_26 = full_weeks[-26:]
    all_days = [d for w in full_weeks for d in w]
    active_26w = sum(1 for w in weeks_26 for d in w if d["count"] > 0)
    current_streak, longest_streak = compute_streaks(all_days)

    kpi1_sub = f"{active_26w} days (26w)"
    if current_streak > 0:
        kpi2_label = "CURRENT STREAK"
        kpi2_val = f"{current_streak}d"
        kpi2_sub = f"best: {longest_streak}d"
    else:
        kpi2_label = "ACTIVE DAYS (26W)"
        kpi2_val = str(active_26w)
        kpi2_sub = f"best streak: {longest_streak}d" if longest_streak > 0 else "last 6 months"

    recent_repos = []
    for r in ranked_repos[:4]:
        raw_lang = r.get("language") or "Code"
        recent_repos.append(
            {
                "name": r.get("name") or "untitled",
                "lang_raw": raw_lang,
                "lang_display": LANG_ALIASES.get(raw_lang, raw_lang),
                "description": r.get("description") or "",
                "pushed_rel": format_relative_time(r.get("pushed_at") or "", now),
            }
        )

    return {
        "updated": now.strftime("%Y-%m-%d UTC"),
        "kpi1_label": kpi1_label,
        "kpi1_val": f"{total_contrib:,}",
        "kpi1_sub": kpi1_sub,
        "kpi2_label": kpi2_label,
        "kpi2_val": kpi2_val,
        "kpi2_sub": kpi2_sub,
        "kpi3_val": kpi3_val,
        "kpi3_sub": kpi3_sub,
        "weeks": weeks_26,
        "recent_repos": recent_repos,
        "is_fallback": is_fallback,
    }


def heat_color(count: int, max_count: int) -> str:
    if count <= 0:
        return HEATMAP_COLORS[0]
    scale = max(max_count, 4)
    ratio = count / scale
    if ratio <= 0.25:
        return HEATMAP_COLORS[1]
    if ratio <= 0.50:
        return HEATMAP_COLORS[2]
    if ratio <= 0.75:
        return HEATMAP_COLORS[3]
    return HEATMAP_COLORS[4]


def render_heatmap(weeks: list) -> str:
    max_count = max((d["count"] for w in weeks for d in w), default=0)
    month_elements = []
    cell_elements = []

    prev_ym = None
    last_label_x = -999
    for w_idx, week in enumerate(weeks):
        if not week:
            continue
        x = 46 + w_idx * 16
        ym = week[0]["date"][:7]

        # Skip label di kolom paling awal kalau bulan langsung berganti minggu berikutnya
        skip_first_week = (
            w_idx == 0
            and len(weeks) > 1
            and weeks[1]
            and weeks[1][0]["date"][:7] != ym
        )
        if ym != prev_ym and not skip_first_week and (x - last_label_x) >= 32 and x <= 436:
            m_idx = int(week[0]["date"][5:7])
            month_elements.append(
                f'<text x="{x}" y="170" fill="#64748b" font-family="{FONT}" font-size="9">'
                f'{MONTHS[m_idx]}</text>'
            )
            last_label_x = x
            prev_ym = ym

        for d_idx, day in enumerate(week[:7]):
            y = 178 + d_idx * 16
            color = heat_color(day["count"], max_count)
            cnt = day["count"]
            label = f"{day['date']}: {cnt} {'activity' if cnt == 1 else 'activities'}"
            cell_elements.append(
                f'<rect x="{x}" y="{y}" width="12" height="12" rx="2.5" fill="{color}">'
                f'<title>{html.escape(label)}</title></rect>'
            )

    return "\n  ".join(month_elements + cell_elements)


def render_recent_repos(repos: list) -> str:
    if not repos:
        return (
            f'<text x="651" y="236" text-anchor="middle" fill="#64748b" '
            f'font-family="{FONT}" font-size="11">No recent project repos yet</text>'
        )

    items = []
    for idx, repo in enumerate(repos):
        y = 180 + idx * 32
        dot_color = LANG_COLORS.get(repo["lang_raw"], "#4ade80")
        name = truncate(repo["name"], 24)
        sub_raw = (
            f"{repo['lang_display']} · {repo['description']}"
            if repo["description"]
            else repo["lang_display"]
        )
        sub = truncate(sub_raw, 36)

        items.append(
            f'<circle cx="512" cy="{y - 4}" r="3.5" fill="{dot_color}"/>'
            f'<text x="522" y="{y}" fill="#e2e8f0" font-family="{FONT}" '
            f'font-size="11" font-weight="600">{html.escape(name)}</text>'
            f'<text x="794" y="{y}" text-anchor="end" fill="#64748b" '
            f'font-family="{FONT}" font-size="10">{html.escape(repo["pushed_rel"])}</text>'
            f'<text x="522" y="{y + 12}" fill="#64748b" font-family="{FONT}" '
            f'font-size="9.5">{html.escape(sub)}</text>'
        )
        if idx < len(repos) - 1:
            sep_y = y + 19
            items.append(
                f'<line x1="508" y1="{sep_y}" x2="794" y2="{sep_y}" '
                f'stroke="#162228" stroke-width="1"/>'
            )

    return "\n  ".join(items)


def render_svg(stats: dict) -> str:
    heatmap_svg = render_heatmap(stats["weeks"])
    repos_svg = render_recent_repos(stats["recent_repos"])
    legend_rects = "\n  ".join(
        f'<rect x="{368 + i * 12}" y="144" width="9" height="9" rx="2" fill="{c}"/>'
        for i, c in enumerate(HEATMAP_COLORS)
    )
    cadence_title = (
        "ACTIVITY CADENCE · 26W"
        if stats["is_fallback"]
        else "CONTRIBUTION CADENCE · 26W"
    )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="840" height="326" viewBox="0 0 840 326" role="img" aria-label="Activity Telemetry for {html.escape(USERNAME)}">
  <rect x="1" y="1" width="838" height="324" rx="12" fill="#0b1114" stroke="#1d332d" stroke-width="1"/>

  <!-- Header -->
  <circle cx="32" cy="29" r="3.5" fill="#4ade80"/>
  <text x="44" y="33" font-family="{FONT}" font-size="12" letter-spacing="0.6">
    <tspan fill="#f8fafc" font-weight="700">{html.escape(USERNAME)}</tspan><tspan fill="#64748b"> / activity telemetry</tspan>
  </text>
  <text x="812" y="33" text-anchor="end" fill="#64748b" font-family="{FONT}" font-size="10.5">
    Updated {html.escape(stats["updated"])}
  </text>
  <line x1="28" y1="48" x2="812" y2="48" stroke="#1a262c" stroke-width="1"/>

  <!-- KPI Row -->
  <rect x="28" y="62" width="252" height="58" rx="8" fill="#0f181c" stroke="#1a2f2a" stroke-width="1"/>
  <text x="46" y="82" fill="#64748b" font-family="{FONT}" font-size="9.5" letter-spacing="1.1">{html.escape(stats["kpi1_label"])}</text>
  <text x="46" y="107" fill="#f8fafc" font-family="{FONT}" font-size="20" font-weight="700">{html.escape(stats["kpi1_val"])}</text>
  <text x="262" y="106" text-anchor="end" fill="#4ade80" font-family="{FONT}" font-size="9.5">{html.escape(stats["kpi1_sub"])}</text>

  <rect x="294" y="62" width="252" height="58" rx="8" fill="#0f181c" stroke="#1a2f2a" stroke-width="1"/>
  <text x="312" y="82" fill="#64748b" font-family="{FONT}" font-size="9.5" letter-spacing="1.1">{html.escape(stats["kpi2_label"])}</text>
  <text x="312" y="107" fill="#f8fafc" font-family="{FONT}" font-size="20" font-weight="700">{html.escape(stats["kpi2_val"])}</text>
  <text x="528" y="106" text-anchor="end" fill="#64748b" font-family="{FONT}" font-size="9.5">{html.escape(stats["kpi2_sub"])}</text>

  <rect x="560" y="62" width="252" height="58" rx="8" fill="#0f181c" stroke="#1a2f2a" stroke-width="1"/>
  <text x="578" y="82" fill="#64748b" font-family="{FONT}" font-size="9.5" letter-spacing="1.1">LAST PROJECT PUSH</text>
  <text x="578" y="107" fill="#f8fafc" font-family="{FONT}" font-size="20" font-weight="700">{html.escape(stats["kpi3_val"])}</text>
  <text x="794" y="106" text-anchor="end" fill="#64748b" font-family="{FONT}" font-size="9.5">{html.escape(stats["kpi3_sub"])}</text>

  <!-- Heatmap Card -->
  <rect x="28" y="134" width="448" height="170" rx="8" fill="#0f181c" stroke="#1a2f2a" stroke-width="1"/>
  <text x="46" y="153" fill="#64748b" font-family="{FONT}" font-size="9.5" letter-spacing="1.1">{cadence_title}</text>
  <text x="362" y="152" text-anchor="end" fill="#64748b" font-family="{FONT}" font-size="9">Less</text>
  {legend_rects}
  <text x="458" y="152" text-anchor="end" fill="#64748b" font-family="{FONT}" font-size="9">More</text>
  {heatmap_svg}

  <!-- Recent Repositories Card -->
  <rect x="490" y="134" width="322" height="170" rx="8" fill="#0f181c" stroke="#1a2f2a" stroke-width="1"/>
  <text x="508" y="153" fill="#64748b" font-family="{FONT}" font-size="9.5" letter-spacing="1.1">RECENT REPOSITORIES</text>
  <text x="794" y="153" text-anchor="end" fill="#4ade80" font-family="{FONT}" font-size="9">non-fork</text>
  <line x1="508" y1="165" x2="794" y2="165" stroke="#162228" stroke-width="1"/>
  {repos_svg}
</svg>
"""


def main():
    stats = fetch_profile_stats()
    out_dir = os.path.dirname(OUTPUT_PATH)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        f.write(render_svg(stats))


if __name__ == "__main__":
    main()
