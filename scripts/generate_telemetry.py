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

# Pilihan panel kiri: "weekly_trend" | "monthly" | "weekday"
LEFT_PANEL_MODE = "weekly_trend"

# Ubah ke False jika ingin menghapus stacked bar warna di bawah TOP LANGUAGES
SHOW_STACKED_BAR = True

# Repo teman / kolaborasi yang ikut dihitung ke TOP LANGUAGES (format: "owner/repo")
EXTRA_REPOS = [
    "Gorlock3/Deteksi-tahun-produksi-meteran-pln",
]

# True = otomatis tarik repo luar tempat kamu pernah commit / PR (via GraphQL)
AUTO_INCLUDE_CONTRIBUTED = True
MAX_CONTRIBUTED_REPOS = 100

# True = aktivitas push di EXTRA_REPOS ikut dihitung di KPI LAST PROJECT PUSH
INCLUDE_EXTRA_IN_LAST_PUSH = False

# Repo yang tidak dihitung (huruf kecil; bisa "nama-repo" atau "owner/nama-repo")
EXCLUDE_REPOS = {
    USERNAME.lower(),
    # Contoh: masukkan nama lengkap repo PHP tugas lama di sini jika ingin disembunyikan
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
DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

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


def gh_graphql(query: str, variables: dict):
    if not TOKEN:
        return None
    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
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
        return data.get("data")
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, TypeError):
        return None


def fetch_contributions_graphql():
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
    data = gh_graphql(query, {"login": USERNAME})
    if not data:
        return None
    try:
        cal = data["user"]["contributionsCollection"]["contributionCalendar"]
        weeks = []
        for w in cal.get("weeks", []):
            days = [
                {"date": d["date"], "count": int(d.get("contributionCount", 0))}
                for d in w.get("contributionDays", [])
            ]
            if days:
                weeks.append(days)
        return int(cal.get("totalContributions", 0)), weeks
    except (KeyError, TypeError, ValueError):
        return None


def fetch_contributed_repos_graphql() -> list:
    query = """
    query($login: String!, $limit: Int!) {
      user(login: $login) {
        repositoriesContributedTo(
          first: $limit
          contributionTypes: [COMMIT, PULL_REQUEST]
          includeUserRepositories: false
          orderBy: {field: PUSHED_AT, direction: DESC}
        ) {
          nodes {
            name
            nameWithOwner
            isPrivate
            isFork
            pushedAt
            defaultBranchRef {
              name
            }
          }
        }
      }
    }
    """
    data = gh_graphql(query, {"login": USERNAME, "limit": MAX_CONTRIBUTED_REPOS})
    if not data:
        return []
    nodes = (
        (data.get("user") or {})
        .get("repositoriesContributedTo", {})
        .get("nodes")
        or []
    )
    results = []
    for node in nodes:
        if not node or not node.get("nameWithOwner"):
            continue
        full_name = node["nameWithOwner"]
        owner, repo_name = full_name.split("/", 1)
        owner_q = urllib.parse.quote(owner, safe="")
        repo_q = urllib.parse.quote(repo_name, safe="")
        results.append(
            {
                "name": node.get("name") or repo_name,
                "full_name": full_name,
                "default_branch": (node.get("defaultBranchRef") or {}).get("name") or "main",
                "private": bool(node.get("isPrivate", False)),
                "fork": bool(node.get("isFork", False)),
                "pushed_at": node.get("pushedAt") or "",
                "languages_url": f"https://api.github.com/repos/{owner_q}/{repo_q}/languages",
            }
        )
    return results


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


