import html
import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timezone

USERNAME = os.environ.get("GH_USERNAME", "fathiralif")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
OUTPUT_PATH = "assets/telemetry.svg"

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


def fetch_profile_stats():
    user = gh_get(f"https://api.github.com/users/{USERNAME}")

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

    owned_repos = [r for r in repos if not r.get("fork", False)]
    total_stars = sum(r.get("stargazers_count", 0) for r in owned_repos)

    lang_bytes = {}
    for repo in owned_repos:
        lang_url = repo.get("languages_url")
        if not lang_url:
            continue
        try:
            data = gh_get(lang_url)
            for lang, size in data.items():
                lang_bytes[lang] = lang_bytes.get(lang, 0) + size
        except (urllib.error.URLError, TimeoutError, ValueError):
            continue

    total_bytes = sum(lang_bytes.values())
    top_langs = sorted(lang_bytes.items(), key=lambda x: x[1], reverse=True)[:4]
    lang_rows = [
        (name, (size / total_bytes) * 100.0 if total_bytes else 0.0)
        for name, size in top_langs
    ]

    return {
        "owned_repos": len(owned_repos),
        "total_stars": total_stars,
        "followers": user.get("followers", 0),
        "following": user.get("following", 0),
        "lang_rows": lang_rows,
    }


def render_svg(stats: dict) -> str:
    updated = datetime.now(timezone.utc).strftime("%Y-%m-%d UTC")
    lang_rows = stats["lang_rows"]

    lang_elements = []
    if not lang_rows:
        lang_elements.append(
            '<text x="600" y="140" text-anchor="middle" fill="#64748b" '
            'font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" '
            'font-size="11">No language data yet</text>'
        )
    else:
        for idx, (name, pct) in enumerate(lang_rows):
            y = 114 + idx * 21
            display_name = name if len(name) <= 13 else name[:12] + "…"
            color = LANG_COLORS.get(name, "#34d399")
            bar_w = max(4, round((202 * pct) / 100.0))
            lang_elements.append(
                f'<circle cx="410" cy="{y - 4}" r="3.5" fill="{color}"/>'
                f'<text x="422" y="{y}" fill="#cbd5e1" '
                f'font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" '
                f'font-size="11">{html.escape(display_name)}</text>'
                f'<rect x="538" y="{y - 8}" width="202" height="7" rx="3.5" fill="#162228"/>'
                f'<rect x="538" y="{y - 8}" width="{bar_w}" height="7" rx="3.5" fill="{color}"/>'
                f'<text x="794" y="{y}" text-anchor="end" fill="#94a3b8" '
                f'font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" '
                f'font-size="11">{pct:.1f}%</text>'
            )

    langs_svg = "\n  ".join(lang_elements)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="840" height="220" viewBox="0 0 840 220" role="img" aria-label="GitHub Telemetry for {html.escape(USERNAME)}">
  <rect x="1" y="1" width="838" height="218" rx="10" fill="#0b1114" stroke="#1f3a33" stroke-width="1"/>

  <!-- Header -->
  <text x="28" y="34" fill="#4ade80" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="12" letter-spacing="1.5">
    // GITHUB TELEMETRY
  </text>
  <text x="812" y="34" text-anchor="end" fill="#64748b" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="11">
    Updated {html.escape(updated)}
  </text>
  <line x1="28" y1="48" x2="812" y2="48" stroke="#1e293b" stroke-width="1"/>

  <!-- Stat Cards -->
  <rect x="28" y="68" width="160" height="60" rx="6" fill="#0f181c" stroke="#1a2f2a" stroke-width="1"/>
  <text x="44" y="88" fill="#64748b" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="10" letter-spacing="1.2">OWNED REPOS</text>
  <text x="44" y="116" fill="#f8fafc" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="22" font-weight="700">{stats["owned_repos"]}</text>

  <rect x="200" y="68" width="160" height="60" rx="6" fill="#0f181c" stroke="#1a2f2a" stroke-width="1"/>
  <text x="216" y="88" fill="#64748b" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="10" letter-spacing="1.2">TOTAL STARS</text>
  <text x="216" y="116" fill="#f8fafc" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="22" font-weight="700">{stats["total_stars"]}</text>

  <rect x="28" y="140" width="160" height="54" rx="6" fill="#0f181c" stroke="#1a2f2a" stroke-width="1"/>
  <text x="44" y="159" fill="#64748b" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="10" letter-spacing="1.2">FOLLOWERS</text>
  <text x="44" y="183" fill="#f8fafc" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="18" font-weight="700">{stats["followers"]}</text>

  <rect x="200" y="140" width="160" height="54" rx="6" fill="#0f181c" stroke="#1a2f2a" stroke-width="1"/>
  <text x="216" y="159" fill="#64748b" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="10" letter-spacing="1.2">FOLLOWING</text>
  <text x="216" y="183" fill="#f8fafc" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="18" font-weight="700">{stats["following"]}</text>

  <!-- Top Languages Card -->
  <rect x="388" y="68" width="424" height="126" rx="6" fill="#0f181c" stroke="#1a2f2a" stroke-width="1"/>
  <text x="406" y="88" fill="#64748b" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="10" letter-spacing="1.2">TOP LANGUAGES</text>
  {langs_svg}
</svg>
"""


def main():
    stats = fetch_profile_stats()
    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        f.write(render_svg(stats))


if __name__ == "__main__":
    main()