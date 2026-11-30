"""
Pydantic schemas for invoice extraction and validation.
Production-ready models with comprehensive validation rules.
"""

from datetime import date
from decimal import Decimal
from typing import List, Optional, Literal
from pydantic import (
    BaseModel,
    Field,
    ConfigDict,
    field_validator,
    model_validator,
    condecimal,
    confloat,
    constr,
    EmailStr,
)
from typing_extensions import Annotated


# Type aliases for clarity
PositiveInt = Annotated[int, Field(gt=0)]
NonNegativeInt = Annotated[int, Field(ge=0)]
PositiveFloat = Annotated[float, Field(gt=0)]
NonNegativeFloat = Annotated[float, Field(ge=0)]
CurrencyCode = Annotated[str, Field(pattern=r'^[A-Z]{3}$')]
TaxId = Annotated[str, Field(min_length=2, max_length=50)]


class Address(BaseModel):
    """Structured address with optional components."""
    model_config = ConfigDict(extra='forbid')

    street: Optional[str] = Field(None, max_length=200)
    city: Optional[str] = Field(None, max_length=100)
    state: Optional[str] = Field(None, max_length=100)
    postal_code: Optional[str] = Field(None, max_length=20)
    country: Optional[str] = Field(None, max_length=2, pattern=r'^[A-Z]{2}$')
    raw: Optional[str] = Field(None, description="Original unparsed address line")


class Vendor(BaseModel):
    """Vendor/Supplier information."""
    model_config = ConfigDict(extra='forbid')

    name: str = Field(..., min_length=1, max_length=200)
    address: Optional[Address] = None
    tax_id: Optional[TaxId] = None
    email: Optional[EmailStr] = None
    phone: Optional[str] = Field(None, max_length=50)
    vendor_id: Optional[str] = Field(None, description="Internal vendor ID")


class Customer(BaseModel):
    """Customer/Buyer information."""
    model_config = ConfigDict(extra='forbid')

    name: str = Field(..., min_length=1, max_length=200)
    address: Optional[Address] = None
    customer_id: Optional[str] = None


class LineItem(BaseModel):
    """Individual line item on an invoice."""
    model_config = ConfigDict(extra='forbid')

    description: str = Field(..., min_length=1, max_length=500)
    quantity: PositiveInt
    unit_price: Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=4)]
    total: Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2)]
    tax_rate: Annotated[Decimal, Field(ge=0, le=1, max_digits=4, decimal_places=4)] = Decimal('0')
    tax_amount: Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)] = Decimal('0')
    sku: Optional[str] = Field(None, max_length=100)
    unit_of_measure: Optional[str] = Field(None, max_length=20)

    @model_validator(mode='after')
    def validate_line_math(self) -> 'LineItem':
        """Verify line item totals match quantity × unit_price × (1 + tax_rate)."""
        expected_total = (self.unit_price * self.quantity * (1 + self.tax_rate)).quantize(Decimal('0.01'))
        if abs(self.total - expected_total) > Decimal('0.02'):
            raise ValueError(
                f"Line total mismatch: {self.total} != quantity({self.quantity}) × "
                f"unit_price({self.unit_price}) × (1 + tax_rate({self.tax_rate})) = {expected_total}"
            )

        # Verify tax_amount
        expected_tax = (self.unit_price * self.quantity * self.tax_rate).quantize(Decimal('0.01'))
        if abs(self.tax_amount - expected_tax) > Decimal('0.02'):
            raise ValueError(
                f"Tax amount mismatch: {self.tax_amount} != {expected_tax}"
            )
        return self


class PaymentTerms(BaseModel):
    """Structured payment terms."""
    model_config = ConfigDict(extra='forbid')

    code: Literal['NET_15', 'NET_30', 'NET_45', 'NET_60', 'DUE_ON_RECEIPT', 'CUSTOM']
    days: Optional[PositiveInt] = None
    description: Optional[str] = None

    @field_validator('days', mode='before')
    @classmethod
    def set_default_days(cls, v, info):
        if v is not None:
            return v
        code_defaults = {
            'NET_15': 15, 'NET_30': 30, 'NET_45': 45, 'NET_60': 60,
            'DUE_ON_RECEIPT': 0
        }
        return code_defaults.get(info.data.get('code'), None)