def fetch_extra_repos(seen_full_names: set, excluded: set) -> list:
    extra_repos = []

    for slug in EXTRA_REPOS:
        clean = slug.strip().strip("/")
        if not clean or "/" not in clean:
            continue
        owner, repo_name = clean.split("/", 1)
        if not owner or not repo_name:
            continue
        full_lower = f"{owner}/{repo_name}".lower()
        if full_lower in seen_full_names or full_lower in excluded:
            continue
        owner_q = urllib.parse.quote(owner, safe="")
        repo_q = urllib.parse.quote(repo_name, safe="")
        try:
            repo_obj = gh_get(f"https://api.github.com/repos/{owner_q}/{repo_q}")
        except (urllib.error.URLError, TimeoutError, ValueError):
            continue
        if isinstance(repo_obj, dict) and repo_obj.get("full_name"):
            resolved_lower = repo_obj["full_name"].lower()
            if resolved_lower not in seen_full_names and resolved_lower not in excluded:
                extra_repos.append(repo_obj)
                seen_full_names.add(resolved_lower)

    if AUTO_INCLUDE_CONTRIBUTED:
        for repo_obj in fetch_contributed_repos_graphql():
            resolved_lower = repo_obj["full_name"].lower()
            name_lower = repo_obj["name"].lower()
            if (
                resolved_lower in seen_full_names
                or resolved_lower in excluded
                or name_lower in excluded
                or repo_obj.get("fork", False)
            ):
                continue
            extra_repos.append(repo_obj)
            seen_full_names.add(resolved_lower)

    return extra_repos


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
        raw_text = "".join(str(x) for x in src) if isinstance(src, list) else str(src)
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
            except (urllib.error.URLError, TimeoutError, ValueError):
                pass

        if repo_langs:
            repos_with_code += 1
            for lang, size in repo_langs.items():
                lang_bytes[lang] = lang_bytes.get(lang, 0) + size

    total_bytes = sum(lang_bytes.values())
    if not total_bytes:
        return {"rows": [], "repos_with_code": repos_with_code}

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
    return {"rows": rows, "repos_with_code": repos_with_code}


