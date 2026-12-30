"""Refresh the counts and snapshot date in both profile stats cards."""

from datetime import UTC, datetime
from html import escape
from itertools import count
import json
import os
from pathlib import Path
import re
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def fetch_github_json(path, **params):
    request = Request(
        f"https://api.github.com/{path}?{urlencode(params)}",
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "SweetSamanthaVR-profile-stats",
        },
    )
    if token := os.getenv("GITHUB_TOKEN"):
        request.add_unredirected_header("Authorization", f"Bearer {token}")

    for attempt in range(2):
        try:
            with urlopen(request, timeout=20) as response:
                return json.load(response)
        except HTTPError as error:
            if attempt or error.code not in (403, 429):
                raise
            retry_after = error.headers.get("Retry-After")
            reset = error.headers.get("X-RateLimit-Reset", "")
            if retry_after and retry_after.isdigit():
                delay = int(retry_after) + 1
            elif error.headers.get("X-RateLimit-Remaining") == "0" and reset.isdigit():
                delay = max(1, int(reset) - int(time.time()) + 1)
            elif error.code == 429:
                delay = 60
            else:
                raise
            # Leave time for the remaining requests and push in the five-minute job.
            if delay > 90:
                raise
            print(f"GitHub rate limit reached. Retrying in {delay}s.", flush=True)
            time.sleep(delay)


def fetch_public_repositories():
    repositories = []
    for page in count(1):
        batch = fetch_github_json(
            "users/SweetSamanthaVR/repos", per_page=100, sort="full_name", page=page
        )
        if not isinstance(batch, list):
            raise ValueError("Expected a list of public GitHub repositories.")
        repositories.extend(batch)
        if len(batch) < 100:
            return repositories


def fetch_merged_pull_request_count():
    result = fetch_github_json(
        "search/issues", q="user:SweetSamanthaVR is:pr is:merged is:public", per_page=1
    )
    if result["incomplete_results"]:
        raise ValueError("GitHub returned an incomplete merged pull request count.")
    return result["total_count"]


def replace_svg_text(svg, element_id, value):
    # Replace only text content so the card's SVG markup and styling stay intact.
    pattern = rf'(<(?:text|desc) id="{element_id}"[^>]*>)[^<]*(</(?:text|desc)>)'
    updated, matches = re.subn(
        pattern, lambda match: match[1] + escape(str(value)) + match[2], svg
    )
    if matches != 1:
        raise ValueError(f"Expected one SVG text element with id {element_id!r}.")
    return updated


def refresh_cards(cards, repositories, merged_pull_requests, snapshot_date):
    repos = len(repositories)
    stars = sum(repo["stargazers_count"] for repo in repositories)
    forks = sum(repo["forks_count"] for repo in repositories)
    counts = (
        ("repos", repos),
        ("stars", stars),
        ("forks", forks),
        ("merged-prs", merged_pull_requests),
    )

    original_cards = {card: card.read_bytes().decode("utf-8") for card in cards}
    updated_cards = {}
    for card, svg in original_cards.items():
        for element_id, value in counts:
            svg = replace_svg_text(svg, element_id, value)
        updated_cards[card] = svg
    if updated_cards == original_cards:
        return False

    formatted_date = f"{snapshot_date.day} {snapshot_date:%B %Y}"
    summary = (
        f"My {repos} public repositories have {stars} stars, {forks} forks, "
        f"and {merged_pull_requests} merged pull requests. Last updated {formatted_date}."
    )
    for card, svg in updated_cards.items():
        svg = replace_svg_text(svg, "snapshot", f"Last updated: {formatted_date}")
        updated_cards[card] = replace_svg_text(svg, "summary", summary)
    for card, svg in updated_cards.items():
        card.write_bytes(svg.encode("utf-8"))
    return True


if __name__ == "__main__":
    assets = Path(__file__).resolve().parents[1] / "assets"
    cards = (assets / "github-stats.svg", assets / "github-stats-mobile.svg")
    changed = refresh_cards(
        cards,
        fetch_public_repositories(),
        fetch_merged_pull_request_count(),
        datetime.now(UTC).date(),
    )
    print("Updated GitHub stats cards." if changed else "GitHub stats are unchanged.")
