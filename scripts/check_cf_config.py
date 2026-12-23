"""
Build checks for Cloudflare Pages config files whose mistakes fail silently.

_routes.json: Pages runs the middleware only for URLs matched there, so a media
type or legacy directory missing from it becomes a 404.

_redirects: every rule after the first wildcard counts as dynamic, and Pages
ignores dynamic rules beyond 100.
"""

import json
import re
from pathlib import Path

MAX_RULES = 100       # Cloudflare Pages limits
MAX_RULE_LENGTH = 100


def _parse_r2_routing(js: str) -> list[tuple[str, str]]:
    """Return (prefix, extension) pairs from the R2_ROUTING map."""
    block = re.search(r'const R2_ROUTING = new Map\(\[(.*?)\n\]\);', js, re.S)
    pairs = [
        (prefix, ext)
        for prefix, exts in re.findall(
            r'\["([^"]+)",\s*new Set\(\[([^\]]*)\]\)\]', block.group(1) if block else '')
        for ext in re.findall(r'"([^"]+)"', exts)
    ]
    if not pairs:
        raise SystemExit('check_routes: cannot parse R2_ROUTING in _middleware.js')
    return pairs


def _matcher(rules: list[str]):
    patterns = [re.compile('.*'.join(map(re.escape, r.split('*')))) for r in rules]
    return lambda path: any(p.fullmatch(path) for p in patterns)


def check_routes(routes_file: Path, middleware_file: Path, redirects_file: Path) -> None:
    """Abort the build if a URL the middleware handles would not reach it."""
    routes = json.loads(routes_file.read_text(encoding='utf-8'))
    js = middleware_file.read_text(encoding='utf-8')
    rules = routes['include'] + routes['exclude']

    errors = []
    if len(rules) > MAX_RULES:
        errors.append(f'{len(rules)} rules, Cloudflare allows {MAX_RULES}')
    errors += [f'rule too long: {r}' for r in rules if len(r) > MAX_RULE_LENGTH]

    # The middleware lowercases extensions; _routes.json is case-sensitive.
    needed = [f'{prefix}dir/file{e}' for prefix, ext in _parse_r2_routing(js)
              for e in (ext, ext.upper())]
    needed += re.findall(r'pathname === "([^"]+)"', js)
    if redirects_file.exists():
        manifest = json.loads(redirects_file.read_text(encoding='utf-8'))
        needed += [f'{path}/' for path in manifest['bluesnews']]
        needed += [f'/bluesmen/{name}/' for name in manifest['bluesmen']]

    included, excluded = _matcher(routes['include']), _matcher(routes['exclude'])
    errors += [f'not routed to the middleware: {p}' for p in needed
               if not included(p) or excluded(p)]
    if errors:
        raise SystemExit('_routes.json check failed:\n  ' + '\n  '.join(errors))


def check_redirects(redirects_file: Path) -> None:
    """Abort the build if an exact _redirects rule follows a wildcard rule."""
    dynamic_seen = None
    for number, line in enumerate(redirects_file.read_text(encoding='utf-8').splitlines(), 1):
        if not line.startswith('/'):
            continue
        source = line.split()[0]
        if '*' in source or '/:' in source:
            dynamic_seen = number
        elif dynamic_seen:
            raise SystemExit(f'_redirects:{number}: exact rule after the wildcard on line '
                             f'{dynamic_seen}; move wildcard rules to the end of the file')
