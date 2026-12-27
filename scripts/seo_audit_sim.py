#!/usr/bin/env python3
"""
Zero-dependency (Python stdlib only) Live SEO, Crawler, AI-Bot & RAG Visibility Audit CLI.

Usage:
    python scripts/seo_audit_sim.py --base-url https://car-rental-4di1.onrender.com --strict
    python scripts/seo_audit_sim.py --base-url http://127.0.0.1:8000 --strict --json-out audit.json --md-out audit.md
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import ssl
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zlib
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

DEFAULT_DESKTOP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

USER_AGENTS: dict[str, str] = {
    "Googlebot": "Googlebot/2.1 (+http://www.google.com/bot.html)",
    "bingbot": "Mozilla/5.0 (compatible; bingbot/2.0; +http://www.bing.com/bingbot.htm)",
    "GPTBot": (
        "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); "
        "compatible; GPTBot/1.2; +https://openai.com/gptbot"
    ),
    "OAI-SearchBot": (
        "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); "
        "compatible; OAI-SearchBot/1.0; +https://openai.com/searchbot"
    ),
    "PerplexityBot": (
        "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); "
        "compatible; PerplexityBot/1.0; +https://perplexity.ai/perplexitybot"
    ),
    "ClaudeBot": (
        "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); "
        "compatible; ClaudeBot/1.0; +claudebot@anthropic.com"
    ),
    "facebookexternalhit/1.1": (
        "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)"
    ),
    "Twitterbot": "Twitterbot/1.0",
    "Chrome Desktop": DEFAULT_DESKTOP_UA,
    "Chrome Mobile": (
        "Mozilla/5.0 (Linux; Android 14; Pixel 8) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Mobile Safari/537.36"
    ),
}

REQUIRED_ROBOTS_BOTS = (
    "Googlebot",
    "Bingbot",
    "OAI-SearchBot",
    "GPTBot",
    "PerplexityBot",
    "ClaudeBot",
)

NOINDEX_ROUTES = (
    "/users/login/",
    "/users/",
    "/admin_panel/",
    "/accounts/login/",
    "/rentals/filter-cars/",
    "/rentals/search-cars/",
    "/healthz",
)

PUBLIC_HTML_ROUTES = (
    "/",
    "/about/",
    "/services/",
    "/faq/",
    "/terms/",
    "/privacy/",
)

SITEMAP_NS = {
    "sm": "http://www.sitemaps.org/schemas/sitemap/0.9",
    "image": "http://www.google.com/schemas/sitemap-image/1.1",
}


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _build_ssl_context(insecure: bool) -> ssl.SSLContext | None:
    if not insecure:
        return None
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _decompress_body(raw: bytes, encoding: str) -> bytes:
    enc = (encoding or "").lower().strip()
    if not raw:
        return raw
    if "gzip" in enc:
        try:
            return gzip.decompress(raw)
        except Exception:
            return raw
    if "deflate" in enc:
        try:
            return zlib.decompress(raw)
        except Exception:
            try:
                return zlib.decompress(raw, -zlib.MAX_WBITS)
            except Exception:
                return raw
    return raw


def single_get(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
    insecure: bool = False,
) -> dict[str, Any]:
    """Perform one non-redirecting HTTP GET using Python stdlib only."""
    req_headers = {
        "User-Agent": DEFAULT_DESKTOP_UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Encoding": "gzip, deflate",
        "Accept-Language": "en-US,en;q=0.9",
    }
    if headers:
        req_headers.update(headers)

    handlers: list[Any] = [_NoRedirectHandler()]
    ssl_ctx = _build_ssl_context(insecure)
    if ssl_ctx is not None:
        handlers.append(urllib.request.HTTPSHandler(context=ssl_ctx))
    opener = urllib.request.build_opener(*handlers)
    req = urllib.request.Request(url, headers=req_headers, method="GET")

    t0 = time.perf_counter()
    status_code: int | None = None
    resp_headers: dict[str, str] = {}
    set_cookies: list[str] = []
    raw_body = b""
    error: str | None = None

    try:
        with opener.open(req, timeout=timeout) as resp:
            status_code = resp.getcode()
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            set_cookies = resp.headers.get_all("Set-Cookie") or []
            raw_body = resp.read()
    except urllib.error.HTTPError as exc:
        status_code = exc.code
        resp_headers = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
        set_cookies = exc.headers.get_all("Set-Cookie") or [] if exc.headers else []
        try:
            raw_body = exc.read()
        except Exception:
            raw_body = b""
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    body_bytes = _decompress_body(raw_body, resp_headers.get("content-encoding", ""))
    ct = resp_headers.get("content-type", "").lower()
    text = ""
    if (
        any(tok in ct for tok in ("text/", "json", "xml", "html", "manifest", "javascript"))
        or not ct
    ):
        text = body_bytes.decode("utf-8", errors="replace")

    return {
        "url": url,
        "status_code": status_code,
        "elapsed_ms": elapsed_ms,
        "headers": resp_headers,
        "set_cookies": set_cookies,
        "body_bytes": body_bytes,
        "decoded_bytes": len(body_bytes),
        "text": text,
        "error": error,
    }


def fetch_chain(
    start_url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
    insecure: bool = False,
    max_hops: int = 10,
) -> dict[str, Any]:
    """Follow HTTP redirects manually and capture the full chain."""
    hops: list[dict[str, Any]] = []
    current = start_url
    final: dict[str, Any] = {}

    for idx in range(max_hops):
        res = single_get(current, headers=headers, timeout=timeout, insecure=insecure)
        hops.append(
            {
                "hop": idx + 1,
                "url": res["url"],
                "status_code": res["status_code"],
                "location": res["headers"].get("location"),
                "elapsed_ms": res["elapsed_ms"],
                "error": res["error"],
            }
        )
        final = res
        loc = res["headers"].get("location")
        if res["status_code"] in (301, 302, 303, 307, 308) and loc:
            current = urljoin(current, loc)
            timeout = min(timeout, 30.0)
        else:
            break

    return {
        "start_url": start_url,
        "final_url": final.get("url", start_url),
        "final_status": final.get("status_code"),
        "hop_count": len(hops),
        "redirect_count": max(0, len(hops) - 1),
        "total_ms": round(sum(h["elapsed_ms"] or 0.0 for h in hops), 2),
        "hops": hops,
        "headers": final.get("headers", {}),
        "set_cookies": final.get("set_cookies", []),
        "body_bytes": final.get("body_bytes", b""),
        "decoded_bytes": final.get("decoded_bytes", 0),
        "text": final.get("text", ""),
        "error": final.get("error"),
    }


class SEOHTMLInspector(HTMLParser):
    """Stdlib HTML parser inspecting metadata, JSON-LD, headings, landmarks, links & text."""

    VOID_TAGS = {
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    }

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.in_title = False
        self.title_parts: list[str] = []
        self.meta_tags: list[dict[str, str]] = []
        self.link_tags: list[dict[str, str]] = []
        self.in_jsonld = False
        self.jsonld_parts: list[str] = []
        self.jsonld_blocks: list[str] = []
        self.headings: list[dict[str, Any]] = []
        self._heading_stack: list[dict[str, Any]] = []
        self.links: list[str] = []
        self.tags_seen: set[str] = set()
        self._skip_depth = 0
        self._boilerplate_depth = 0
        self._tag_stack: list[str] = []
        self.full_text_chunks: list[str] = []
        self.rag_text_chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        self.tags_seen.add(t)
        attr_map = {k.lower(): (v if v is not None else "") for k, v in attrs}
        if t not in self.VOID_TAGS:
            self._tag_stack.append(t)

        if t == "title":
            self.in_title = True
        elif t == "meta":
            self.meta_tags.append(attr_map)
        elif t == "link":
            self.link_tags.append(attr_map)
        elif t == "script":
            if attr_map.get("type", "").strip().lower() == "application/ld+json":
                self.in_jsonld = True
                self.jsonld_parts = []
        elif t in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._heading_stack.append({"level": int(t[1]), "tag": t, "parts": []})
        elif t == "a":
            self.links.append(attr_map.get("href", "").strip())

        if t in ("script", "style", "noscript", "svg", "template") and t not in self.VOID_TAGS:
            self._skip_depth += 1
        if t in ("nav", "header", "footer", "aside") and t not in self.VOID_TAGS:
            self._boilerplate_depth += 1
        if t in ("p", "div", "section", "article", "li", "tr", "br", "h1", "h2", "h3", "dt", "dd"):
            if self._skip_depth == 0:
                self.full_text_chunks.append("\n")
                if self._boilerplate_depth == 0:
                    self.rag_text_chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if self._tag_stack and self._tag_stack[-1] == t:
            self._tag_stack.pop()
        elif t in self._tag_stack:
            idx = len(self._tag_stack) - 1 - self._tag_stack[::-1].index(t)
            self._tag_stack = self._tag_stack[:idx]

        if t == "title":
            self.in_title = False
        elif t == "script" and self.in_jsonld:
            self.jsonld_blocks.append("".join(self.jsonld_parts).strip())
            self.in_jsonld = False
            self.jsonld_parts = []
        elif t in ("h1", "h2", "h3", "h4", "h5", "h6") and self._heading_stack:
            entry = self._heading_stack.pop()
            self.headings.append(
                {
                    "level": entry["level"],
                    "tag": entry["tag"],
                    "text": re.sub(r"\s+", " ", "".join(entry["parts"])).strip(),
                }
            )

        if t in ("script", "style", "noscript", "svg", "template"):
            self._skip_depth = max(0, self._skip_depth - 1)
        if t in ("nav", "header", "footer", "aside"):
            self._boilerplate_depth = max(0, self._boilerplate_depth - 1)

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title_parts.append(data)
        if self.in_jsonld:
            self.jsonld_parts.append(data)
        if self._heading_stack:
            self._heading_stack[-1]["parts"].append(data)
        if self._skip_depth == 0 and "head" not in self._tag_stack:
            self.full_text_chunks.append(data)
            if self._boilerplate_depth == 0:
                self.rag_text_chunks.append(data)

    @staticmethod
    def _clean(chunks: list[str]) -> str:
        lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in "".join(chunks).splitlines()]
        return "\n".join(ln for ln in lines if ln)

    def report(self) -> dict[str, Any]:
        title = re.sub(r"\s+", " ", "".join(self.title_parts)).strip()
        meta_desc = None
        meta_robots = None
        og_tags: dict[str, str] = {}
        twitter_tags: dict[str, str] = {}

        for m in self.meta_tags:
            name = m.get("name", "").lower()
            prop = m.get("property", "").lower()
            content = m.get("content", "")
            if name == "description":
                meta_desc = content
            elif name == "robots":
                meta_robots = content
            if prop.startswith("og:"):
                og_tags[prop] = content
            if name.startswith("twitter:") or prop.startswith("twitter:"):
                twitter_tags[name or prop] = content

        canonical = None
        has_llms_alt = False
        for lk in self.link_tags:
            rels = lk.get("rel", "").lower().split()
            if "canonical" in rels:
                canonical = lk.get("href", "")
            if (
                "alternate" in rels
                and lk.get("type", "").lower() == "text/plain"
                and lk.get("title", "") == "LLMs.txt"
            ):
                has_llms_alt = True

        parsed_jsonld: list[dict[str, Any]] = []
        schema_types: list[str] = []
        jsonld_valid_all = True
        for raw in self.jsonld_blocks:
            try:
                obj = json.loads(raw)
                nodes = (
                    obj["@graph"]
                    if isinstance(obj, dict) and isinstance(obj.get("@graph"), list)
                    else ([obj] if isinstance(obj, dict) else list(obj))
                )
                types_found: list[str] = []
                for n in nodes:
                    if isinstance(n, dict):
                        t = n.get("@type")
                        if isinstance(t, list):
                            types_found.extend(str(x) for x in t)
                        elif t:
                            types_found.append(str(t))
                schema_types.extend(types_found)
                parsed_jsonld.append({"valid": True, "types": types_found})
            except Exception as exc:
                jsonld_valid_all = False
                parsed_jsonld.append({"valid": False, "error": str(exc)})

        heading_counts = Counter(h["tag"] for h in self.headings)
        return {
            "title": title,
            "meta_description": meta_desc,
            "meta_robots": meta_robots,
            "canonical": canonical,
            "has_llms_alternate": has_llms_alt,
            "og_tags": og_tags,
            "twitter_tags": twitter_tags,
            "jsonld_count": len(parsed_jsonld),
            "jsonld_valid_all": jsonld_valid_all and len(parsed_jsonld) > 0,
            "schema_types": sorted(set(schema_types)),
            "h1_count": heading_counts.get("h1", 0),
            "h1_texts": [h["text"] for h in self.headings if h["level"] == 1],
            "has_main": "main" in self.tags_seen,
            "has_header": "header" in self.tags_seen,
            "has_nav": "nav" in self.tags_seen,
            "has_footer": "footer" in self.tags_seen,
            "dead_hash_links": sum(1 for href in self.links if href == "#"),
            "full_text": self._clean(self.full_text_chunks),
            "rag_text": self._clean(self.rag_text_chunks),
        }


def inspect_html(html: str, base_url: str) -> dict[str, Any]:
    parser = SEOHTMLInspector(base_url=base_url)
    parser.feed(html)
    parser.close()
    return parser.report()


def normalize_html_for_cloaking(html: str) -> str:
    """Strip per-request CSRF tokens so identical SSR markup hashes identically."""
    s = re.sub(
        r'name=["\']csrfmiddlewaretoken["\']\s+value=["\'][^"\']+["\']',
        'name="csrfmiddlewaretoken" value="__CSRF__"',
        html,
        flags=re.I,
    )
    s = re.sub(
        r'value=["\'][^"\']+["\']\s+name=["\']csrfmiddlewaretoken["\']',
        'value="__CSRF__" name="csrfmiddlewaretoken"',
        s,
        flags=re.I,
    )
    s = re.sub(r"(\['X-CSRFToken'\]\s*=\s*['\"])[^'\"]+(['\"])", r"\1__CSRF__\2", s)
    s = re.sub(r"(window\.csrfToken\s*=\s*['\"])[^'\"]+(['\"])", r"\1__CSRF__\2", s)
    return s


def evaluate_rag_dimensions(combined_text: str) -> dict[str, Any]:
    """Check 9/9 factual AI Chat / RAG ingestion dimensions across /, /faq/, and /llms-full.txt."""
    specs: dict[str, list[tuple[str, str]]] = {
        "brand_name": [
            ("LCR Car Rentals", r"\bLCR\s+Car\s+Rentals?\b"),
        ],
        "bohol_address": [
            ("Bohol / Philippines", r"\b(Bohol|Tagbilaran(\s+City)?)\b.*\bPhilippines\b|\bBohol\b"),
        ],
        "contact_email": [
            ("Contact email", r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
        ],
        "business_hours": [
            (
                "Business hours",
                r"\b(\d{1,2}(:\d{2})?\s?(AM|PM)\s?[-–to]+\s?\d{1,2}(:\d{2})?\s?(AM|PM)|Mon(day)?[\s–-]+Sat(urday)?)\b",
            ),
        ],
        "fleet_models_and_php_prices": [
            ("PHP daily rates", r"(₱|PHP)\s?[\d,]+(\.\d{2})?"),
            (
                "Fleet vehicles/categories",
                r"\b(Sedan|SUV|Van|Truck|Toyota|Honda|Mitsubishi|Nissan|Vios|Fortuner|Innova|Montero)\b",
            ),
        ],
        "pickup_locations": [
            (
                "Pickup / return location",
                r"\b(pick[\s-]?up\s+location|rental\s+office|Tagbilaran|Panglao|Dauis|airport|return\s+location|Bohol\s+pickup)\b",
            ),
        ],
        "payment_cancellation_terms": [
            ("Payment methods/fees", r"\b(GCash|PayMongo|2\.6%|0%|counter\s+payment)\b"),
            ("No-refund & ID policy", r"\b(no[\s-]?refund|government[\s-]?issued\s+ID|driver'?s?\s+license)\b"),
        ],
        "faqs": [
            ("FAQ / Q&A", r"\b(Frequently\s+Asked\s+Questions?|FAQ|How\s+do\s+I\s+book)\b"),
        ],
        "services_trust_signals": [
            (
                "Services & trust signals",
                r"\b(self-drive|with-driver|chauffeur|inspection|turnaround|well-maintained)\b",
            ),
        ],
    }

    dimensions: dict[str, dict[str, Any]] = {}
    passed = 0
    for dim, patterns in specs.items():
        matched: list[str] = []
        missing: list[str] = []
        for label, pat in patterns:
            if re.search(pat, combined_text, flags=re.I | re.S):
                matched.append(label)
            else:
                missing.append(label)
        ok = len(missing) == 0
        if ok:
            passed += 1
        dimensions[dim] = {"passed": ok, "matched": matched, "missing": missing}

    return {
        "passed_count": passed,
        "total_count": len(specs),
        "all_passed": passed == len(specs),
        "dimensions": dimensions,
    }


@dataclass
class GateResult:
    name: str
    passed: bool
    detail: str


def run_audit(
    base_url: str,
    *,
    timeout: float = 30.0,
    cold_timeout: float = 95.0,
    insecure: bool = False,
) -> tuple[dict[str, Any], list[GateResult]]:
    root_url = base_url.rstrip("/") + "/"
    gates: list[GateResult] = []
    report: dict[str, Any] = {
        "meta": {
            "base_url": root_url,
            "started_at_utc": datetime.now(UTC).isoformat(),
            "python_version": sys.version.split()[0],
        }
    }

    # 1. Warm up / probe landing page
    landing = fetch_chain(root_url, timeout=cold_timeout, insecure=insecure)
    report["landing_probe"] = {
        "final_url": landing["final_url"],
        "final_status": landing["final_status"],
        "hop_count": landing["hop_count"],
        "total_ms": landing["total_ms"],
        "error": landing["error"],
    }
    gates.append(
        GateResult(
            "Landing HTTP 200",
            landing["final_status"] == 200 and landing["error"] is None,
            f"status={landing['final_status']} hops={landing['hop_count']} time={landing['total_ms']}ms",
        )
    )

    # 2. Discovery & AI endpoints
    discovery: dict[str, Any] = {}
    robots = fetch_chain(urljoin(root_url, "/robots.txt"), timeout=timeout, insecure=insecure)
    robots_body = robots["text"]
    robots_missing_bots = [
        b for b in REQUIRED_ROBOTS_BOTS if f"User-agent: {b}" not in robots_body
    ]
    robots_has_sitemap = bool(re.search(r"(?m)^Sitemap:\s+https?://\S+/sitemap\.xml$", robots_body))
    robots_ok = (
        robots["final_status"] == 200
        and "text/plain" in robots["headers"].get("content-type", "").lower()
        and not robots_missing_bots
        and robots_has_sitemap
    )
    discovery["/robots.txt"] = {
        "status": robots["final_status"],
        "content_type": robots["headers"].get("content-type"),
        "missing_bots": robots_missing_bots,
        "has_sitemap": robots_has_sitemap,
    }
    gates.append(
        GateResult(
            "Discovery: /robots.txt",
            robots_ok,
            f"status={robots['final_status']} sitemap={robots_has_sitemap} missing_bots={robots_missing_bots}",
        )
    )

    sitemap = fetch_chain(urljoin(root_url, "/sitemap.xml"), timeout=timeout, insecure=insecure)
    sitemap_locs: list[str] = []
    sitemap_parse_error: str | None = None
    if sitemap["final_status"] == 200 and sitemap["body_bytes"]:
        try:
            root_el = ET.fromstring(sitemap["body_bytes"])  # noqa: S314
            sitemap_locs = [
                el.text.strip()
                for el in root_el.findall(".//sm:loc", SITEMAP_NS)
                if el.text and el.text.strip()
            ]
        except Exception as exc:
            sitemap_parse_error = str(exc)

    sitemap_loc_failures: list[str] = []
    sitemap_loc_results: list[dict[str, Any]] = []
    base_parsed = urlparse(root_url)
    for loc in sitemap_locs:
        # When testing against localhost/staging where CANONICAL_BASE_URL may differ,
        # rewrite origin only if loc host is unreachable? No — probe exact <loc> if same host,
        # or if host matches base_url. Always probe exact loc first.
        loc_parsed = urlparse(loc)
        probe_url = (
            loc
            if loc_parsed.netloc == base_parsed.netloc
            else urljoin(root_url, loc_parsed.path)
        )
        r = fetch_chain(probe_url, timeout=timeout, insecure=insecure)
        sitemap_loc_results.append(
            {"loc": loc, "probed_url": probe_url, "status": r["final_status"]}
        )
        if r["final_status"] != 200:
            sitemap_loc_failures.append(f"{loc} -> {r['final_status']}")

    sitemap_bad_hosts = [
        loc for loc in sitemap_locs if "example.com" in loc.lower() or "/admin" in loc.lower()
    ]
    sitemap_ok = (
        sitemap["final_status"] == 200
        and "xml" in sitemap["headers"].get("content-type", "").lower()
        and sitemap_parse_error is None
        and len(sitemap_locs) >= 6
        and not sitemap_loc_failures
        and not sitemap_bad_hosts
    )
    discovery["/sitemap.xml"] = {
        "status": sitemap["final_status"],
        "loc_count": len(sitemap_locs),
        "parse_error": sitemap_parse_error,
        "loc_failures": sitemap_loc_failures,
        "bad_locs": sitemap_bad_hosts,
        "locs": sitemap_loc_results,
    }
    gates.append(
        GateResult(
            "Discovery: /sitemap.xml + all <loc> 200",
            sitemap_ok,
            f"status={sitemap['final_status']} locs={len(sitemap_locs)} failures={len(sitemap_loc_failures)}",
        )
    )

    llms = fetch_chain(urljoin(root_url, "/llms.txt"), timeout=timeout, insecure=insecure)
    llms_ok = (
        llms["final_status"] == 200
        and "text/plain" in llms["headers"].get("content-type", "").lower()
        and "LCR Car Rentals" in llms["text"]
        and "Bohol" in llms["text"]
    )
    discovery["/llms.txt"] = {
        "status": llms["final_status"],
        "bytes": llms["decoded_bytes"],
    }
    gates.append(
        GateResult(
            "AI Discovery: /llms.txt",
            llms_ok,
            f"status={llms['final_status']} bytes={llms['decoded_bytes']}",
        )
    )

    llms_full = fetch_chain(urljoin(root_url, "/llms-full.txt"), timeout=timeout, insecure=insecure)
    llms_full_ok = (
        llms_full["final_status"] == 200
        and "text/plain" in llms_full["headers"].get("content-type", "").lower()
        and "LCR Car Rentals" in llms_full["text"]
        and "Frequently Asked Questions" in llms_full["text"]
    )
    discovery["/llms-full.txt"] = {
        "status": llms_full["final_status"],
        "bytes": llms_full["decoded_bytes"],
    }
    gates.append(
        GateResult(
            "AI Discovery: /llms-full.txt",
            llms_full_ok,
            f"status={llms_full['final_status']} bytes={llms_full['decoded_bytes']}",
        )
    )

    favicon = fetch_chain(urljoin(root_url, "/favicon.ico"), timeout=timeout, insecure=insecure)
    favicon_ok = favicon["final_status"] == 200 and favicon["decoded_bytes"] > 0
    discovery["/favicon.ico"] = {
        "status": favicon["final_status"],
        "content_type": favicon["headers"].get("content-type"),
        "bytes": favicon["decoded_bytes"],
    }
    gates.append(
        GateResult(
            "Discovery: /favicon.ico",
            favicon_ok,
            f"status={favicon['final_status']} bytes={favicon['decoded_bytes']}",
        )
    )

    manifest = fetch_chain(urljoin(root_url, "/site.webmanifest"), timeout=timeout, insecure=insecure)
    manifest_json: dict[str, Any] | None = None
    if manifest["final_status"] == 200:
        try:
            manifest_json = json.loads(manifest["text"])
        except Exception:
            manifest_json = None
    manifest_ok = (
        manifest["final_status"] == 200
        and isinstance(manifest_json, dict)
        and bool(manifest_json.get("name"))
        and bool(manifest_json.get("icons"))
    )
    discovery["/site.webmanifest"] = {
        "status": manifest["final_status"],
        "content_type": manifest["headers"].get("content-type"),
        "valid_json": manifest_json is not None,
        "icon_count": len(manifest_json.get("icons", [])) if manifest_json else 0,
    }
    gates.append(
        GateResult(
            "Discovery: /site.webmanifest",
            manifest_ok,
            f"status={manifest['final_status']} icons={discovery['/site.webmanifest']['icon_count']}",
        )
    )
    report["discovery"] = discovery

    # 3. 10 User-Agent Simulation (0 blocking & 0 cloaking)
    ua_rows: list[dict[str, Any]] = []
    baseline_text_hash: str | None = None
    baseline_title: str | None = None
    baseline_status: int | None = None

    for ua_name, ua_str in USER_AGENTS.items():
        res = fetch_chain(
            root_url,
            headers={"User-Agent": ua_str},
            timeout=timeout,
            insecure=insecure,
        )
        parsed = inspect_html(res["text"], res["final_url"]) if res["text"] else {}
        text_hash = hashlib.sha256(
            (parsed.get("full_text") or "").encode("utf-8")
        ).hexdigest()[:16]
        norm_hash = hashlib.sha256(
            normalize_html_for_cloaking(res["text"]).encode("utf-8")
        ).hexdigest()[:16]
        blocked = res["final_status"] in (401, 403, 429, 503) or res["final_status"] != 200
        if ua_name == "Chrome Desktop":
            baseline_text_hash = text_hash
            baseline_title = parsed.get("title", "")
            baseline_status = res["final_status"]
        ua_rows.append(
            {
                "ua_name": ua_name,
                "status": res["final_status"],
                "blocked": blocked,
                "title": parsed.get("title", ""),
                "text_hash": text_hash,
                "norm_html_hash": norm_hash,
                "total_ms": res["total_ms"],
            }
        )

    blocked_uas = [r["ua_name"] for r in ua_rows if r["blocked"]]
    cloaked_uas = [
        r["ua_name"]
        for r in ua_rows
        if (
            r["status"] != baseline_status
            or r["title"] != baseline_title
            or r["text_hash"] != baseline_text_hash
        )
    ]
    report["user_agents"] = {
        "total": len(ua_rows),
        "blocked": blocked_uas,
        "cloaking_diffs": cloaked_uas,
        "results": ua_rows,
    }
    gates.append(
        GateResult(
            "User-Agents (10 bots: 0 blocked, 0 cloaking)",
            not blocked_uas and not cloaked_uas,
            f"blocked={len(blocked_uas)} cloaking_diffs={len(cloaked_uas)}",
        )
    )

    # 4. HTML Metadata, Schema & Hygiene across public pages + sampled sitemap fleet pages
    pages_to_inspect: list[str] = list(PUBLIC_HTML_ROUTES)
    for loc in sitemap_locs:
        p = urlparse(loc).path
        if p.startswith("/fleet/") and p not in pages_to_inspect:
            pages_to_inspect.append(p)
            if len(pages_to_inspect) >= len(PUBLIC_HTML_ROUTES) + 4:
                break

    page_reports: dict[str, Any] = {}
    html_failures: list[str] = []
    faq_text_for_rag = ""
    landing_text_for_rag = ""

    for path in pages_to_inspect:
        url = urljoin(root_url, path)
        res = landing if path == "/" else fetch_chain(url, timeout=timeout, insecure=insecure)
        html = res["text"]
        parsed = inspect_html(html, res["final_url"]) if html else {}
        if path == "/":
            landing_text_for_rag = parsed.get("full_text", "")
        elif path == "/faq/":
            faq_text_for_rag = parsed.get("full_text", "")

        issues: list[str] = []
        if res["final_status"] != 200:
            issues.append(f"status={res['final_status']}")
        if not parsed.get("title"):
            issues.append("missing <title>")
        if not parsed.get("meta_description"):
            issues.append("missing meta description")
        if not parsed.get("canonical"):
            issues.append("missing canonical")
        for og in ("og:title", "og:description", "og:url", "og:image", "og:type"):
            if not parsed.get("og_tags", {}).get(og):
                issues.append(f"missing {og}")
        for tw in ("twitter:card", "twitter:title", "twitter:description", "twitter:image"):
            if not parsed.get("twitter_tags", {}).get(tw):
                issues.append(f"missing {tw}")
        if not parsed.get("jsonld_valid_all"):
            issues.append("invalid/missing JSON-LD")
        if parsed.get("h1_count") != 1:
            issues.append(f"h1_count={parsed.get('h1_count')}")
        if not parsed.get("has_main"):
            issues.append("missing <main>")
        if parsed.get("dead_hash_links", 0) > 0:
            issues.append(f"dead href='#' count={parsed.get('dead_hash_links')}")
        lower_html = html.lower()
        if "example@gmail.com" in lower_html:
            issues.append("contains example@gmail.com")
        if "ui-avatars.com" in lower_html:
            issues.append("contains ui-avatars.com")

        # Expected Schema.org types per route
        types_set = set(parsed.get("schema_types", []))
        if path == "/" and not {"AutoRental", "WebSite"}.issubset(types_set):
            issues.append(f"missing AutoRental/WebSite schema (got {sorted(types_set)})")
        elif path == "/faq/" and "FAQPage" not in types_set:
            issues.append(f"missing FAQPage schema (got {sorted(types_set)})")
        elif path.startswith("/fleet/category/") or path.startswith("/fleet/brand/"):
            if "CollectionPage" not in types_set:
                issues.append(f"missing CollectionPage schema (got {sorted(types_set)})")
        elif path.startswith("/fleet/"):
            if not {"Car", "Product"}.issubset(types_set):
                issues.append(f"missing Car/Product schema (got {sorted(types_set)})")

        if issues:
            html_failures.append(f"{path}: {', '.join(issues)}")

        page_reports[path] = {
            "status": res["final_status"],
            "title": parsed.get("title"),
            "canonical": parsed.get("canonical"),
            "h1_count": parsed.get("h1_count"),
            "schema_types": parsed.get("schema_types"),
            "dead_hash_links": parsed.get("dead_hash_links"),
            "issues": issues,
        }

    report["pages"] = page_reports
    gates.append(
        GateResult(
            f"HTML Metadata, Schema & Hygiene ({len(pages_to_inspect)} pages)",
            len(html_failures) == 0,
            "all clean" if not html_failures else "; ".join(html_failures[:3]),
        )
    )

    # 5. AI Chat / RAG Ingestion (9/9 dimensions across /, /faq/, /llms-full.txt)
    combined_rag_corpus = "\n\n".join(
        [landing_text_for_rag, faq_text_for_rag, llms_full["text"]]
    )
    rag_eval = evaluate_rag_dimensions(combined_rag_corpus)
    report["ai_rag_ingestion"] = rag_eval
    missing_dims = [
        k for k, v in rag_eval["dimensions"].items() if not v["passed"]
    ]
    gates.append(
        GateResult(
            "AI Chat / RAG Ingestion (9/9 dimensions)",
            rag_eval["all_passed"],
            f"{rag_eval['passed_count']}/{rag_eval['total_count']} passed"
            + (f" missing={missing_dims}" if missing_dims else ""),
        )
    )

    # 6. Private/Auth/Admin/Fragment noindex & 404 noindex
    noindex_results: dict[str, Any] = {}
    noindex_failures: list[str] = []
    for path in NOINDEX_ROUTES:
        res = single_get(urljoin(root_url, path), timeout=timeout, insecure=insecure)
        x_robots = res["headers"].get("x-robots-tag", "").lower()
        parsed = inspect_html(res["text"], res["url"]) if res["text"] else {}
        meta_robots = (parsed.get("meta_robots") or "").lower()
        has_noindex = ("noindex" in x_robots) or ("noindex" in meta_robots)
        noindex_results[path] = {
            "status": res["status_code"],
            "x_robots_tag": x_robots or None,
            "meta_robots": meta_robots or None,
            "has_noindex": has_noindex,
        }
        if not has_noindex:
            noindex_failures.append(f"{path} (status={res['status_code']})")

    not_found_path = "/this-route-does-not-exist-seo-audit-404/"
    nf = fetch_chain(urljoin(root_url, not_found_path), timeout=timeout, insecure=insecure)
    nf_x_robots = nf["headers"].get("x-robots-tag", "").lower()
    nf_parsed = inspect_html(nf["text"], nf["final_url"]) if nf["text"] else {}
    nf_meta_robots = (nf_parsed.get("meta_robots") or "").lower()
    nf_has_noindex = ("noindex" in nf_x_robots) or ("noindex" in nf_meta_robots)
    nf_ok = nf["final_status"] == 404 and nf_has_noindex
    noindex_results[not_found_path] = {
        "status": nf["final_status"],
        "x_robots_tag": nf_x_robots or None,
        "meta_robots": nf_meta_robots or None,
        "has_noindex": nf_has_noindex,
    }
    report["noindex_and_404"] = noindex_results

    gates.append(
        GateResult(
            "Noindex on Private/Auth/Admin/Fragment Routes",
            len(noindex_failures) == 0,
            f"{len(NOINDEX_ROUTES) - len(noindex_failures)}/{len(NOINDEX_ROUTES)} enforced"
            + (f" missing={noindex_failures}" if noindex_failures else ""),
        )
    )
    gates.append(
        GateResult(
            "404 Status + Noindex on Nonexistent URL",
            nf_ok,
            f"status={nf['final_status']} noindex={nf_has_noindex}",
        )
    )

    report["meta"]["finished_at_utc"] = datetime.now(UTC).isoformat()
    report["gates"] = [
        {"name": g.name, "passed": g.passed, "detail": g.detail} for g in gates
    ]
    report["all_gates_passed"] = all(g.passed for g in gates)
    return report, gates


def format_gate_table(gates: list[GateResult]) -> str:
    col1 = max(len("Gate"), *(len(g.name) for g in gates))
    col2 = 6
    lines = [
        f"{'Gate'.ljust(col1)} | {'Status'.ljust(col2)} | Details",
        f"{'-' * col1}-+-{'-' * col2}-+-{'-' * 40}",
    ]
    for g in gates:
        status = "PASS" if g.passed else "FAIL"
        lines.append(f"{g.name.ljust(col1)} | {status.ljust(col2)} | {g.detail}")
    passed_count = sum(1 for g in gates if g.passed)
    lines.append(f"{'-' * col1}-+-{'-' * col2}-+-{'-' * 40}")
    lines.append(f"Summary: {passed_count}/{len(gates)} gates passed")
    return "\n".join(lines)


def build_markdown(report: dict[str, Any], gates: list[GateResult]) -> str:
    lines = [
        "# Live SEO & AI Visibility Audit Report",
        "",
        f"- **Target:** `{report['meta']['base_url']}`",
        f"- **Timestamp (UTC):** `{report['meta']['started_at_utc']}` -> `{report['meta']['finished_at_utc']}`",
        f"- **Overall Result:** `{'PASS' if report['all_gates_passed'] else 'FAIL'}`",
        "",
        "## Gate Summary",
        "",
        "| Gate | Status | Details |",
        "|---|---|---|",
    ]
    for g in gates:
        detail = g.detail.replace("|", "\\|")
        lines.append(f"| {g.name} | **{'PASS' if g.passed else 'FAIL'}** | {detail} |")

    lines.extend(
        [
            "",
            "## AI Chat / RAG Ingestion Dimensions",
            "",
            "| Dimension | Status | Matched Signals |",
            "|---|---|---|",
        ]
    )
    for dim, info in report["ai_rag_ingestion"]["dimensions"].items():
        status = "PASS" if info["passed"] else "FAIL"
        matched = ", ".join(info["matched"]) or "None"
        lines.append(f"| `{dim}` | **{status}** | {matched} |")

    lines.extend(
        [
            "",
            "## User-Agent Crawl Matrix",
            "",
            "| User-Agent | Status | Blocked | Text Hash | Time (ms) |",
            "|---|---:|---|---|---:|",
        ]
    )
    for row in report["user_agents"]["results"]:
        lines.append(
            f"| `{row['ua_name']}` | {row['status']} | {row['blocked']} | "
            f"`{row['text_hash']}` | {row['total_ms']} |"
        )
    return "\n".join(lines) + "\n"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Zero-dependency live SEO, Crawler, AI-Bot & RAG Visibility Audit CLI."
    )
    parser.add_argument(
        "--base-url",
        required=True,
        help="Target base URL (e.g. https://car-rental-4di1.onrender.com or http://127.0.0.1:8000)",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit with code 1 if any audit gate fails.",
    )
    parser.add_argument("--json-out", type=Path, default=None, help="Optional JSON output path.")
    parser.add_argument("--md-out", type=Path, default=None, help="Optional Markdown summary path.")
    parser.add_argument("--timeout", type=float, default=30.0, help="Warm HTTP request timeout (s).")
    parser.add_argument(
        "--cold-timeout", type=float, default=95.0, help="Initial cold-start timeout (s)."
    )
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="Disable TLS certificate verification (for self-signed local targets only).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report, gates = run_audit(
        args.base_url,
        timeout=args.timeout,
        cold_timeout=args.cold_timeout,
        insecure=args.insecure,
    )
    print(format_gate_table(gates))

    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        print(f"Wrote JSON report -> {args.json_out}")

    if args.md_out:
        args.md_out.parent.mkdir(parents=True, exist_ok=True)
        args.md_out.write_text(build_markdown(report, gates), encoding="utf-8")
        print(f"Wrote Markdown report -> {args.md_out}")

    if args.strict and not report["all_gates_passed"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
