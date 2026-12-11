"""Structured financial & company-filing extraction pipeline with messy-data normalization
and automated data-quality validation.

Handles inconsistent European/US number formats, noisy OCR whitespace, missing metrics,
and schema validation for corporate finance datasets.
"""

import re
from typing import Literal
from pydantic import BaseModel, Field


class FinancialFilingSchema(BaseModel):
    """Validated structured representation of a company filing or financial statement."""

    company_name: str = Field(..., min_length=1)
    registration_id: str | None = Field(default=None, description="e.g. HRB number or LEI")
    fiscal_year: int | None = None
    currency: Literal["EUR", "USD", "GBP", "CHF", "UNKNOWN"] = "UNKNOWN"
    revenue_millions: float | None = None
    ebitda_millions: float | None = None
    ebitda_margin_pct: float | None = None
    quality_score: float = Field(..., ge=0.0, le=1.0)
    validation_warnings: list[str] = Field(default_factory=list)


def normalize_messy_amount(raw_value: str) -> float | None:
    """Parse inconsistent financial numbers (e.g., '1.250,50M', '€ 1,250.5 M', '420k')."""
    if not raw_value:
        return None

    cleaned = raw_value.strip().upper().replace(" ", "")
    multiplier = 1.0
    if cleaned.endswith("B") or "BN" in cleaned:
        multiplier = 1000.0
        cleaned = re.sub(r"(BN|B)$", "", cleaned)
    elif cleaned.endswith("M") or "MIO" in cleaned:
        multiplier = 1.0
        cleaned = re.sub(r"(MIO|M)$", "", cleaned)
    elif cleaned.endswith("K"):
        multiplier = 0.001
        cleaned = cleaned[:-1]

    cleaned = re.sub(r"[^0-9.,\-]", "", cleaned)
    if not cleaned:
        return None

    # Disambiguate European (1.250,50) vs US (1,250.50) separators
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        # Single comma with 2 decimal digits -> European decimal
        parts = cleaned.split(",")
        if len(parts[-1]) <= 2:
            cleaned = cleaned.replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")

    try:
        return round(float(cleaned) * multiplier, 3)
    except ValueError:
        return None


def extract_structured_filing(raw_text: str) -> FinancialFilingSchema:
    """Extract and validate structured financial metrics from noisy, unstructured filing text."""
    normalized_text = re.sub(r"[ \t]+", " ", raw_text).strip()
    warnings: list[str] = []

    company_match = re.search(
        r"(?:Company|Entity|Firma)\s*[:\-]\s*([A-Za-z0-9 &.,\-]+)",
        normalized_text,
        re.IGNORECASE,
    )
    company_name = company_match.group(1).strip() if company_match else "Unknown Entity"
    if company_name == "Unknown Entity":
        warnings.append("Missing explicit company name header")

    reg_match = re.search(r"\b(HRB\s*\d+|HRA\s*\d+|LEI[:\s]*[A-Z0-9]{10,20})\b", normalized_text, re.IGNORECASE)
    registration_id = reg_match.group(1).upper() if reg_match else None

    year_match = re.search(r"\b(FY\s*|Fiscal Year\s*)?(20\d{2})\b", normalized_text, re.IGNORECASE)
    fiscal_year = int(year_match.group(2)) if year_match else None

    currency: Literal["EUR", "USD", "GBP", "CHF", "UNKNOWN"] = "UNKNOWN"
    for sym, code in [("€", "EUR"), ("EUR", "EUR"), ("$", "USD"), ("USD", "USD"), ("£", "GBP"), ("GBP", "GBP"), ("CHF", "CHF")]:
        if sym in normalized_text.upper():
            currency = code  # type: ignore[assignment]
            break
    if currency == "UNKNOWN":
        warnings.append("Currency not detected; requires manual audit")

    rev_match = re.search(
        r"(?:Revenue|Umsatz|Sales)\s*[:\-]?\s*[€$£]?\s*([0-9.,]+\s*(?:BN|B|MIO|M|K)?)",
        normalized_text,
        re.IGNORECASE,
    )
    revenue = normalize_messy_amount(rev_match.group(1)) if rev_match else None

    ebitda_match = re.search(
        r"(?:EBITDA)\s*[:\-]?\s*[€$£]?\s*([0-9.,\-]+\s*(?:BN|B|MIO|M|K)?)",
        normalized_text,
        re.IGNORECASE,
    )
    ebitda = normalize_messy_amount(ebitda_match.group(1)) if ebitda_match else None

    margin: float | None = None
    if revenue and revenue > 0 and ebitda is not None:
        margin = round((ebitda / revenue) * 100.0, 2)
        if margin > 100.0 or margin < -100.0:
            warnings.append(f"Anomalous EBITDA margin ({margin}%) detected — check unit scaling")
    elif revenue is None:
        warnings.append("Revenue metric missing or unparseable")

    checks_passed = sum([
        company_name != "Unknown Entity",
        fiscal_year is not None,
        currency != "UNKNOWN",
        revenue is not None,
        ebitda is not None,
    ])
    quality_score = round(checks_passed / 5.0, 2)

    return FinancialFilingSchema(
        company_name=company_name,
        registration_id=registration_id,
        fiscal_year=fiscal_year,
        currency=currency,
        revenue_millions=revenue,
        ebitda_millions=ebitda,
        ebitda_margin_pct=margin,
        quality_score=quality_score,
        validation_warnings=warnings,
    )
