"""
Data contracts and canonical signal registry for LeadPulse Website Intelligence.
"""

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

SUPPORTED_SIGNALS: tuple[str, ...] = (
    # Commerce & Ordering
    "has_cart",
    "has_checkout",
    "has_online_order",
    "has_delivery_partner",
    "has_pricing_page",
    # Booking & Lead Capture
    "has_booking",
    "has_contact_form",
    "has_quote_form",
    "has_live_chat",
    "has_newsletter",
    # Contact, Trust & Compliance
    "has_phone",
    "has_email",
    "has_social_links",
    "has_ssl",
    "has_privacy_policy",
    # Marketing & Analytics
    "has_ga4",
    "has_gtm",
    "has_meta_pixel",
    "has_google_ads",
    "has_tiktok_pixel",
    # Structure & Content
    "has_schema_org",
    "has_blog",
    "has_careers",
    "has_reviews_widget",
    "has_recent_copyright",
)

SUPPORTED_SIGNAL_SET = frozenset(SUPPORTED_SIGNALS)

WebsiteIntelStatus = Literal["matched", "no_match", "uncertain", "unknown"]


class WebsiteIntelResult(BaseModel):
    """Structured qualification output stored on LeadItem.website_intel."""
    status: WebsiteIntelStatus = Field(description="matched | no_match | uncertain | unknown")
    website_type: str = Field(default="unknown", description="Best category/label, 'uncertain', or 'unknown'")
    website_type_confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    platform: str = Field(default="Custom", description="Shopify, WooCommerce, WordPress, Wix, Custom, etc.")
    signals: Dict[str, Any] = Field(default_factory=dict, description="Extracted universal signal values")
    evidence: List[str] = Field(default_factory=list, description="Concise proof snippets from the website")
    website_intel_checked_at: str = Field(default="", description="ISO-8601 UTC timestamp for 30-day domain cache")
    is_bonus: bool = Field(default=False, description="True for uncertain/unknown bonus leads excluded from target quota")

    def to_lead_dict(self) -> Dict[str, Any]:
        return self.model_dump(mode="json")
