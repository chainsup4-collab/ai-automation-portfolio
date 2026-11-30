"""
Unit tests for Pydantic schemas and validation.
"""

import pytest
from decimal import Decimal
from datetime import date

from code.extraction.schemas import (
    Invoice,
    LineItem,
    Vendor,
    Customer,
    Address,
    PaymentTerms,
    ValidationError,
    ReviewItem,
)


class TestLineItem:
    """Tests for LineItem schema and validation."""

    def test_valid_line_item(self):
        item = LineItem(
            description="Test Service",
            quantity=10,
            unit_price=Decimal("100.00"),
            total=Decimal("1000.00"),
            tax_rate=Decimal("0.10"),
            tax_amount=Decimal("100.00")
        )
        assert item.quantity == 10
        assert item.total == Decimal("1000.00")

    def test_line_item_math_validation_pass(self):
        """Line total = qty * unit_price * (1 + tax_rate)"""
        item = LineItem(
            description="Test",
            quantity=5,
            unit_price=Decimal("20.00"),
            total=Decimal("110.00"),  # 5 * 20 * 1.10 = 110
            tax_rate=Decimal("0.10"),
            tax_amount=Decimal("10.00")
        )
        assert item.total == Decimal("110.00")

    def test_line_item_math_validation_fail(self):
        """Should raise ValueError when math doesn't match."""
        with pytest.raises(ValueError, match="Line total mismatch"):
            LineItem(
                description="Test",
                quantity=5,
                unit_price=Decimal("20.00"),
                total=Decimal("100.00"),  # Wrong: should be 110 with 10% tax
                tax_rate=Decimal("0.10"),
                tax_amount=Decimal("10.00")
            )

    def test_tax_amount_validation(self):
        """Tax amount should match qty * unit_price * tax_rate."""
        with pytest.raises(ValueError, match="Tax amount mismatch"):
            LineItem(
                description="Test",
                quantity=5,
                unit_price=Decimal("20.00"),
                total=Decimal("110.00"),
                tax_rate=Decimal("0.10"),
                tax_amount=Decimal("5.00")  # Wrong: should be 10.00
            )


class TestInvoice:
    """Tests for Invoice schema and cross-field validation."""

    def create_valid_invoice(self, **overrides) -> Invoice:
        """Helper to create a valid invoice with optional overrides."""
        data = {
            "invoice_number": "INV-001",
            "invoice_date": date(2024, 1, 15),
            "due_date": date(2024, 2, 14),
            "vendor": Vendor(name="Test Vendor"),
            "customer": Customer(name="Test Customer"),
            "line_items": [
                LineItem(
                    description="Service",
                    quantity=1,
                    unit_price=Decimal("100.00"),
                    total=Decimal("100.00")
                )
            ],
            "subtotal": Decimal("100.00"),
            "tax_amount": Decimal("0.00"),
            "total_amount": Decimal("100.00"),
            "currency": "USD",
            "confidence_score": 0.95,
            "model_used": "test-model",
            "extraction_timestamp": "2024-01-15T10:00:00Z"
        }
        data.update(overrides)
        return Invoice(**data)

    def test_valid_invoice(self):
        invoice = self.create_valid_invoice()
        assert invoice.invoice_number == "INV-001"
        assert invoice.total_amount == Decimal("100.00")

    def test_subtotal_validation_pass(self):
        """Subtotal should equal sum of line item totals."""
        invoice = self.create_valid_invoice(
            line_items=[
                LineItem(description="Item 1", quantity=1, unit_price=Decimal("50"), total=Decimal("50")),
                LineItem(description="Item 2", quantity=1, unit_price=Decimal("50"), total=Decimal("50")),
            ],
            subtotal=Decimal("100.00"),
            total_amount=Decimal("100.00")
        )
        assert invoice.subtotal == Decimal("100.00")

    def test_subtotal_validation_fail(self):
        """Should fail when subtotal != sum of line items."""
        with pytest.raises(ValueError, match="Subtotal mismatch"):
            self.create_valid_invoice(
                line_items=[
                    LineItem(description="Item 1", quantity=1, unit_price=Decimal("50"), total=Decimal("50")),
                ],
                subtotal=Decimal("100.00"),  # Wrong: only 50 in line items
                total_amount=Decimal("100.00")
            )

    def test_total_amount_validation(self):
        """Total should equal subtotal + tax_amount."""
        with pytest.raises(ValueError, match="Total amount mismatch"):
            self.create_valid_invoice(
                subtotal=Decimal("100.00"),
                tax_amount=Decimal("10.00"),
                total_amount=Decimal("100.00")  # Wrong: should be 110
            )

    def test_tax_amount_validation(self):
        """Tax amount should equal sum of line item tax amounts."""
        with pytest.raises(ValueError, match="Tax amount mismatch"):
            self.create_valid_invoice(
                line_items=[
                    LineItem(
                        description="Item",
                        quantity=1,
                        unit_price=Decimal("100"),
                        total=Decimal("110"),
                        tax_rate=Decimal("0.10"),
                        tax_amount=Decimal("10.00")
                    )
                ],
                tax_amount=Decimal("5.00"),  # Wrong: line item tax is 10
                total_amount=Decimal("110.00")
            )

    def test_due_date_before_invoice_date(self):
        """Due date cannot be before invoice date."""
        with pytest.raises(ValueError, match="due_date cannot be before invoice_date"):
            self.create_valid_invoice(
                invoice_date=date(2024, 1, 15),
                due_date=date(2024, 1, 10)
            )

    def test_currency_code_validation(self):
        """Currency must be valid ISO 4217 code."""
        with pytest.raises(ValueError):
            self.create_valid_invoice(currency="USDD")  # Invalid

    def test_confidence_score_clamping(self):
        """Confidence score should be clamped to 0-1 range."""
        invoice = self.create_valid_invoice(confidence_score=1.5)
        assert invoice.confidence_score == 1.0

        invoice = self.create_valid_invoice(confidence_score=-0.1)
        assert invoice.confidence_score == 0.0