class Invoice(BaseModel):
    """
    Complete invoice model with comprehensive validation.
    This is the canonical output schema for the extraction pipeline.
    """
    model_config = ConfigDict(
        extra='forbid',
        validate_assignment=True,
        use_enum_values=True,
        ser_json_timedelta='iso8601',
        ser_json_bytes='base64',
    )

    # Core identifiers
    invoice_number: str = Field(..., min_length=1, max_length=100)
    invoice_date: date
    due_date: Optional[date] = None

    # Parties
    vendor: Vendor
    customer: Customer

    # Line items
    line_items: List[LineItem] = Field(..., min_length=1)

    # Financial totals
    subtotal: Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]
    tax_amount: Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)] = Decimal('0')
    total_amount: Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]
    currency: CurrencyCode = 'USD'

    # Terms & metadata
    payment_terms: Optional[PaymentTerms] = None
    purchase_order_number: Optional[str] = Field(None, max_length=100)
    reference_number: Optional[str] = Field(None, max_length=100)
    notes: Optional[str] = Field(None, max_length=2000)

    # Extraction metadata
    confidence_score: Annotated[float, Field(ge=0, le=1)]
    field_confidences: dict[str, float] = Field(default_factory=dict)
    model_used: str = Field(..., max_length=50)
    extraction_timestamp: str  # ISO 8601

    # Validation
    @model_validator(mode='after')
    def validate_totals(self) -> 'Invoice':
        """Cross-validate all financial totals."""
        # Subtotal = sum of line totals
        calc_subtotal = sum(item.total for item in self.line_items)
        if abs(self.subtotal - calc_subtotal) > Decimal('0.05'):
            raise ValueError(
                f"Subtotal mismatch: declared {self.subtotal} != sum of line items {calc_subtotal}"
            )

        # Total = subtotal + tax_amount
        calc_total = self.subtotal + self.tax_amount
        if abs(self.total_amount - calc_total) > Decimal('0.05'):
            raise ValueError(
                f"Total amount mismatch: declared {self.total_amount} != "
                f"subtotal({self.subtotal}) + tax({self.tax_amount}) = {calc_total}"
            )

        # Tax amount = sum of line tax amounts
        calc_tax = sum(item.tax_amount for item in self.line_items)
        if abs(self.tax_amount - calc_tax) > Decimal('0.05'):
            raise ValueError(
                f"Tax amount mismatch: declared {self.tax_amount} != sum of line taxes {calc_tax}"
            )

        # Date logic
        if self.due_date and self.invoice_date and self.due_date < self.invoice_date:
            raise ValueError("due_date cannot be before invoice_date")

        return self

    @field_validator('confidence_score', mode='before')
    @classmethod
    def clamp_confidence(cls, v):
        """Ensure confidence is in valid range."""
        if isinstance(v, (int, float)):
            return max(0.0, min(1.0, float(v)))
        return v


class ExtractionResult(BaseModel):
    """Wrapper for extraction output with metadata."""
    model_config = ConfigDict(extra='forbid')

    invoice: Invoice
    raw_response: dict = Field(default_factory=dict)
    warnings: List[str] = Field(default_factory=list)
    processing_time_ms: int = 0


class ValidationError(BaseModel):
    """Structured validation error for review queue."""
    model_config = ConfigDict(extra='forbid')

    field: str
    code: str
    message: str
    severity: Literal['error', 'warning'] = 'error'
    expected: Optional[str] = None
    actual: Optional[str] = None


class ReviewItem(BaseModel):
    """Item in human review queue."""
    model_config = ConfigDict(extra='forbid')

    review_id: str
    document_id: str
    invoice: Invoice
    errors: List[ValidationError] = Field(default_factory=list)
    priority: Literal['low', 'medium', 'high', 'critical'] = 'medium'
    created_at: str
    assigned_to: Optional[str] = None
    status: Literal['pending', 'in_review', 'resolved', 'escalated'] = 'pending'