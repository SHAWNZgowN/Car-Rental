"""SEO, structured data (JSON-LD), sitemaps, and AI discovery (llms.txt) package."""

from .business import (
    build_canonical_url,
    get_business_info,
    get_canonical_origin,
    get_faq_items,
    get_fleet_summary,
    get_pickup_locations,
)
from .schema import (
    build_base_graph,
    build_car_detail_json_ld,
    build_collection_json_ld,
    build_faq_json_ld,
    build_home_json_ld,
    build_services_json_ld,
    build_webpage_json_ld,
    serialize_json_ld,
)

__all__ = [
    "build_base_graph",
    "build_canonical_url",
    "build_car_detail_json_ld",
    "build_collection_json_ld",
    "build_faq_json_ld",
    "build_home_json_ld",
    "build_services_json_ld",
    "build_webpage_json_ld",
    "get_business_info",
    "get_canonical_origin",
    "get_faq_items",
    "get_fleet_summary",
    "get_pickup_locations",
    "serialize_json_ld",
]
