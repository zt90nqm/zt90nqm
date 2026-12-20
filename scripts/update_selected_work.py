from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README_PATH = ROOT / "README.md"

START_MARKER = "<!-- SELECTED_WORK:START -->"
END_MARKER = "<!-- SELECTED_WORK:END -->"

MAX_PAGES = 5
MAX_PRIMARY = 5
MIN_PRIMARY = 3

CURATED_NOTES = {
    "d-kavinraja/openbridge": (
        "across proxy routing, session/process cleanup, "
        "`doctor`/`stats` CLI commands, and usage tracking"
    ),
    "esploro-group/regulus": (
        "hardening Java 21 / Python SDK validation, "
        "policy parsing, and CLI security boundaries"
    ),
    "EschatiaLabs/localdive": (
        "adding Qwen2.5-VL & OS-Atlas grounding adapters "
        "and GUI click safety confirmations"
    ),
}

DEFAULT_SUMMARY = "contributions across bug fixes, tests, and tooling"


def build_headers(token: str | None) -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "zt90nqm-profile-updater",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def github_get_json(url: str, headers: dict[str, str]) -> dict:
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_merged_prs(username: str, headers: dict[str, str]) -> list[dict]:
    query = urllib.parse.quote(f"author:{username} type:pr is:merged", safe="")
    items: list[dict] = []

    for page in range(1, MAX_PAGES + 1):
        url = (
            f"https://api.github.com/search/issues"
            f"?q={query}&sort=updated&order=desc&per_page=100&page={page}"
        )
        data = github_get_json(url, headers)
        page_items = data.get("items", [])
        if not page_items:
            break
        items.extend(page_items)
        total_count = data.get("total_count", len(items))
        if len(page_items) < 100 or len(items) >= total_count:
            break

    return items


def aggregate_repos(username: str, items: list[dict]) -> list[tuple[str, dict]]:
    username_lower = username.lower()
    stats: dict[str, dict] = defaultdict(lambda: {"count": 0, "latest": "", "titles": []})

    for item in items:
        repo_url = item.get("repository_url", "")
        if "/repos/" not in repo_url:
            continue
        repo_full = repo_url.split("/repos/", 1)[1].strip("/")
        if "/" not in repo_full:
            continue
        owner = repo_full.split("/", 1)[0]
        if owner.lower() == username_lower:
            continue

        entry = stats[repo_full]
        entry["count"] += 1

        ts = item.get("closed_at") or item.get("updated_at") or ""
        if ts > entry["latest"]:
            entry["latest"] = ts

        title = (item.get("title") or "").strip()
        if title:
            entry["titles"].append(title)

    return sorted(
        stats.items(),
        key=lambda kv: (kv[1]["count"], kv[1]["latest"]),
        reverse=True,
    )


def clean_description(text: str | None, max_len: int = 90) -> str:
    if not text:
        return DEFAULT_SUMMARY
    cleaned = re.sub(r"\s+", " ", text).strip().rstrip(".")
    if not cleaned:
        return DEFAULT_SUMMARY
    if len(cleaned) <= max_len:
        return cleaned
    truncated = cleaned[:max_len].rsplit(" ", 1)[0].rstrip(",;:-")
    return f"{truncated}..." if truncated else f"{cleaned[:max_len]}..."


def fetch_repo_summary(repo_full: str, headers: dict[str, str]) -> str:
    url = f"https://api.github.com/repos/{repo_full}"
    try:
        data = github_get_json(url, headers)
        return clean_description(data.get("description"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        return DEFAULT_SUMMARY


def format_selected_work(
    sorted_repos: list[tuple[str, dict]],
    headers: dict[str, str],
) -> str:
    primary = [item for item in sorted_repos if item[1]["count"] >= 2][:MAX_PRIMARY]
    if len(primary) < MIN_PRIMARY:
        primary_names = {repo for repo, _ in primary}
        for item in sorted_repos:
            if item[0] in primary_names:
                continue
            primary.append(item)
            primary_names.add(item[0])
            if len(primary) >= MIN_PRIMARY:
                break

    primary_names = {repo for repo, _ in primary}
    others = [item for item in sorted_repos if item[0] not in primary_names]

    lines: list[str] = []
    for repo, info in primary:
        count = info["count"]
        pr_word = "PR" if count == 1 else "PRs"
        if repo in CURATED_NOTES:
            lines.append(
                f"- **[{repo}](https://github.com/{repo})** — {count} merged {pr_word} {CURATED_NOTES[repo]}"
            )
        else:
            summary = fetch_repo_summary(repo, headers)
            lines.append(
                f"- **[{repo}](https://github.com/{repo})** — {count} merged {pr_word} ({summary})"
            )

    if others:
        other_prs = sum(info["count"] for _, info in others)
        pr_word = "PR" if other_prs == 1 else "PRs"
        top_links = [f"[{repo}](https://github.com/{repo})" for repo, _ in others[:3]]
        links_text = ", ".join(top_links)
        remaining = len(others) - 3
        if remaining == 1:
            links_text += ", and 1 more repository"
        elif remaining > 1:
            links_text += f", and {remaining} more repositories"
        lines.append(
            f"- **Other OSS contributions** — {other_prs} merged {pr_word} across {links_text}"
        )

    return "\n".join(lines)


def update_readme(content_block: str) -> bool:
    readme_text = README_PATH.read_text(encoding="utf-8")
    pattern = re.compile(
        rf"({re.escape(START_MARKER)})(.*?)({re.escape(END_MARKER)})",
        re.DOTALL,
    )
    if not pattern.search(readme_text):
        raise RuntimeError(f"Markers {START_MARKER} / {END_MARKER} not found in {README_PATH}")

    replacement = f"{START_MARKER}\n{content_block}\n{END_MARKER}"
    updated_text = pattern.sub(lambda _: replacement, readme_text, count=1)

    if updated_text == readme_text:
        return False

    README_PATH.write_text(updated_text, encoding="utf-8", newline="\n")
    return True


def main() -> None:
    username = os.environ.get("GITHUB_USERNAME", "zt90nqm").strip() or "zt90nqm"
    token = os.environ.get("GITHUB_TOKEN") or None
    headers = build_headers(token)

    items = fetch_merged_prs(username, headers)
    sorted_repos = aggregate_repos(username, items)
    if not sorted_repos:
        raise RuntimeError(f"No merged external PRs found for user '{username}'; aborting README update.")

    content_block = format_selected_work(sorted_repos, headers)
    changed = update_readme(content_block)
    total_prs = sum(info["count"] for _, info in sorted_repos)
    status = "updated" if changed else "unchanged"
    print(f"README {status}: {total_prs} merged external PRs across {len(sorted_repos)} repositories.")


if __name__ == "__main__":
    main()