class TestVendor:
    """Tests for Vendor schema."""

    def test_vendor_with_address(self):
        vendor = Vendor(
            name="Test Corp",
            address=Address(
                street="123 Main St",
                city="San Francisco",
                state="CA",
                postal_code="94105",
                country="US"
            ),
            tax_id="12-3456789",
            email="billing@test.com"
        )
        assert vendor.name == "Test Corp"
        assert vendor.address.city == "San Francisco"
        assert vendor.tax_id == "12-3456789"

    def test_vendor_email_validation(self):
        """Email should be validated."""
        with pytest.raises(ValueError):
            Vendor(name="Test", email="not-an-email")


class TestPaymentTerms:
    """Tests for PaymentTerms schema."""

    def test_standard_terms(self):
        terms = PaymentTerms(code="NET_30")
        assert terms.days == 30

    def test_custom_terms(self):
        terms = PaymentTerms(code="CUSTOM", days=45, description="Custom 45 days")
        assert terms.days == 45


class TestValidationError:
    """Tests for ValidationError schema."""

    def test_validation_error_creation(self):
        error = ValidationError(
            field="invoice_number",
            code="MISSING",
            message="Invoice number is required",
            severity="error"
        )
        assert error.field == "invoice_number"
        assert error.severity == "error"

    def test_warning_severity(self):
        error = ValidationError(
            field="vendor.tax_id",
            code="FORMAT_WARNING",
            message="Tax ID format unusual",
            severity="warning"
        )
        assert error.severity == "warning"


class TestReviewItem:
    """Tests for ReviewItem schema."""

    def test_review_item_creation(self):
        invoice = Invoice(
            invoice_number="INV-001",
            invoice_date=date(2024, 1, 15),
            vendor=Vendor(name="Test"),
            customer=Customer(name="Customer"),
            line_items=[LineItem(description="Test", quantity=1, unit_price=Decimal("100"), total=Decimal("100"))],
            subtotal=Decimal("100"),
            total_amount=Decimal("100"),
            currency="USD",
            confidence_score=0.8,
            model_used="test",
            extraction_timestamp="2024-01-15T10:00:00Z"
        )

        review = ReviewItem(
            review_id="rev_123",
            document_id="doc_123",
            invoice=invoice,
            priority="high",
            created_at="2024-01-15T10:00:00Z"
        )
        assert review.priority == "high"
        assert review.status == "pending"