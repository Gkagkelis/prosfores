"""Shared polite HTTP client.

Named http_client.py (not http.py): a local http.py shadows the standard
library `http` package that httpx imports, and nothing would start.

Rules enforced here for every source:
  * robots.txt is read before the first request to each host, and again for
    every redirect hop; 401/403/5xx on robots.txt = treat host as disallowed.
  * one request at a time (never in parallel), and at least PAUSE seconds
    between two requests to the same host.
  * honest User-Agent with a contact address (PROSFORES_CONTACT).
  * bounded retries on 429/5xx/timeouts, honouring Retry-After.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import time
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

import httpx

log = logging.getLogger("http")

PAUSE = 1.0
TIMEOUT = 20.0
RETRIES = 2
MAX_REDIRECTS = 5
ROBOTS_AGENT = "ProsforesBot"


def _contact() -> str:
    contact = os.environ.get("PROSFORES_CONTACT", "").strip()
    if not contact:
        return "contact: set PROSFORES_CONTACT"
    if "@" in contact and not contact.startswith("mailto:"):
        contact = "mailto:" + contact
    return "+" + contact


USER_AGENT = f"{ROBOTS_AGENT}/1.0 ({_contact()})"


class FetchError(Exception):
    """Any failure to obtain a page. The message is the human-readable reason."""


class RobotsDisallowed(FetchError):
    pass


class Blocked(FetchError):
    pass


_CHALLENGE_MARKERS = (
    ("Attention Required! | Cloudflare", "Cloudflare bot challenge"),
    ("cf-chl", "Cloudflare bot challenge"),
    ("Vercel Security Checkpoint", "Vercel Security Checkpoint"),
    ("captcha", "captcha"),
)


def _challenge_name(body: str) -> str | None:
    head = body[:20000]
    for marker, name in _CHALLENGE_MARKERS:
        if marker in head:
            return name
    return None


class Robots:
    """robots.txt per RFC 9309 (as Google applies it).

    urllib.robotparser is not used: it ignores `*` and `$` wildcards, so a
    rule such as `Disallow: */automoto/premium` would silently allow
    everything.
      * the group for our product token wins over `*`; groups naming the
        same agent are merged;
      * the longest matching pattern decides; on a tie, Allow wins;
      * `*` matches any sequence, a trailing `$` anchors the end;
      * paths and patterns are compared percent-decoded.
    """

    def __init__(self, text: str = "", *, allow_all: bool = False, disallow_all: bool = False):
        self.allow_all = allow_all
        self.disallow_all = disallow_all
        self.rules: list[tuple[bool, re.Pattern, int]] = []
        if text:
            self._parse(text)

    def _parse(self, text: str) -> None:
        groups: list[tuple[set[str], list[tuple[bool, str]]]] = []
        agents: set[str] = set()
        rules: list[tuple[bool, str]] = []
        last_was_agent = False
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            key, value = (x.strip() for x in line.split(":", 1))
            key = key.lower()
            if key == "user-agent":
                if not last_was_agent and (agents or rules):
                    groups.append((agents, rules))
                    agents, rules = set(), []
                agents.add(value.lower())
                last_was_agent = True
            elif key in ("allow", "disallow"):
                if agents:
                    rules.append((key == "allow", value))
                last_was_agent = False
            else:
                last_was_agent = False
        if agents:
            groups.append((agents, rules))

        token = ROBOTS_AGENT.lower()
        mine = [r for a, r in groups if token in a]
        chosen = mine or [r for a, r in groups if "*" in a]
        for group_rules in chosen:
            for allow, pattern in group_rules:
                if not pattern:
                    continue  # "Disallow:" with no value restricts nothing
                pat = unquote(pattern)
                anchored = pat.endswith("$")
                body = pat[:-1] if anchored else pat
                rx = "".join(".*" if ch == "*" else re.escape(ch) for ch in body)
                self.rules.append((allow, re.compile(rx + (r"\Z" if anchored else ""), re.S), len(pat)))

    def can_fetch(self, url: str) -> bool:
        if self.disallow_all:
            return False
        if self.allow_all or not self.rules:
            return True
        parts = urlsplit(url)
        path = unquote(parts.path or "/") + (("?" + unquote(parts.query)) if parts.query else "")
        best: tuple[int, bool] | None = None
        for allow, rx, length in self.rules:
            if rx.match(path) and (best is None or length > best[0] or (length == best[0] and allow)):
                best = (length, allow)
        return True if best is None else best[1]


class Client:
    def __init__(self, debug_dir: Path | None = None):
        self.debug_dir = debug_dir
        self.requests = 0
        self._last: dict[str, float] = {}  # host -> time of its last request
        self._robots: dict[str, tuple[Robots, str]] = {}
        self._http = httpx.Client(
            headers={
                "User-Agent": USER_AGENT,
                "Accept-Language": "el-GR,el;q=0.9,en;q=0.5",
            },
            timeout=TIMEOUT,
            follow_redirects=False,
        )

    # -- pacing -----------------------------------------------------------
    def _send(self, url: str, method: str = "GET") -> httpx.Response:
        host = urlsplit(url).netloc
        wait = PAUSE - (time.monotonic() - self._last.get(host, 0.0))
        if wait > 0:
            time.sleep(wait)
        try:
            return self._http.request(method, url)
        finally:
            self._last[host] = time.monotonic()
            self.requests += 1

    # -- robots.txt -------------------------------------------------------
    def _robots_for(self, url: str) -> tuple[Robots, str]:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin in self._robots:
            return self._robots[origin]
        robots_url = origin + "/robots.txt"
        parser = Robots(disallow_all=True)
        reason = ""
        try:
            resp = self._send(robots_url)
            # one redirect hop is common (http->https, www->apex)
            if resp.is_redirect and resp.headers.get("location"):
                resp = self._send(urljoin(robots_url, resp.headers["location"]))
            if resp.status_code == 200:
                parser = Robots(resp.text)
            elif resp.status_code in (401, 403):
                challenge = _challenge_name(resp.text)
                reason = f"robots.txt -> HTTP {resp.status_code}" + (f" ({challenge})" if challenge else "")
            elif 400 <= resp.status_code < 500:
                parser = Robots(allow_all=True)  # no robots.txt = no restrictions
            else:
                reason = f"robots.txt -> HTTP {resp.status_code}"
        except httpx.HTTPError as exc:
            reason = f"robots.txt unreachable ({type(exc).__name__})"
        if reason:
            log.warning("%s: %s - host treated as disallowed", origin, reason)
        self._robots[origin] = (parser, reason)
        return self._robots[origin]

    def check_robots(self, url: str) -> None:
        parser, reason = self._robots_for(url)
        if not parser.can_fetch(url):
            raise RobotsDisallowed(reason or f"robots.txt disallows {urlsplit(url).path}")

    # -- fetching ---------------------------------------------------------
    def get(self, url: str) -> httpx.Response:
        for _hop in range(MAX_REDIRECTS + 1):
            self.check_robots(url)
            resp = self._get_with_retry(url)
            if resp.is_redirect and resp.headers.get("location"):
                url = urljoin(url, resp.headers["location"])
                continue
            break
        else:
            raise FetchError(f"too many redirects for {url}")

        self._save_debug(url, resp)
        if resp.status_code in (401, 403):
            challenge = _challenge_name(resp.text)
            raise Blocked(f"HTTP {resp.status_code} on {url}" + (f" ({challenge})" if challenge else ""))
        if resp.status_code >= 400:
            raise FetchError(f"HTTP {resp.status_code} on {url}")
        return resp

    def _get_with_retry(self, url: str) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(RETRIES + 1):
            try:
                resp = self._send(url)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                log.info("retry %d for %s: %s", attempt + 1, url, type(exc).__name__)
                time.sleep(2 * (attempt + 1))
                continue
            if resp.status_code == 429 or resp.status_code >= 500:
                if attempt == RETRIES:
                    return resp
                retry_after = resp.headers.get("retry-after", "")
                delay = min(int(retry_after), 30) if retry_after.isdigit() else 2 * (attempt + 1)
                log.info("retry %d for %s: HTTP %d, sleeping %ss", attempt + 1, url, resp.status_code, delay)
                time.sleep(delay)
                continue
            return resp
        raise FetchError(f"{type(last_exc).__name__} on {url}")

    def head(self, url: str) -> httpx.Response:
        """Single HEAD (robots-checked, paced, redirects followed, no retries)."""
        for _hop in range(MAX_REDIRECTS + 1):
            self.check_robots(url)
            resp = self._send(url, "HEAD")
            if resp.is_redirect and resp.headers.get("location"):
                url = urljoin(url, resp.headers["location"])
                continue
            return resp
        raise FetchError(f"too many redirects for {url}")

    def _save_debug(self, url: str, resp: httpx.Response) -> None:
        if not self.debug_dir:
            return
        self.debug_dir.mkdir(parents=True, exist_ok=True)
        parts = urlsplit(url)
        slug = re.sub(r"[^A-Za-z0-9]+", "_", f"{parts.netloc}{parts.path}").strip("_")[:120]
        if parts.query:
            slug += "_" + hashlib.sha1(parts.query.encode()).hexdigest()[:8]
        ctype = resp.headers.get("content-type", "")
        ext = ".json" if "json" in ctype else ".xml" if "xml" in ctype else ".html"
        (self.debug_dir / f"{slug}{ext}").write_bytes(resp.content)


_client: Client | None = None
_debug_dir: Path | None = None


def configure(debug: bool = False) -> None:
    global _debug_dir, _client
    _debug_dir = Path("/tmp/prosfores-debug") if debug else None
    _client = None


def client() -> Client:
    global _client
    if _client is None:
        _client = Client(_debug_dir)
    return _client


def get_text(url: str) -> str:
    return client().get(url).text


def image_embeddable(url: str) -> tuple[bool, str]:
    """Can a page on another site show this image? (hotlink check)

    False when the server forbids it (Cross-Origin-Resource-Policy), when it
    does not answer with an image (browsers block those via ORB), or when we
    cannot tell. The card then shows a placeholder instead of a broken image.
    """
    if not url.startswith("https://"):
        return False, "not https"
    try:
        resp = client().head(url)
    except (FetchError, httpx.HTTPError) as exc:
        return False, f"{type(exc).__name__}: {exc}"
    if resp.status_code != 200:
        return False, f"HTTP {resp.status_code}"
    corp = resp.headers.get("cross-origin-resource-policy", "").lower()
    if corp in ("same-origin", "same-site"):
        return False, f"CORP {corp}"
    ctype = resp.headers.get("content-type", "")
    if not ctype.startswith("image/"):
        return False, f"content-type {ctype or 'missing'}"
    return True, "ok"


def get_json(url: str):
    resp = client().get(url)
    try:
        return resp.json()
    except ValueError as exc:
        raise FetchError(f"invalid JSON from {url}") from exc