def fetch_profile_stats() -> dict:
    now = datetime.now(timezone.utc)
    repos = fetch_repos()
    excluded = {x.strip().lower() for x in EXCLUDE_REPOS}

    non_fork = [r for r in repos if not r.get("fork", False)]
    project_repos = [
        r
        for r in non_fork
        if (r.get("name") or "").lower() not in excluded
        and (r.get("full_name") or "").lower() not in excluded
    ]
    ranked_repos = project_repos if project_repos else non_fork
    ranked_repos.sort(key=lambda r: r.get("pushed_at") or "", reverse=True)

    seen_full_names = {
        (r.get("full_name") or f"{USERNAME}/{r.get('name', '')}").lower()
        for r in ranked_repos
    }
    extra_repos = fetch_extra_repos(seen_full_names, excluded)

    activity_repos = list(ranked_repos)
    if INCLUDE_EXTRA_IN_LAST_PUSH and extra_repos:
        activity_repos.extend(extra_repos)
        activity_repos.sort(key=lambda r: r.get("pushed_at") or "", reverse=True)

    active_90d = 0
    for r in activity_repos:
        pushed = r.get("pushed_at")
        if pushed and (now - parse_iso(pushed)).days <= 90:
            active_90d += 1

    last_push_iso = activity_repos[0].get("pushed_at") if activity_repos else ""
    kpi3_val = format_relative_time(last_push_iso, now)
    kpi3_sub = (
        f"{active_90d} active (90d)"
        if active_90d > 0
        else f"{len(activity_repos)} repos"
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

    lang_repos = list(ranked_repos) + extra_repos
    lang_data = fetch_language_stats(lang_repos)

    return {
        "updated": now.strftime("%Y-%m-%d UTC"),
        "today_date": now.strftime("%Y-%m-%d"),
        "kpi1_label": kpi1_label,
        "kpi1_val": f"{total_contrib:,}",
        "kpi1_sub": kpi1_sub,
        "kpi2_label": kpi2_label,
        "kpi2_val": kpi2_val,
        "kpi2_sub": kpi2_sub,
        "kpi3_val": kpi3_val,
        "kpi3_sub": kpi3_sub,
        "weeks": weeks_26,
        "all_days": all_days,
        "lang_data": lang_data,
        "is_fallback": is_fallback,
    }


def render_weekly_trend(weeks: list, is_fallback: bool) -> tuple[str, str, str]:
    title = "WEEKLY ACTIVITY · 26W" if is_fallback else "WEEKLY VELOCITY · 26W"
    if not weeks:
        return (
            title,
            "",
            f'<text x="252" y="230" text-anchor="middle" fill="#64748b" '
            f'font-family="{FONT}" font-size="11">No activity data yet</text>',
        )

    totals = [sum(d["count"] for d in w) for w in weeks]
    n = len(weeks)
    avg_wk = sum(totals) / n
    peak = max(totals)
    subtitle = f"avg {avg_wk:.1f}/wk · peak {peak}"

    xs = [252.0] if n == 1 else [48.0 + (408.0 * i) / (n - 1) for i in range(n)]
    max_val = max(peak, 4)
    ys = [268.0 - (v / max_val) * 80.0 for v in totals]

    elements = [
        '<line x1="46" y1="182" x2="458" y2="182" stroke="#162228" stroke-width="1"/>',
        '<line x1="46" y1="225" x2="458" y2="225" stroke="#162228" stroke-width="1" stroke-dasharray="3,3"/>',
        '<line x1="46" y1="268" x2="458" y2="268" stroke="#1f3138" stroke-width="1"/>',
    ]

    if n >= 2:
        line_parts = [f"M {xs[0]:.2f} {ys[0]:.2f}"]
        for i in range(1, n):
            cx = (xs[i - 1] + xs[i]) / 2.0
            line_parts.append(
                f"C {cx:.2f} {ys[i - 1]:.2f}, {cx:.2f} {ys[i]:.2f}, {xs[i]:.2f} {ys[i]:.2f}"
            )
        line_d = " ".join(line_parts)
        area_d = f"{line_d} L {xs[-1]:.2f} 268.00 L {xs[0]:.2f} 268.00 Z"
        elements.append(f'<path d="{area_d}" fill="url(#velocity-grad)"/>')
        elements.append(
            f'<path d="{line_d}" fill="none" stroke="#4ade80" stroke-width="2" '
            f'stroke-linejoin="round" stroke-linecap="round"/>'
        )
    else:
        elements.append(f'<circle cx="{xs[0]:.2f}" cy="{ys[0]:.2f}" r="3.5" fill="#4ade80"/>')

    if peak > 0:
        p_idx = totals.index(peak)
        px, py = xs[p_idx], ys[p_idx]
        anchor = "start" if px < 72 else ("end" if px > 432 else "middle")
        elements.append(
            f'<line x1="{px:.2f}" y1="{py:.2f}" x2="{px:.2f}" y2="268" '
            f'stroke="#4ade80" stroke-opacity="0.24" stroke-width="1" stroke-dasharray="2,2"/>'
            f'<circle cx="{px:.2f}" cy="{py:.2f}" r="6" fill="#4ade80" fill-opacity="0.18"/>'
            f'<circle cx="{px:.2f}" cy="{py:.2f}" r="3" fill="#4ade80"/>'
            f'<text x="{px:.2f}" y="{py - 10:.2f}" text-anchor="{anchor}" fill="#4ade80" '
            f'font-family="{FONT}" font-size="9" font-weight="600">{peak}</text>'
        )

    if n >= 2 and totals[-1] > 0 and (peak == 0 or (n - 1) != totals.index(peak)):
        elements.append(
            f'<circle cx="{xs[-1]:.2f}" cy="{ys[-1]:.2f}" r="2.8" '
            f'fill="#0f181c" stroke="#4ade80" stroke-width="1.5"/>'
        )

    prev_ym = None
    last_label_x = -999.0
    for i, w in enumerate(weeks):
        if not w:
            continue
        ym = w[0]["date"][:7]
        skip_first = i == 0 and n > 1 and weeks[1] and weeks[1][0]["date"][:7] != ym
        if ym != prev_ym and not skip_first and (xs[i] - last_label_x) >= 42 and xs[i] <= 440:
            m_idx = int(w[0]["date"][5:7])
            elements.append(
                f'<text x="{xs[i]:.2f}" y="287" text-anchor="middle" fill="#64748b" '
                f'font-family="{FONT}" font-size="9">{MONTHS[m_idx]}</text>'
            )
            last_label_x = xs[i]
            prev_ym = ym

    return title, subtitle, "\n  ".join(elements)


def render_monthly_bars(all_days: list, today_date: str) -> tuple[str, str, str]:
    title = "MONTHLY OUTPUT · 6M"
    month_totals = {}
    for d in all_days:
        ym = d["date"][:7]
        month_totals[ym] = month_totals.get(ym, 0) + d["count"]

    anchor = all_days[-1]["date"] if all_days else today_date
    y_cur, m_cur = int(anchor[:4]), int(anchor[5:7])
    buckets = []
    for _ in range(6):
        buckets.append((y_cur, m_cur))
        m_cur -= 1
        if m_cur == 0:
            m_cur = 12
            y_cur -= 1
    buckets.reverse()

    vals = [month_totals.get(f"{yy:04d}-{mm:02d}", 0) for yy, mm in buckets]
    total_6m = sum(vals)
    max_val = max(vals, default=0)
    scale = max(max_val, 1)
    subtitle = f"total {total_6m:,}"

    elements = [
        '<line x1="46" y1="268" x2="458" y2="268" stroke="#1f3138" stroke-width="1"/>',
    ]

    x0, slot_w, bar_w = 54.0, 66.0, 36.0
    for i, ((_, mm), val) in enumerate(zip(buckets, vals)):
        bar_x = x0 + i * slot_w + (slot_w - bar_w) / 2.0
        cx = bar_x + bar_w / 2.0
        bar_h = 3.0 if val == 0 else max(6.0, (val / scale) * 76.0)
        bar_y = 268.0 - bar_h
        is_peak = val > 0 and val == max_val
        fill = "#4ade80" if is_peak else ("#1d8a5b" if val > 0 else "#1a262c")
        val_fill = "#f8fafc" if is_peak else ("#94a3b8" if val > 0 else "#475569")
        fw = "700" if is_peak else "400"

        elements.append(
            f'<rect x="{bar_x:.2f}" y="{bar_y:.2f}" width="{bar_w:.2f}" height="{bar_h:.2f}" rx="4" fill="{fill}"/>'
            f'<text x="{cx:.2f}" y="{bar_y - 7:.2f}" text-anchor="middle" fill="{val_fill}" '
            f'font-family="{FONT}" font-size="9.5" font-weight="{fw}">{val}</text>'
            f'<text x="{cx:.2f}" y="287" text-anchor="middle" fill="#64748b" '
            f'font-family="{FONT}" font-size="9">{MONTHS[mm]}</text>'
        )

    return title, subtitle, "\n  ".join(elements)


def render_weekday_bars(all_days: list, is_fallback: bool) -> tuple[str, str, str]:
    title = "ACTIVITY RHYTHM · 90D" if is_fallback else "CODING RHYTHM · 1Y"
    counts = [0] * 7
    for d in all_days:
        wd = datetime.fromisoformat(d["date"]).weekday()
        counts[wd] += d["count"]

    total = sum(counts)
    max_val = max(counts, default=0)
    scale = max(max_val, 1)

    if total > 0:
        wkdy_pct = round(sum(counts[:5]) / total * 100)
        peak_day = DAY_NAMES[counts.index(max_val)]
        subtitle = f"wkdy {wkdy_pct}% · peak {peak_day}"
    else:
        subtitle = "no activity"

    elements = [
        '<line x1="46" y1="268" x2="458" y2="268" stroke="#1f3138" stroke-width="1"/>',
    ]

    x0, slot_w, bar_w = 50.0, 57.7, 30.0
    for i, (day_label, val) in enumerate(zip(DAY_NAMES, counts)):
        bar_x = x0 + i * slot_w + (slot_w - bar_w) / 2.0
        cx = bar_x + bar_w / 2.0
        bar_h = 3.0 if val == 0 else max(6.0, (val / scale) * 76.0)
        bar_y = 268.0 - bar_h
        is_peak = val > 0 and val == max_val
        fill = "#4ade80" if is_peak else ("#1d8a5b" if val > 0 else "#1a262c")
        val_fill = "#f8fafc" if is_peak else ("#94a3b8" if val > 0 else "#475569")
        fw = "700" if is_peak else "400"

        elements.append(
            f'<rect x="{bar_x:.2f}" y="{bar_y:.2f}" width="{bar_w:.2f}" height="{bar_h:.2f}" rx="4" fill="{fill}"/>'
            f'<text x="{cx:.2f}" y="{bar_y - 7:.2f}" text-anchor="middle" fill="{val_fill}" '
            f'font-family="{FONT}" font-size="9.5" font-weight="{fw}">{val}</text>'
            f'<text x="{cx:.2f}" y="287" text-anchor="middle" fill="#64748b" '
            f'font-family="{FONT}" font-size="9">{day_label}</text>'
        )

    return title, subtitle, "\n  ".join(elements)


def render_left_panel(stats: dict) -> tuple[str, str, str]:
    if LEFT_PANEL_MODE == "monthly":
        return render_monthly_bars(stats["all_days"], stats["today_date"])
    if LEFT_PANEL_MODE == "weekday":
        return render_weekday_bars(stats["all_days"], stats["is_fallback"])
    return render_weekly_trend(stats["weeks"], stats["is_fallback"])


def render_languages(lang_data: dict) -> tuple[str, str]:
    rows = lang_data["rows"]
    repo_count = lang_data["repos_with_code"]
    repo_label = f"{repo_count} {'repo' if repo_count == 1 else 'repos'}" if repo_count else ""

    if not rows:
        return (
            repo_label,
            f'<text x="651" y="232" text-anchor="middle" fill="#64748b" '
            f'font-family="{FONT}" font-size="11">No language data yet</text>',
        )

    parts = []
    if SHOW_STACKED_BAR:
        bar_segments = []
        cursor = 508.0
        for idx, row in enumerate(rows):
            color = LANG_COLORS.get(row["name"], "#4ade80")
            seg_w = max(0.0, 794.0 - cursor) if idx == len(rows) - 1 else max(0.0, (286.0 * row["pct"]) / 100.0)
            bar_segments.append(
                f'<rect x="{cursor:.2f}" y="166" width="{seg_w:.2f}" height="8" fill="{color}"/>'
            )
            cursor += seg_w

        parts.append(
            '<rect x="508" y="166" width="286" height="8" rx="4" fill="#162228"/>'
            '<g clip-path="url(#lang-bar-clip)">'
            + "".join(bar_segments)
            + "</g>"
        )

        if len(rows) >= 5:
            start_y, step = 196, 21
        elif len(rows) == 4:
            start_y, step = 200, 24
        else:
            start_y, step = 208, 28
    else:
        if len(rows) >= 5:
            start_y, step = 186, 24
        elif len(rows) == 4:
            start_y, step = 192, 27
        else:
            start_y, step = 204, 30

    for idx, row in enumerate(rows):
        y = start_y + idx * step
        raw_name = row["name"]
        display_name = truncate(LANG_ALIASES.get(raw_name, raw_name), 12)
        color = LANG_COLORS.get(raw_name, "#4ade80")
        pct = row["pct"]
        pct_str = "<0.1%" if 0 < pct < 0.05 else f"{pct:.1f}%"
        fill_w = max(3.0, min(132.0, (132.0 * pct) / 100.0))

        parts.append(
            f'<circle cx="512" cy="{y - 3.5}" r="3.5" fill="{color}"/>'
            f'<text x="522" y="{y}" fill="#e2e8f0" font-family="{FONT}" font-size="10.5">'
            f'{html.escape(display_name)}</text>'
            f'<rect x="612" y="{y - 6.5}" width="132" height="6" rx="3" fill="#162228"/>'
            f'<rect x="612" y="{y - 6.5}" width="{fill_w:.2f}" height="6" rx="3" fill="{color}"/>'
            f'<text x="794" y="{y}" text-anchor="end" fill="#94a3b8" font-family="{FONT}" font-size="10">'
            f'{html.escape(pct_str)}</text>'
        )

    return repo_label, "\n  ".join(parts)


def render_svg(stats: dict) -> str:
    left_title, left_sub, left_svg = render_left_panel(stats)
    repo_label, languages_svg = render_languages(stats["lang_data"])

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="840" height="326" viewBox="0 0 840 326" role="img" aria-label="Activity Telemetry for {html.escape(USERNAME)}">
  <defs>
    <clipPath id="lang-bar-clip">
      <rect x="508" y="166" width="286" height="8" rx="4"/>
    </clipPath>
    <linearGradient id="velocity-grad" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#4ade80" stop-opacity="0.28"/>
      <stop offset="100%" stop-color="#4ade80" stop-opacity="0.01"/>
    </linearGradient>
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

  <!-- Left Analytics Card -->
  <rect x="28" y="134" width="448" height="170" rx="8" fill="#0f181c" stroke="#1a2f2a" stroke-width="1"/>
  <text x="46" y="153" fill="#64748b" font-family="{FONT}" font-size="9.5" letter-spacing="1.1">{html.escape(left_title)}</text>
  <text x="458" y="153" text-anchor="end" fill="#64748b" font-family="{FONT}" font-size="9">{html.escape(left_sub)}</text>
  {left_svg}

  <!-- Top Languages Card -->
  <rect x="490" y="134" width="322" height="170" rx="8" fill="#0f181c" stroke="#1a2f2a" stroke-width="1"/>
  <text x="508" y="153" fill="#64748b" font-family="{FONT}" font-size="9.5" letter-spacing="1.1">TOP LANGUAGES</text>
  <text x="794" y="153" text-anchor="end" fill="#64748b" font-family="{FONT}" font-size="9">{html.escape(repo_label)}</text>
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