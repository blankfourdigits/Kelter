#!/usr/bin/env python3
"""Checks that every download in Resources/runtimes.json is still there.

Kelter pins third-party downloads (Wine, DXMT, Winetricks, Steam's installer,
...) by URL and SHA-256. When a project renames or removes a file, new users
get "HTTP 404" during setup. This script finds that early:

- every "url" / "installerURL" must answer with HTTP 200 (after redirects);
- for GitHub release assets, the SHA-256 that GitHub publishes for the asset
  must match the one in runtimes.json, so a silently replaced file is caught
  without downloading it. If the asset is gone, the names that the release
  offers now are listed, which usually shows a rename.

Pages that are only shown to the user (Apple's download page needs a login)
are skipped. Runs daily on GitHub (.github/workflows/check-downloads.yml) and
locally:  python3 scripts/check-downloads.py
"""

import json
import os
import re
import sys
import urllib.error
import urllib.request

CONFIG = os.path.join(os.path.dirname(__file__), "..", "Resources", "runtimes.json")
URL_KEYS = {"url", "installerURL"}
SKIP_KEYS = {"downloadPage"}
RELEASE_ASSET = re.compile(r"^https://github\.com/([^/]+)/([^/]+)/releases/download/([^/]+)/([^/?#]+)$")
USER_AGENT = "Kelter-download-check"


def downloads(node, path=""):
    """Yields (path, url, sha256 or None) for every download in the config."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key in URL_KEYS and isinstance(value, str) and value.startswith("http"):
                yield f"{path}.{key}", value, node.get("sha256")
            elif key not in SKIP_KEYS:
                yield from downloads(value, f"{path}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from downloads(value, f"{path}[{index}]")


def request(url, method="GET", accept=None):
    headers = {"User-Agent": USER_AGENT}
    if accept:
        headers["Accept"] = accept
    token = os.environ.get("GITHUB_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        headers["Authorization"] = f"Bearer {token}"
    return urllib.request.urlopen(urllib.request.Request(url, method=method, headers=headers), timeout=60)


def status_of(url):
    for method in ("HEAD", "GET"):
        try:
            with request(url, method=method) as response:
                return response.status
        except urllib.error.HTTPError as error:
            # Some servers refuse HEAD; try GET once before giving up.
            if method == "HEAD" and error.code in (403, 405):
                continue
            return error.code
        except urllib.error.URLError as error:
            return f"error: {error.reason}"
    return "error"


def check_release_asset(url, expected_sha):
    """Returns a list of problems for a GitHub release asset."""
    owner, repo, tag, name = RELEASE_ASSET.match(url).groups()
    api = f"https://api.github.com/repos/{owner}/{repo}/releases/tags/{tag}"
    try:
        with request(api, accept="application/vnd.github+json") as response:
            release = json.load(response)
    except urllib.error.HTTPError as error:
        return [f"release {tag} not found (HTTP {error.code})"]
    assets = {asset["name"]: asset for asset in release.get("assets", [])}
    if name not in assets:
        offered = ", ".join(sorted(assets)) or "none"
        return [f"asset {name} is no longer in release {tag}; offered now: {offered}"]
    digest = assets[name].get("digest") or ""
    if expected_sha and digest.startswith("sha256:") and digest[7:].lower() != expected_sha.lower():
        return [f"SHA-256 changed: runtimes.json has {expected_sha}, GitHub has {digest[7:]}"]
    return []


def main():
    with open(CONFIG, encoding="utf-8") as handle:
        config = json.load(handle)

    failures = 0
    for path, url, sha in downloads(config):
        problems = []
        status = status_of(url)
        if status != 200:
            problems.append(f"HTTP {status}")
        if RELEASE_ASSET.match(url):
            problems.extend(check_release_asset(url, sha))
        mark = "ok  " if not problems else "FAIL"
        print(f"{mark} {path}  {url}")
        for problem in problems:
            print(f"       {problem}")
        failures += bool(problems)

    if failures:
        print(f"\n{failures} download(s) need attention: update Resources/runtimes.json and release Kelter.")
        return 1
    print("\nAll downloads are available.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
