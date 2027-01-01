import base64
import html
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

USERNAME = os.environ.get("GH_USERNAME", "fathiralif")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
OUTPUT_PATH = "assets/telemetry.svg"

# Repo yang tidak dihitung ke statistik proyek/bahasa (huruf kecil)
EXCLUDE_REPOS = {
    USERNAME.lower(),
    # Contoh jika ingin menyembunyikan repo tugas lama:
    # "rpl_management-sistem-laundry",
}

# False = isi code cell .ipynb masuk ke bahasa kernelnya (mis. Python)
# True  = isi code cell .ipynb tetap ditampilkan sebagai "Notebook" (tanpa output/base64)
SPLIT_NOTEBOOK_AS_JUPYTER = False

# Bahasa tertentu yang ingin disembunyikan dari chart (opsional)
EXCLUDE_LANGS = set()

MAX_NOTEBOOKS_PER_REPO = 25
MAX_NOTEBOOK_BYTES = 20 * 1024 * 1024  # 20 MB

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
    "R": "#198CE7",
    "Julia": "#A270BA",
    "SQL": "#E38C00",
    "Other": "#64748b",
}

LANG_ALIASES = {
    "Jupyter Notebook": "Notebook",
}

KERNEL_LANG_MAP = {
    "python": "Python",
    "python3": "Python",
    "py": "Python",
    "r": "R",
    "julia": "Julia",
    "scala": "Scala",
    "javascript": "JavaScript",
    "typescript": "TypeScript",
    "go": "Go",
    "sql": "SQL",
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


def detect_notebook_language(nb: dict) -> str:
    meta = nb.get("metadata") or {}
    raw = (
        (meta.get("kernelspec") or {}).get("language")
        or (meta.get("language_info") or {}).get("name")
        or "python"
    )
    key = str(raw).strip().lower()
    if key in KERNEL_LANG_MAP:
        return KERNEL_LANG_MAP[key]
    if key.startswith("python"):
        return "Python"
    return str(raw).strip().title() or "Python"


def extract_notebook_code_bytes(nb: dict) -> int:
    total = 0
    for cell in nb.get("cells") or []:
        if not isinstance(cell, dict) or cell.get("cell_type") != "code":
            continue
        src = cell.get("source") or ""
        if isinstance(src, list):
            raw_text = "".join(str(x) for x in src)
        else:
            raw_text = str(src)
        code_lines = []
        for line in raw_text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith(("!", "%")):
                continue
            code_lines.append(line)
        if code_lines:
            total += len("\n".join(code_lines).encode("utf-8"))
    return total


def fetch_notebook_json(full_name: str, default_branch: str, path: str, blob_url: str, is_private: bool):
    branch_q = urllib.parse.quote(default_branch, safe="")
    path_q = urllib.parse.quote(path, safe="/")
    raw_url = f"https://raw.githubusercontent.com/{full_name}/{branch_q}/{path_q}"
    headers = {"User-Agent": f"{USERNAME}-profile-telemetry"}
    if is_private and TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    try:
        req = urllib.request.Request(raw_url, headers=headers)
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw_bytes = resp.read(MAX_NOTEBOOK_BYTES + 1)
        if len(raw_bytes) > MAX_NOTEBOOK_BYTES:
            return None
        return json.loads(raw_bytes.decode("utf-8", errors="replace"))
    except (urllib.error.URLError, TimeoutError, ValueError):
        pass

    if blob_url and TOKEN:
        try:
            blob = gh_get(blob_url)
            if blob.get("encoding") == "base64" and blob.get("content"):
                decoded = base64.b64decode(blob["content"]).decode("utf-8", errors="replace")
                return json.loads(decoded)
        except (urllib.error.URLError, TimeoutError, ValueError):
            pass
    return None


def fetch_language_stats(repos: list) -> dict:
    lang_bytes = {}
    notebooks_parsed = 0
    repos_with_code = 0

    for repo in repos:
        lang_url = repo.get("languages_url")
        if not lang_url:
            continue
        try:
            data = gh_get(lang_url)
        except (urllib.error.URLError, TimeoutError, ValueError):
            continue

        repo_langs = {}
        has_notebook = "Jupyter Notebook" in data

        for lang, size in data.items():
            if lang == "Jupyter Notebook" or lang in EXCLUDE_LANGS:
                continue
            if size > 0:
                repo_langs[lang] = repo_langs.get(lang, 0) + int(size)

        if has_notebook:
            full_name = repo.get("full_name") or f"{USERNAME}/{repo.get('name', '')}"
            default_branch = repo.get("default_branch") or "main"
            is_private = bool(repo.get("private", False))
            tree_url = (
                f"https://api.github.com/repos/{full_name}/git/trees/"
                f"{urllib.parse.quote(default_branch, safe='')}?recursive=1"
            )
            try:
                tree = gh_get(tree_url)
                nb_items = [
                    item
                    for item in tree.get("tree", [])
                    if item.get("type") == "blob"
                    and item.get("path", "").lower().endswith(".ipynb")
                    and ".ipynb_checkpoints/" not in item.get("path", "")
                    and int(item.get("size", 0)) <= MAX_NOTEBOOK_BYTES
                ][:MAX_NOTEBOOKS_PER_REPO]

                for item in nb_items:
                    nb = fetch_notebook_json(
                        full_name,
                        default_branch,
                        item["path"],
                        item.get("url", ""),
                        is_private,
                    )
                    if not isinstance(nb, dict):
                        continue
                    code_bytes = extract_notebook_code_bytes(nb)
                    if code_bytes > 0:
                        target_lang = (
                            "Jupyter Notebook"
                            if SPLIT_NOTEBOOK_AS_JUPYTER
                            else detect_notebook_language(nb)
                        )
                        if target_lang not in EXCLUDE_LANGS:
                            repo_langs[target_lang] = repo_langs.get(target_lang, 0) + code_bytes
                        notebooks_parsed += 1
            except (urllib.error.URLError, TimeoutError, ValueError):
                pass

        if repo_langs:
            repos_with_code += 1
            for lang, size in repo_langs.items():
                lang_bytes[lang] = lang_bytes.get(lang, 0) + size

    total_bytes = sum(lang_bytes.values())
    if not total_bytes:
        return {
            "rows": [],
            "notebooks_parsed": notebooks_parsed,
            "repos_with_code": repos_with_code,
        }

    sorted_langs = sorted(lang_bytes.items(), key=lambda x: x[1], reverse=True)
    if len(sorted_langs) > 5:
        top_items = sorted_langs[:4]
        other_bytes = sum(size for _, size in sorted_langs[4:])
        if other_bytes > 0:
            top_items.append(("Other", other_bytes))
    else:
        top_items = sorted_langs

    rows = [
        {"name": name, "pct": (size / total_bytes) * 100.0}
        for name, size in top_items
    ]
    return {
        "rows": rows,
        "notebooks_parsed": notebooks_parsed,
        "repos_with_code": repos_with_code,
    }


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

    lang_data = fetch_language_stats(ranked_repos)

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
        "lang_data": lang_data,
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


def render_languages(lang_data: dict) -> str:
    rows = lang_data["rows"]
    nb_count = lang_data["notebooks_parsed"]
    repo_count = lang_data["repos_with_code"]

    if nb_count > 0:
        footer_note = (
            f"code only · {nb_count} .ipynb parsed"
            if SPLIT_NOTEBOOK_AS_JUPYTER
            else f"excl. .ipynb outputs · {nb_count} nb parsed"
        )
    else:
        footer_note = "source bytes · non-fork"

    repo_label = f"{repo_count} {'repo' if repo_count == 1 else 'repos'}"
    footer_svg = (
        f'<line x1="508" y1="281" x2="794" y2="281" stroke="#162228" stroke-width="1"/>'
        f'<text x="508" y="295" fill="#64748b" font-family="{FONT}" font-size="8.5">'
        f'{html.escape(footer_note)}</text>'
        f'<text x="794" y="295" text-anchor="end" fill="#94a3b8" font-family="{FONT}" font-size="8.5">'
        f'{html.escape(repo_label)}</text>'
    )

    if not rows:
        return (
            f'<text x="651" y="232" text-anchor="middle" fill="#64748b" '
            f'font-family="{FONT}" font-size="11">No language data yet</text>\n  '
            f'{footer_svg}'
        )

    # Stacked proportion bar
    bar_segments = []
    cursor = 508.0
    for idx, row in enumerate(rows):
        color = LANG_COLORS.get(row["name"], "#4ade80")
        if idx == len(rows) - 1:
            seg_w = max(0.0, 794.0 - cursor)
        else:
            seg_w = max(0.0, (286.0 * row["pct"]) / 100.0)
        bar_segments.append(
            f'<rect x="{cursor:.2f}" y="163" width="{seg_w:.2f}" height="8" fill="{color}"/>'
        )
        cursor += seg_w

    stacked_svg = (
        '<rect x="508" y="163" width="286" height="8" rx="4" fill="#162228"/>'
        '<g clip-path="url(#lang-bar-clip)">'
        + "".join(bar_segments)
        + "</g>"
    )

    # Vertical spacing adapted to row count (up to 5)
    if len(rows) >= 5:
        start_y, step = 191, 20
    elif len(rows) == 4:
        start_y, step = 196, 23
    else:
        start_y, step = 204, 25

    row_elements = []
    for idx, row in enumerate(rows):
        y = start_y + idx * step
        raw_name = row["name"]
        display_name = truncate(LANG_ALIASES.get(raw_name, raw_name), 12)
        color = LANG_COLORS.get(raw_name, "#4ade80")
        pct = row["pct"]
        pct_str = "<0.1%" if 0 < pct < 0.05 else f"{pct:.1f}%"
        fill_w = max(3.0, min(132.0, (132.0 * pct) / 100.0))

        row_elements.append(
            f'<circle cx="512" cy="{y - 3.5}" r="3.5" fill="{color}"/>'
            f'<text x="522" y="{y}" fill="#e2e8f0" font-family="{FONT}" font-size="10.5">'
            f'{html.escape(display_name)}</text>'
            f'<rect x="612" y="{y - 6.5}" width="132" height="6" rx="3" fill="#162228"/>'
            f'<rect x="612" y="{y - 6.5}" width="{fill_w:.2f}" height="6" rx="3" fill="{color}"/>'
            f'<text x="794" y="{y}" text-anchor="end" fill="#94a3b8" font-family="{FONT}" font-size="10">'
            f'{html.escape(pct_str)}</text>'
        )

    return "\n  ".join([stacked_svg] + row_elements + [footer_svg])


def render_svg(stats: dict) -> str:
    heatmap_svg = render_heatmap(stats["weeks"])
    languages_svg = render_languages(stats["lang_data"])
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
  <defs>
    <clipPath id="lang-bar-clip">
      <rect x="508" y="163" width="286" height="8" rx="4"/>
    </clipPath>
  </defs>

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

  <!-- Top Languages Card -->
  <rect x="490" y="134" width="322" height="170" rx="8" fill="#0f181c" stroke="#1a2f2a" stroke-width="1"/>
  <text x="508" y="153" fill="#64748b" font-family="{FONT}" font-size="9.5" letter-spacing="1.1">TOP LANGUAGES</text>
  <text x="794" y="153" text-anchor="end" fill="#4ade80" font-family="{FONT}" font-size="9">code only</text>
  {languages_svg}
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