"""Deterministic SEO, AI Chat SEO (GEO/AEO), structured data, header, and security tests."""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import tempfile
import xml.etree.ElementTree as ET
from decimal import Decimal
from html.parser import HTMLParser
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from PIL import Image

from apps.bookings.models import PickupLocation
from apps.rentals.models import Car, CarInstance, Driver
from apps.users.models import Profile
from config.seo.schema import serialize_json_ld

SITEMAP_NS = {
    "sm": "http://www.sitemaps.org/schemas/sitemap/0.9",
    "image": "http://www.google.com/schemas/sitemap-image/1.1",
}


def _make_test_image(name: str = "car.png") -> SimpleUploadedFile:
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), color=(37, 99, 235)).save(buf, format="PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


class _PageInspector(HTMLParser):
    """Lightweight HTML inspector for deterministic SEO/GEO assertions."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_title = False
        self.title_parts: list[str] = []
        self.meta_tags: list[dict[str, str]] = []
        self.link_tags: list[dict[str, str]] = []
        self.in_jsonld = False
        self.jsonld_parts: list[str] = []
        self.jsonld_blocks: list[str] = []
        self.h1_count = 0
        self.hrefs: list[str] = []
        self.pagination_hrefs: list[str] = []
        self._in_pagination_nav = False
        self._nav_depth = 0
        self.tags_seen: set[str] = set()
        self.content_opacity_traps: list[str] = []
        self.scroll_reveal_hits: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        self.tags_seen.add(t)
        attr_map = {k.lower(): (v if v is not None else "") for k, v in attrs}
        cls = attr_map.get("class", "")
        style = attr_map.get("style", "")

        if "scroll-reveal" in cls.split():
            self.scroll_reveal_hits.append(t)

        if t in ("main", "section", "article"):
            if re.search(r"opacity\s*:\s*0(?:\s*;|\s*$)", style, re.I) or (
                "opacity-0" in cls.split()
            ):
                self.content_opacity_traps.append(f"<{t} class={cls!r} style={style!r}>")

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
        elif t == "h1":
            self.h1_count += 1
        elif t == "nav":
            if attr_map.get("aria-label", "").strip().lower() == "fleet pagination":
                self._in_pagination_nav = True
                self._nav_depth = 1
            elif self._in_pagination_nav:
                self._nav_depth += 1
        elif t == "a":
            href = attr_map.get("href", "").strip()
            self.hrefs.append(href)
            if self._in_pagination_nav:
                self.pagination_hrefs.append(href)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "title":
            self.in_title = False
        elif t == "script" and self.in_jsonld:
            self.jsonld_blocks.append("".join(self.jsonld_parts).strip())
            self.in_jsonld = False
            self.jsonld_parts = []
        elif t == "nav" and self._in_pagination_nav:
            self._nav_depth -= 1
            if self._nav_depth <= 0:
                self._in_pagination_nav = False

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title_parts.append(data)
        if self.in_jsonld:
            self.jsonld_parts.append(data)

    @property
    def title(self) -> str:
        return re.sub(r"\s+", " ", "".join(self.title_parts)).strip()

    def meta_by_name(self, name: str) -> str | None:
        target = name.lower()
        for m in self.meta_tags:
            if m.get("name", "").lower() == target:
                return m.get("content", "")
        return None

    def meta_by_property(self, prop: str) -> str | None:
        target = prop.lower()
        for m in self.meta_tags:
            if m.get("property", "").lower() == target:
                return m.get("content", "")
        return None

    def canonical(self) -> str | None:
        for lk in self.link_tags:
            if "canonical" in lk.get("rel", "").lower().split():
                return lk.get("href", "")
        return None

    def link_href_by_rel(self, rel_name: str) -> str | None:
        target = rel_name.lower()
        for lk in self.link_tags:
            if target in lk.get("rel", "").lower().split():
                return lk.get("href", "")
        return None

    def has_llms_alternate(self) -> bool:
        for lk in self.link_tags:
            rels = lk.get("rel", "").lower().split()
            if (
                "alternate" in rels
                and lk.get("type", "").lower() == "text/plain"
                and lk.get("title", "") == "LLMs.txt"
                and lk.get("href", "").endswith("/llms.txt")
            ):
                return True
        return False

    def parsed_jsonld_nodes(self) -> list[dict]:
        nodes: list[dict] = []
        for raw in self.jsonld_blocks:
            obj = json.loads(raw)
            if isinstance(obj, dict) and "@graph" in obj:
                nodes.extend(n for n in obj["@graph"] if isinstance(n, dict))
            elif isinstance(obj, dict):
                nodes.append(obj)
            elif isinstance(obj, list):
                nodes.extend(n for n in obj if isinstance(n, dict))
        return nodes


def _parse_html(html: str) -> _PageInspector:
    parser = _PageInspector()
    parser.feed(html)
    parser.close()
    return parser


def _node_types(node: dict) -> set[str]:
    t = node.get("@type")
    if isinstance(t, list):
        return {str(x) for x in t}
    if t:
        return {str(t)}
    return set()


def _collect_id_references(obj: object) -> set[str]:
    """Recursively find all single-key {'@id': '...'} reference targets in JSON-LD."""
    refs: set[str] = set()
    if isinstance(obj, dict):
        if set(obj.keys()) == {"@id"} and isinstance(obj["@id"], str):
            refs.add(obj["@id"])
        else:
            for val in obj.values():
                refs.update(_collect_id_references(val))
    elif isinstance(obj, list):
        for item in obj:
            refs.update(_collect_id_references(item))
    return refs


class SEOAuditInvariantTests(TestCase):
    """Comprehensive deterministic SEO, AI Chat SEO (GEO/AEO), and security gate tests."""

    @classmethod
    def setUpClass(cls):
        cls._temp_media_dir = tempfile.mkdtemp(prefix="lcr_seo_test_media_")
        cls._media_override = override_settings(MEDIA_ROOT=cls._temp_media_dir)
        cls._media_override.enable()
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        try:
            super().tearDownClass()
        finally:
            cls._media_override.disable()
            shutil.rmtree(cls._temp_media_dir, ignore_errors=True)

    @classmethod
    def setUpTestData(cls):
        cls.office = PickupLocation.objects.create(
            name="Tagbilaran City Main Office",
            google_maps_link="https://maps.google.com/?q=9.6500,123.8530",
            latitude=9.6500,
            longitude=123.8530,
            is_rental_office=True,
        )
        cls.airport = PickupLocation.objects.create(
            name="Bohol-Panglao International Airport",
            google_maps_link="https://maps.google.com/?q=9.5764,123.7736",
            latitude=9.5764,
            longitude=123.7736,
            is_rental_office=False,
        )

        cls.sedan = Car.objects.create(
            name="Vios 1.3 XLE",
            brand=Car.Brand.TOYOTA,
            image=_make_test_image("vios.png"),
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            category=Car.Category.SEDAN,
            driver_available=True,
            driver_price_per_day=Decimal("1500.00"),
            driver_weekend_rate=Decimal("2000.00"),
            seats=5,
            price=Decimal("2200.00"),
            plate_number="LEGACY-PLATE-1001",
            status=Car.Status.AVAILABLE,
        )
        cls.sedan_instance = CarInstance.objects.create(
            car=cls.sedan,
            plate_number="SECRET-PLATE-9981",
            status=CarInstance.Status.AVAILABLE,
            mileage=15200,
        )

        cls.suv = Car.objects.create(
            name="Fortuner 2.4 G",
            brand=Car.Brand.TOYOTA,
            image=_make_test_image("fortuner.png"),
            fuel_type=Car.FuelType.DIESEL,
            transmission=Car.Transmission.AUTOMATIC,
            category=Car.Category.SUV,
            driver_available=True,
            driver_price_per_day=Decimal("1500.00"),
            driver_weekend_rate=Decimal("2000.00"),
            seats=7,
            price=Decimal("4500.00"),
            status=Car.Status.AVAILABLE,
        )
        CarInstance.objects.create(
            car=cls.suv,
            plate_number="SECRET-PLATE-9982",
            status=CarInstance.Status.AVAILABLE,
            mileage=8400,
        )

        cls.maintenance_car = Car.objects.create(
            name="Hidden Maintenance Van",
            brand=Car.Brand.NISSAN,
            image=_make_test_image("van.png"),
            fuel_type=Car.FuelType.DIESEL,
            transmission=Car.Transmission.MANUAL,
            category=Car.Category.VAN,
            seats=10,
            price=Decimal("5000.00"),
            status=Car.Status.MAINTENANCE,
        )
        CarInstance.objects.create(
            car=cls.maintenance_car,
            plate_number="SECRET-PLATE-MAINT",
            status=CarInstance.Status.MAINTENANCE,
            mileage=99000,
        )

        cls.driver = Driver.objects.create(
            first_name="Juan",
            last_name="DelaCruzPrivate",
            phone_number="+639179998877",
            license_front=_make_test_image("lic_front.png"),
            license_back=_make_test_image("lic_back.png"),
            status=Driver.Status.AVAILABLE,
        )

        cls.customer = User.objects.create_user(
            username="private_customer_99",
            email="private.customer.secret@example.org",
            password="StrongPassword123!",
        )
        cls.customer_profile, _ = Profile.objects.get_or_create(user=cls.customer)
        cls.customer_profile.phone = "+639185554433"
        cls.customer_profile.fb_username = "secret_fb_handle_99"
        cls.customer_profile.save()

    def setUp(self):
        cache.clear()
        self.client = Client()

    def _public_routes(self) -> list[str]:
        return [
            "/",
            "/rentals/home/",
            self.sedan.get_absolute_url(),
            f"/fleet/category/{Car.Category.SEDAN}/",
            f"/fleet/brand/{Car.Brand.TOYOTA}/",
            "/about/",
            "/services/",
            "/faq/",
            "/terms/",
            "/privacy/",
        ]

    # ------------------------------------------------------------------
    # 1. Public Routes Metadata, Semantic HTML & Hygiene Invariants
    # ------------------------------------------------------------------
    def test_public_routes_return_200_with_complete_seo_metadata_and_hygiene(self):
        required_og = (
            "og:type",
            "og:site_name",
            "og:locale",
            "og:title",
            "og:description",
            "og:url",
            "og:image",
        )
        required_twitter = (
            "twitter:card",
            "twitter:title",
            "twitter:description",
            "twitter:image",
        )

        for route in self._public_routes():
            with self.subTest(route=route):
                resp = self.client.get(route)
                self.assertEqual(resp.status_code, 200)
                html = resp.content.decode("utf-8")
                parsed = _parse_html(html)

                self.assertTrue(parsed.title, f"Empty <title> on {route}")
                desc = parsed.meta_by_name("description")
                self.assertTrue(desc and len(desc) >= 40, f"Weak description on {route}")

                canonical = parsed.canonical()
                self.assertTrue(canonical, f"Missing canonical on {route}")
                parsed_canon = urlparse(canonical)
                self.assertIn(parsed_canon.scheme, ("http", "https"))
                self.assertEqual(
                    parsed_canon.query,
                    "",
                    f"Canonical should not contain query params on {route}: {canonical}",
                )

                robots = (parsed.meta_by_name("robots") or "").lower()
                self.assertIn("index", robots)
                self.assertNotIn("noindex", robots)

                for prop in required_og:
                    val = parsed.meta_by_property(prop)
                    self.assertTrue(val, f"Missing {prop} on {route}")
                for name in required_twitter:
                    val = parsed.meta_by_name(name)
                    self.assertTrue(val, f"Missing {name} on {route}")

                self.assertTrue(
                    parsed.has_llms_alternate(),
                    f"Missing <link rel='alternate' type='text/plain' title='LLMs.txt'> on {route}",
                )

                self.assertEqual(
                    parsed.h1_count,
                    1,
                    f"Expected exactly 1 <h1> on {route}, found {parsed.h1_count}",
                )
                for landmark in ("main", "header", "nav", "footer"):
                    self.assertIn(
                        landmark,
                        parsed.tags_seen,
                        f"Missing <{landmark}> landmark on {route}",
                    )

                self.assertNotIn("#", parsed.hrefs, f"Dead href='#' link found on {route}")
                html_lower = html.lower()
                self.assertNotIn("example@gmail.com", html_lower)
                self.assertNotIn("ui-avatars.com", html_lower)
                self.assertNotIn("since 2010", html_lower)
                self.assertNotIn("scroll-reveal", html_lower)
                self.assertEqual(parsed.scroll_reveal_hits, [])
                self.assertEqual(
                    parsed.content_opacity_traps,
                    [],
                    f"Content-hiding opacity trap on {route}: {parsed.content_opacity_traps}",
                )
                self.assertNotIn(".page-content-wrapper {\n        opacity: 0", html_lower)

    def test_canonical_strips_junk_query_params_and_normalizes_rentals_home(self):
        resp_junk = self.client.get("/?utm_source=fb&gclid=12345&brand=toyota")
        self.assertEqual(resp_junk.status_code, 200)
        canon_junk = _parse_html(resp_junk.content.decode("utf-8")).canonical()
        self.assertEqual(canon_junk, "http://testserver/")

        resp_alias = self.client.get("/rentals/home/")
        self.assertEqual(resp_alias.status_code, 200)
        canon_alias = _parse_html(resp_alias.content.decode("utf-8")).canonical()
        self.assertEqual(canon_alias, "http://testserver/")

    # ------------------------------------------------------------------
    # 2. JSON-LD Schema.org Validity & XSS Escaping
    # ------------------------------------------------------------------
    def test_json_ld_valid_and_expected_schema_types_on_all_public_pages(self):
        route_expectations = {
            "/": {"AutoRental", "WebSite", "ItemList"},
            self.sedan.get_absolute_url(): {"Car", "Product", "BreadcrumbList"},
            f"/fleet/category/{Car.Category.SEDAN}/": {
                "CollectionPage",
                "ItemList",
                "BreadcrumbList",
            },
            f"/fleet/brand/{Car.Brand.TOYOTA}/": {
                "CollectionPage",
                "ItemList",
                "BreadcrumbList",
            },
            "/about/": {"AboutPage", "AutoRental", "WebSite", "BreadcrumbList"},
            "/services/": {"WebPage", "Service", "AutoRental", "WebSite", "BreadcrumbList"},
            "/faq/": {"FAQPage", "AutoRental", "WebSite", "BreadcrumbList"},
            "/terms/": {"WebPage", "AutoRental", "WebSite", "BreadcrumbList"},
            "/privacy/": {"WebPage", "AutoRental", "WebSite", "BreadcrumbList"},
        }

        for route, expected_types in route_expectations.items():
            with self.subTest(route=route):
                resp = self.client.get(route)
                self.assertEqual(resp.status_code, 200)
                parsed = _parse_html(resp.content.decode("utf-8"))
                self.assertGreaterEqual(
                    len(parsed.jsonld_blocks),
                    1,
                    f"No JSON-LD script block on {route}",
                )
                nodes = parsed.parsed_jsonld_nodes()
                seen_types = set().union(*(_node_types(n) for n in nodes))
                for exp in expected_types:
                    self.assertIn(
                        exp,
                        seen_types,
                        f"Missing @type={exp} in JSON-LD on {route} (found {seen_types})",
                    )

                # Zero dangling @id references (/#business, /#website, etc.)
                defined_ids = {
                    n["@id"] for n in nodes if isinstance(n.get("@id"), str)
                }
                referenced_ids = _collect_id_references(nodes)
                self.assertTrue(
                    referenced_ids.issubset(defined_ids),
                    f"Dangling @id references on {route}: {referenced_ids - defined_ids}",
                )

                # Verify WebSite SearchAction & ItemList Offers on homepage
                if route == "/":
                    website = next(n for n in nodes if "WebSite" in _node_types(n))
                    action = website.get("potentialAction", {})
                    self.assertEqual(action.get("@type"), "SearchAction")
                    self.assertIn("{search_term_string}", action["target"]["urlTemplate"])
                    item_list = next(n for n in nodes if "ItemList" in _node_types(n))
                    first_offer = item_list["itemListElement"][0]["item"]["offers"]
                    self.assertEqual(
                        first_offer["priceSpecification"]["unitCode"], "DAY"
                    )
                    self.assertTrue(first_offer.get("priceValidUntil"))
                    self.assertEqual(
                        first_offer["seller"]["@id"], "http://testserver/#business"
                    )

                # Verify Car+Product Offer PHP currency, UnitPriceSpecification, priceValidUntil & seller
                if route == self.sedan.get_absolute_url():
                    car_node = next(n for n in nodes if "Car" in _node_types(n))
                    self.assertIn("Product", _node_types(car_node))
                    offer = car_node.get("offers", {})
                    self.assertEqual(offer.get("@type"), "Offer")
                    self.assertEqual(offer.get("priceCurrency"), "PHP")
                    self.assertEqual(offer.get("price"), "2200.00")
                    self.assertTrue(offer.get("priceValidUntil"))
                    self.assertEqual(
                        offer.get("seller", {}).get("@id"),
                        "http://testserver/#business",
                    )
                    spec = offer.get("priceSpecification", {})
                    self.assertEqual(spec.get("@type"), "UnitPriceSpecification")
                    self.assertEqual(spec.get("unitCode"), "DAY")
                    self.assertEqual(spec.get("priceCurrency"), "PHP")
                    self.assertTrue(offer.get("availability", "").startswith("https://schema.org/"))

                # Verify Service + OfferCatalog on /services/
                if route == "/services/":
                    svc = next(n for n in nodes if "Service" in _node_types(n))
                    catalog = svc.get("hasOfferCatalog", {})
                    self.assertEqual(catalog.get("@type"), "OfferCatalog")
                    offers = catalog.get("itemListElement", [])
                    self.assertGreaterEqual(len(offers), 3)
                    offer_names = " ".join(o.get("name", "") for o in offers).lower()
                    self.assertIn("self-drive", offer_names)
                    self.assertIn("chauffeur", offer_names)

                # Verify FAQPage mainEntity on /faq/
                if route == "/faq/":
                    faq_node = next(n for n in nodes if "FAQPage" in _node_types(n))
                    main_entity = faq_node.get("mainEntity", [])
                    self.assertGreaterEqual(len(main_entity), 5)
                    for qa in main_entity:
                        self.assertEqual(qa.get("@type"), "Question")
                        self.assertTrue(qa.get("name"))
                        self.assertEqual(qa["acceptedAnswer"]["@type"], "Answer")
                        self.assertTrue(qa["acceptedAnswer"]["text"])

                # Verify BreadcrumbList 1-indexed positions wherever present
                for bc in (n for n in nodes if "BreadcrumbList" in _node_types(n)):
                    items = bc.get("itemListElement", [])
                    self.assertGreaterEqual(len(items), 2)
                    positions = [item["position"] for item in items]
                    self.assertEqual(positions, list(range(1, len(items) + 1)))

    def test_json_ld_xss_escaping_in_car_name(self):
        payload = 'Vios </script><script>alert("xss")</script><!--'
        serialized = serialize_json_ld({"name": payload})
        self.assertNotIn("</script>", serialized)
        self.assertIn(r"<\/script>", serialized)
        self.assertNotIn("<!--", serialized)
        self.assertEqual(json.loads(serialized)["name"], payload)

        xss_car = Car.objects.create(
            name=payload,
            brand=Car.Brand.TOYOTA,
            image=_make_test_image("xss.png"),
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            category=Car.Category.SEDAN,
            seats=5,
            price=Decimal("2300.00"),
            status=Car.Status.AVAILABLE,
        )
        CarInstance.objects.create(
            car=xss_car,
            plate_number="XSS-SAFE-001",
            status=CarInstance.Status.AVAILABLE,
            mileage=1000,
        )

        resp = self.client.get(xss_car.get_absolute_url())
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode("utf-8")
        # Ensure the raw malicious script breakout is NOT injected into HTML
        self.assertNotIn('<script>alert("xss")</script>', html)
        self.assertIn(r"<\/script>", html)

        parsed = _parse_html(html)
        nodes = parsed.parsed_jsonld_nodes()
        car_node = next(n for n in nodes if "Car" in _node_types(n))
        self.assertEqual(car_node["name"], payload)

    # ------------------------------------------------------------------
    # 3. /robots.txt
    # ------------------------------------------------------------------
    def test_robots_txt_allows_search_and_ai_bots_and_disallows_private_routes(self):
        resp = self.client.get("/robots.txt")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp["Content-Type"].lower().startswith("text/plain"))
        body = resp.content.decode("utf-8")

        for bot in (
            "Googlebot",
            "Bingbot",
            "OAI-SearchBot",
            "GPTBot",
            "PerplexityBot",
            "ClaudeBot",
        ):
            self.assertIn(f"User-agent: {bot}\nAllow: /", body)

        for disallowed in (
            "/admin/",
            "/admin_panel/",
            "/accounts/",
            "/bookings/",
            "/rentals/filter-cars/",
            "/rentals/search-cars/",
            "/rentals/book-car/",
        ):
            self.assertIn(f"Disallow: {disallowed}", body)

        self.assertRegex(body, r"(?m)^Sitemap:\s+https?://\S+/sitemap\.xml$")
        self.assertRegex(body, r"(?m)^#\s*LLMs\.txt:\s+https?://\S+/llms\.txt$")
        self.assertRegex(body, r"(?m)^#\s*LLMs-Full:\s+https?://\S+/llms-full\.txt$")

    # ------------------------------------------------------------------
    # 4. /sitemap.xml
    # ------------------------------------------------------------------
    def test_sitemap_xml_contains_public_and_active_fleet_and_excludes_private_or_inactive(self):
        resp = self.client.get("/sitemap.xml")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp["Content-Type"].lower().startswith("application/xml"))
        xml_text = resp.content.decode("utf-8")
        root = ET.fromstring(resp.content)  # noqa: S314

        url_els = root.findall("sm:url", SITEMAP_NS)
        locs = [el.findtext("sm:loc", default="", namespaces=SITEMAP_NS) for el in url_els]
        paths = [urlparse(loc).path for loc in locs]

        for required_path in ("/", "/about/", "/services/", "/faq/", "/terms/", "/privacy/"):
            self.assertIn(required_path, paths)

        self.assertIn(self.sedan.get_absolute_url(), paths)
        self.assertIn(self.suv.get_absolute_url(), paths)
        self.assertIn(f"/fleet/category/{Car.Category.SEDAN}/", paths)
        self.assertIn(f"/fleet/brand/{Car.Brand.TOYOTA}/", paths)

        # Verify active car entry has <lastmod> and <image:image>
        sedan_el = next(
            el
            for el in url_els
            if urlparse(el.findtext("sm:loc", default="", namespaces=SITEMAP_NS)).path
            == self.sedan.get_absolute_url()
        )
        self.assertTrue(sedan_el.findtext("sm:lastmod", default="", namespaces=SITEMAP_NS))
        image_el = sedan_el.find("image:image", SITEMAP_NS)
        self.assertIsNotNone(image_el, "Active car with image must include <image:image>")
        self.assertTrue(image_el.findtext("image:loc", default="", namespaces=SITEMAP_NS))

        # Exclusions: no example.com, no admin/login, no maintenance-only car
        self.assertNotIn("example.com", xml_text)
        self.assertNotIn("/admin", xml_text)
        self.assertNotIn("/users/login", xml_text)
        self.assertNotIn(self.maintenance_car.slug, xml_text)

    # ------------------------------------------------------------------
    # 5. /llms.txt and /llms-full.txt
    # ------------------------------------------------------------------
    def test_llms_txt_and_llms_full_txt_contain_complete_bohol_facts(self):
        resp_index = self.client.get("/llms.txt")
        self.assertEqual(resp_index.status_code, 200)
        self.assertTrue(resp_index["Content-Type"].lower().startswith("text/plain"))
        txt_index = resp_index.content.decode("utf-8")

        resp_full = self.client.get("/llms-full.txt")
        self.assertEqual(resp_full.status_code, 200)
        self.assertTrue(resp_full["Content-Type"].lower().startswith("text/plain"))
        txt_full = resp_full.content.decode("utf-8")

        for body in (txt_index, txt_full):
            self.assertIn("LCR Car Rentals", body)
            self.assertIn("Bohol", body)
            self.assertIn("Tagbilaran City", body)
            self.assertIn("Vios 1.3 XLE", body)
            self.assertIn("2,200", body)
            self.assertIn("₱1,500", body)
            self.assertIn("₱2,000", body)
            self.assertIn("Tagbilaran City Main Office", body)
            self.assertIn("Bohol-Panglao International Airport", body)
            self.assertIn("Monday–Saturday, 8:00 AM – 6:00 PM PHT", body)
            self.assertIn("2.6%", body)
            self.assertIn("0%", body)
            self.assertNotIn("cebu", body.lower())

        # Full knowledge base also verifies policies, disambiguation & FAQs
        self.assertIn("No-Refund", txt_full)
        self.assertIn("Valid Government-Issued ID", txt_full)
        self.assertIn("Valid Driver's License", txt_full)
        self.assertIn("## Frequently Asked Questions", txt_full)
        self.assertIn("unrelated to any LCR businesses outside Bohol", txt_full)

    # ------------------------------------------------------------------
    # 6. /favicon.ico and /site.webmanifest
    # ------------------------------------------------------------------
    def test_favicon_and_site_webmanifest(self):
        fav = self.client.get("/favicon.ico")
        self.assertEqual(fav.status_code, 200)
        self.assertIn("image/x-icon", fav["Content-Type"].lower())
        self.assertGreater(len(fav.content), 100)

        manifest_resp = self.client.get("/site.webmanifest")
        self.assertEqual(manifest_resp.status_code, 200)
        self.assertIn("application/manifest+json", manifest_resp["Content-Type"].lower())
        manifest = json.loads(manifest_resp.content.decode("utf-8"))
        self.assertEqual(manifest.get("name"), "LCR Car Rentals")
        self.assertTrue(manifest.get("icons"))
        self.assertGreaterEqual(len(manifest["icons"]), 2)

    # ------------------------------------------------------------------
    # 7. Legacy 301 Redirects & Unknown Slug 404s
    # ------------------------------------------------------------------
    def test_legacy_about_redirects_301_to_canonical_about(self):
        for legacy_path in ("/rentals/about/", "/users/about/"):
            with self.subTest(legacy_path=legacy_path):
                resp = self.client.get(legacy_path, follow=False)
                self.assertEqual(resp.status_code, 301)
                self.assertEqual(resp["Location"], "/about/")
                self.assertIsNone(
                    resp.get("X-Robots-Tag"),
                    f"301 redirect {legacy_path} should not emit X-Robots-Tag",
                )

    def test_unknown_fleet_slugs_return_404_with_branded_template_and_noindex(self):
        for path in (
            "/fleet/unknown-car-slug-xyz/",
            "/fleet/category/nonexistent-category/",
            "/fleet/brand/nonexistent-brand/",
        ):
            with self.subTest(path=path):
                resp = self.client.get(path)
                self.assertEqual(resp.status_code, 404)
                html = resp.content.decode("utf-8")
                self.assertIn("Page Not Found", html)
                self.assertIn("Browse Available Fleet", html)
                parsed = _parse_html(html)
                robots = (parsed.meta_by_name("robots") or "").lower()
                self.assertIn("noindex", robots)

    # ------------------------------------------------------------------
    # 8. X-Robots-Tag & noindex Enforcement
    # ------------------------------------------------------------------
    def test_x_robots_tag_and_noindex_on_private_auth_admin_api_and_fragments(self):
        noindex_nofollow_routes = (
            "/users/login/",
            "/users/",
            "/admin_panel/",
            "/accounts/login/",
            f"/bookings/api/occupied-dates/{self.sedan.id}/",
            "/healthz",
        )
        for path in noindex_nofollow_routes:
            with self.subTest(path=path):
                resp = self.client.get(path)
                header = (resp.get("X-Robots-Tag") or "").lower()
                self.assertIn("noindex", header, f"Missing X-Robots-Tag noindex on {path}")
                self.assertIn("nofollow", header, f"Missing nofollow on {path}")

        for html_auth_path in ("/users/login/", "/users/", "/admin_panel/"):
            with self.subTest(html_auth_path=html_auth_path):
                resp = self.client.get(html_auth_path)
                self.assertEqual(resp.status_code, 200)
                robots = (_parse_html(resp.content.decode("utf-8")).meta_by_name("robots") or "").lower()
                self.assertIn("noindex", robots)

        for fragment_path in ("/rentals/filter-cars/", "/rentals/search-cars/"):
            with self.subTest(fragment_path=fragment_path):
                resp = self.client.get(fragment_path)
                self.assertEqual(resp.status_code, 200)
                header = (resp.get("X-Robots-Tag") or "").lower()
                self.assertIn("noindex", header)
                self.assertIn("follow", header)

    # ------------------------------------------------------------------
    # 9. CANONICAL_HOST Middleware Redirect + /healthz Exemption
    # ------------------------------------------------------------------
    def test_canonical_host_middleware_redirects_mismatched_host_except_healthz(self):
        with self.settings(ALLOWED_HOSTS=["*"]), patch.dict(
            os.environ, {"CANONICAL_HOST": "lcrrentals.com"}
        ):
            resp = self.client.get(
                "/about/?ref=promo",
                HTTP_HOST="car-rental-4di1.onrender.com",
            )
            self.assertEqual(resp.status_code, 301)
            self.assertEqual(resp["Location"], "http://lcrrentals.com/about/?ref=promo")

            # Matching canonical host does not redirect
            ok_resp = self.client.get("/about/", HTTP_HOST="lcrrentals.com")
            self.assertEqual(ok_resp.status_code, 200)

            # /healthz is always exempt from host redirects
            health_resp = self.client.get(
                "/healthz",
                HTTP_HOST="car-rental-4di1.onrender.com",
            )
            self.assertEqual(health_resp.status_code, 200)
            self.assertEqual(health_resp.content, b"ok")

    # ------------------------------------------------------------------
    # 10. Anonymous Cache-Control: public & Zero Set-Cookie on Info/Discovery Routes
    # ------------------------------------------------------------------
    def test_anonymous_public_cache_control_and_no_set_cookie_on_static_and_info_pages(self):
        public_cacheable_routes = (
            "/",
            "/about/",
            "/services/",
            "/faq/",
            "/terms/",
            "/privacy/",
            "/robots.txt",
            "/sitemap.xml",
            "/llms.txt",
            "/llms-full.txt",
        )
        for path in public_cacheable_routes:
            with self.subTest(path=path):
                resp = self.client.get(path)
                self.assertEqual(resp.status_code, 200)
                cache_control = (resp.get("Cache-Control") or "").lower()
                self.assertIn(
                    "public",
                    cache_control,
                    f"Expected Cache-Control: public on {path}, got {cache_control!r}",
                )
                self.assertEqual(
                    list(resp.cookies.keys()),
                    [],
                    f"Unexpected Set-Cookie on anonymous public route {path}: {list(resp.cookies.keys())}",
                )

    def test_etag_last_modified_and_homepage_link_header_and_zero_cdn_js(self):
        for cached_endpoint in ("/sitemap.xml", "/llms.txt", "/llms-full.txt"):
            with self.subTest(endpoint=cached_endpoint):
                resp = self.client.get(cached_endpoint)
                self.assertEqual(resp.status_code, 200)
                self.assertTrue(
                    resp.get("ETag"), f"Missing ETag header on {cached_endpoint}"
                )
                self.assertTrue(
                    resp.get("Last-Modified"),
                    f"Missing Last-Modified header on {cached_endpoint}",
                )

        home_resp = self.client.get("/")
        self.assertEqual(home_resp.status_code, 200)
        link_header = home_resp.get("Link") or ""
        self.assertIn("/llms.txt", link_header)
        self.assertIn('rel="alternate"', link_header)
        self.assertIn('type="text/plain"', link_header)

        home_html = home_resp.content.decode("utf-8")
        self.assertNotIn("flowbite.min.js", home_html)
        self.assertNotIn("print_receipt.js", home_html)
        self.assertNotIn("xs:hidden", home_html)
        self.assertNotIn("xs:inline", home_html)

    def test_car_detail_backfills_related_fleet_links_for_unique_category_and_brand(self):
        solo_truck = Car.objects.create(
            name="Ranger Wildtrak 4x4",
            brand=Car.Brand.FORD,
            image=_make_test_image("ranger.png"),
            fuel_type=Car.FuelType.DIESEL,
            transmission=Car.Transmission.AUTOMATIC,
            category=Car.Category.TRUCK,
            seats=5,
            price=Decimal("4800.00"),
            status=Car.Status.AVAILABLE,
        )
        CarInstance.objects.create(
            car=solo_truck,
            plate_number="SOLO-TRUCK-001",
            status=CarInstance.Status.AVAILABLE,
            mileage=3200,
        )
        cache.clear()

        resp = self.client.get(solo_truck.get_absolute_url())
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode("utf-8")
        self.assertIn("Similar Vehicles in Bohol", html)
        self.assertIn(self.sedan.get_absolute_url(), html)
        self.assertIn(self.suv.get_absolute_url(), html)

    def test_bohol_targeting_restored_hero_images_and_nav_order(self):
        """Lock Bohol localization, restored customer hero images, and exact nav sequence."""
        home_html = self.client.get("/").content.decode("utf-8")
        about_html = self.client.get("/about/").content.decode("utf-8")

        # Restored customer-page hero images
        self.assertIn("images.pexels.com/photos/3764984", home_html)
        self.assertIn("images.unsplash.com/photo-1568605117036", home_html)
        self.assertIn("images.unsplash.com/photo-1492144534655", about_html)

        # Single H1 invariant preserved even with 2-slide carousel
        self.assertEqual(_parse_html(home_html).h1_count, 1)
        self.assertEqual(_parse_html(about_html).h1_count, 1)

        # Zero Cebu leftovers on public pages
        for route in ("/", "/about/", "/services/", "/faq/", "/terms/", "/privacy/"):
            body = self.client.get(route).content.decode("utf-8")
            self.assertNotIn("cebu", body.lower(), f"Unexpected 'cebu' on {route}")

        # Exact nav bar sequence for both anonymous and authenticated users
        expected_order = ["Fleet", "Bookings", "Services", "FAQ", "About"]
        for html in (home_html, about_html):
            positions = [html.index(f">{label}") for label in expected_order]
            self.assertEqual(positions, sorted(positions))

        self.client.force_login(self.customer)
        auth_html = self.client.get("/").content.decode("utf-8")
        auth_positions = [auth_html.index(f">{label}") for label in expected_order]
        self.assertEqual(auth_positions, sorted(auth_positions))

    def test_filtered_home_and_empty_collection_emit_noindex_follow(self):
        filtered = self.client.get("/?category=suv")
        self.assertEqual(filtered.status_code, 200)
        filtered_robots = (
            _parse_html(filtered.content.decode("utf-8")).meta_by_name("robots") or ""
        ).lower()
        self.assertIn("noindex", filtered_robots)
        self.assertIn("follow", filtered_robots)

        empty_cat = self.client.get(f"/fleet/category/{Car.Category.CONVERTIBLE}/")
        self.assertEqual(empty_cat.status_code, 200)
        empty_robots = (
            _parse_html(empty_cat.content.decode("utf-8")).meta_by_name("robots") or ""
        ).lower()
        self.assertIn("noindex", empty_robots)
        self.assertIn("follow", empty_robots)

    # ------------------------------------------------------------------
    # 11. Security / PII Zero-Leakage Across Public Endpoints
    # ------------------------------------------------------------------
    def test_zero_pii_or_plate_number_leakage_on_public_and_ai_endpoints(self):
        sentinels = (
            "SECRET-PLATE-9981",
            "SECRET-PLATE-9982",
            "SECRET-PLATE-MAINT",
            "LEGACY-PLATE-1001",
            "+639179998877",
            "DelaCruzPrivate",
            "private.customer.secret@example.org",
            "+639185554433",
            "secret_fb_handle_99",
            "private_customer_99",
        )
        endpoints = (
            "/",
            self.sedan.get_absolute_url(),
            "/sitemap.xml",
            "/llms.txt",
            "/llms-full.txt",
        )
        for path in endpoints:
            with self.subTest(path=path):
                resp = self.client.get(path)
                self.assertEqual(resp.status_code, 200)
                body = resp.content.decode("utf-8")
                for sentinel in sentinels:
                    self.assertNotIn(
                        sentinel,
                        body,
                        f"PII/plate sentinel {sentinel!r} leaked on {path}",
                    )

    # ------------------------------------------------------------------
    # 12. Pagination Crawlability
    # ------------------------------------------------------------------
    def test_pagination_links_use_clean_catalog_urls_without_duplicate_page_params(self):
        # Ensure > 6 bookable cars so page 2 renders
        for idx in range(1, 7):
            car = Car.objects.create(
                name=f"City Sedan {idx}",
                brand=Car.Brand.HONDA,
                image=_make_test_image(f"city_{idx}.png"),
                fuel_type=Car.FuelType.GASOLINE,
                transmission=Car.Transmission.AUTOMATIC,
                category=Car.Category.SEDAN,
                seats=5,
                price=Decimal("2400.00"),
                status=Car.Status.AVAILABLE,
            )
            CarInstance.objects.create(
                car=car,
                plate_number=f"PAGE-TEST-{idx:03d}",
                status=CarInstance.Status.AVAILABLE,
                mileage=5000,
            )
        cache.clear()

        # Unfiltered pagination: Page 1 has rel="next", Page 2 has "(Page 2)" in title/desc and rel="prev"
        unfiltered_p1 = self.client.get("/")
        self.assertEqual(unfiltered_p1.status_code, 200)
        parsed_u1 = _parse_html(unfiltered_p1.content.decode("utf-8"))
        self.assertEqual(parsed_u1.link_href_by_rel("next"), "http://testserver/?page=2")
        self.assertIsNone(parsed_u1.link_href_by_rel("prev"))

        unfiltered_p2 = self.client.get("/?page=2")
        self.assertEqual(unfiltered_p2.status_code, 200)
        parsed_u2 = _parse_html(unfiltered_p2.content.decode("utf-8"))
        self.assertIn("(Page 2)", parsed_u2.title)
        self.assertIn("(Page 2)", parsed_u2.meta_by_name("description") or "")
        self.assertEqual(parsed_u2.link_href_by_rel("prev"), "http://testserver/")
        self.assertEqual(parsed_u2.canonical(), "http://testserver/?page=2")

        resp_p1 = self.client.get("/?category=sedan&page=1")
        self.assertEqual(resp_p1.status_code, 200)
        p1_links = _parse_html(resp_p1.content.decode("utf-8")).pagination_hrefs
        self.assertTrue(p1_links, "Expected pagination links when > 6 cars exist")
        self.assertTrue(
            any("page=2" in href for href in p1_links),
            f"Expected page=2 link in pagination: {p1_links}",
        )

        resp_p2 = self.client.get("/?category=sedan&page=2")
        self.assertEqual(resp_p2.status_code, 200)
        p2_links = _parse_html(resp_p2.content.decode("utf-8")).pagination_hrefs
        self.assertTrue(p2_links)

        for href in p1_links + p2_links:
            parsed = urlparse(href)
            self.assertNotIn("/rentals/filter-cars/", parsed.path)
            self.assertEqual(parsed.path, "/")
            qs = parse_qs(parsed.query)
            self.assertLessEqual(
                len(qs.get("page", [])),
                1,
                f"Duplicate page= query param in pagination href: {href}",
            )

    # ------------------------------------------------------------------
    # 13. Car.slug Auto-Generation, Collision Handling & get_absolute_url()
    # ------------------------------------------------------------------
    def test_car_slug_auto_generation_uniqueness_and_get_absolute_url(self):
        car_a = Car.objects.create(
            name="Montero Sport GLS",
            brand=Car.Brand.MITSUBISHI,
            image=_make_test_image("montero_a.png"),
            fuel_type=Car.FuelType.DIESEL,
            transmission=Car.Transmission.AUTOMATIC,
            category=Car.Category.SUV,
            seats=7,
            price=Decimal("4200.00"),
            status=Car.Status.AVAILABLE,
        )
        car_b = Car.objects.create(
            name="Montero Sport GLS",
            brand=Car.Brand.MITSUBISHI,
            image=_make_test_image("montero_b.png"),
            fuel_type=Car.FuelType.DIESEL,
            transmission=Car.Transmission.AUTOMATIC,
            category=Car.Category.SUV,
            seats=7,
            price=Decimal("4300.00"),
            status=Car.Status.AVAILABLE,
        )

        self.assertEqual(car_a.slug, "mitsubishi-montero-sport-gls")
        self.assertEqual(car_b.slug, "mitsubishi-montero-sport-gls-2")
        self.assertNotEqual(car_a.slug, car_b.slug)
        self.assertEqual(car_a.get_absolute_url(), "/fleet/mitsubishi-montero-sport-gls/")
        self.assertEqual(car_b.get_absolute_url(), "/fleet/mitsubishi-montero-sport-gls-2/")
