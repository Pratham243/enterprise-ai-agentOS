"""Tests for noisy financial filing extraction & automated data-quality validation."""

import pytest
from httpx import ASGITransport, AsyncClient

from backend.app.services.financial_extractor import (
    extract_structured_filing,
    normalize_messy_amount,
)


def test_normalize_messy_european_and_us_formats():
    assert normalize_messy_amount("1.250,50M") == 1250.5
    assert normalize_messy_amount("1,250.50 M") == 1250.5
    assert normalize_messy_amount("2.5BN") == 2500.0
    assert normalize_messy_amount("500K") == 0.5


def test_extract_structured_filing_with_noisy_text():
    raw = """
    Company:   StrategyBridge FinTech GmbH   (HRB 249102)
    Fiscal Year 2025   |   Currency: EUR
    Revenue:   € 1.420,50M
    EBITDA:    € 312,51M
    """
    result = extract_structured_filing(raw)
    assert result.company_name.startswith("StrategyBridge FinTech GmbH")
    assert result.registration_id == "HRB 249102"
    assert result.fiscal_year == 2025
    assert result.currency == "EUR"
    assert result.revenue_millions == 1420.5
    assert result.ebitda_millions == 312.51
    assert result.ebitda_margin_pct == 22.0
    assert result.quality_score == 1.0
    assert result.validation_warnings == []


@pytest.mark.asyncio
async def test_rag_extract_filing_endpoint():
    from backend.app.main import app
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/api/v1/rag/extract-filing",
            json={
                "raw_text": "Entity: Infineon Sample AG | HRB 126492 | FY 2026 | Revenue: € 14.2B | EBITDA: € 3.55B"
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["currency"] == "EUR"
        assert data["revenue_millions"] == 14200.0
        assert data["ebitda_millions"] == 3550.0
        assert data["quality_score"] == 1.0
