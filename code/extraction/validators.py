"""
Business rule validators for invoice processing.
Implements validation logic beyond schema validation.
"""

import re
from datetime import date
from decimal import Decimal
from typing import List, Optional, Dict, Any
from dataclasses import dataclass

from code.extraction.schemas import Invoice, ValidationError, Vendor, LineItem


@dataclass
class ValidationResult:
    """Result of validation with errors and warnings."""
    is_valid: bool
    errors: List[ValidationError]
    warnings: List[ValidationError]

    @property
    def has_errors(self) -> bool:
        return len(self.errors) > 0


class BusinessRuleValidator:
    """
    Validates invoices against business rules.
    Separate from Pydantic schema validation for clarity and configurability.
    """

    # Configurable rules
    ALLOWED_CURRENCIES = {'USD', 'EUR', 'GBP', 'CAD', 'AUD', 'JPY', 'CHF', 'CNY', 'INR'}
    ALLOWED_PAYMENT_TERMS = {'NET_15', 'NET_30', 'NET_45', 'NET_60', 'DUE_ON_RECEIPT', 'CUSTOM'}
    MAX_INVOICE_AGE_DAYS = 365  # Reject invoices older than 1 year
    MAX_FUTURE_DATE_DAYS = 30   # Reject due dates too far in future
    DUPLICATE_WINDOW_DAYS = 90  # Check duplicates within 90 days

    # Tax ID patterns by country
    TAX_ID_PATTERNS = {
        'US': r'^\d{2}-\d{7}$',           # EIN: XX-XXXXXXX
        'DE': r'^DE\d{9}$',               # German VAT: DE123456789
        'GB': r'^GB\d{9}$|^GB\d{12}$',    # UK VAT
        'FR': r'^FR[A-Z0-9]{2}\d{9}$',    # French VAT
        'CA': r'^\d{9}RT\d{4}$',          # Canadian GST/HST
        'AU': r'^\d{11}$',                # Australian ABN
    }

    def __init__(
        self,
        known_vendors: Optional[Dict[str, Vendor]] = None,
        existing_invoices: Optional[List[tuple[str, str]]] = None  # (vendor_id, invoice_number)
    ):
        self.known_vendors = known_vendors or {}
        self.existing_invoices = set(existing_invoices or [])

    def validate(self, invoice: Invoice) -> ValidationResult:
        """Run all business rule validations."""
        errors = []
        warnings = []

        # Run all validators
        errors.extend(self._validate_dates(invoice))
        errors.extend(self._validate_currency(invoice))
        errors.extend(self._validate_payment_terms(invoice))
        errors.extend(self._validate_tax_ids(invoice))
        errors.extend(self._validate_vendor_consistency(invoice))
        errors.extend(self._validate_amounts(invoice))
        errors.extend(self._validate_line_items(invoice))
        errors.extend(self._check_duplicates(invoice))

        # Warnings (non-blocking)
        warnings.extend(self._check_confidence_warnings(invoice))
        warnings.extend(self._check_unusual_amounts(invoice))

        return ValidationResult(
            is_valid=len(errors) == 0,
            errors=errors,
            warnings=warnings
        )

    def _validate_dates(self, invoice: Invoice) -> List[ValidationError]:
        errors = []
        today = date.today()

        # Invoice date not in future
        if invoice.invoice_date > today:
            errors.append(ValidationError(
                field="invoice_date",
                code="FUTURE_DATE",
                message=f"Invoice date {invoice.invoice_date} is in the future",
                severity="error",
                actual=str(invoice.invoice_date),
                expected=f"<= {today}"
            ))

        # Invoice not too old
        age_days = (today - invoice.invoice_date).days
        if age_days > self.MAX_INVOICE_AGE_DAYS:
            errors.append(ValidationError(
                field="invoice_date",
                code="INVOICE_TOO_OLD",
                message=f"Invoice is {age_days} days old (max {self.MAX_INVOICE_AGE_DAYS})",
                severity="error",
                actual=str(age_days),
                expected=f"<= {self.MAX_INVOICE_AGE_DAYS}"
            ))

        # Due date validation
        if invoice.due_date:
            if invoice.due_date < invoice.invoice_date:
                errors.append(ValidationError(
                    field="due_date",
                    code="DUE_BEFORE_INVOICE",
                    message="Due date is before invoice date",
                    severity="error"
                ))

            future_days = (invoice.due_date - today).days
            if future_days > self.MAX_FUTURE_DATE_DAYS:
                errors.append(ValidationError(
                    field="due_date",
                    code="DUE_DATE_TOO_FAR",
                    message=f"Due date is {future_days} days in future (max {self.MAX_FUTURE_DATE_DAYS})",
                    severity="warning",
                    actual=str(future_days),
                    expected=f"<= {self.MAX_FUTURE_DATE_DAYS}"
                ))

        return errors

    def _validate_currency(self, invoice: Invoice) -> List[ValidationError]:
        errors = []
        if invoice.currency not in self.ALLOWED_CURRENCIES:
            errors.append(ValidationError(
                field="currency",
                code="INVALID_CURRENCY",
                message=f"Currency {invoice.currency} not in allowed list",
                severity="error",
                actual=invoice.currency,
                expected=", ".join(sorted(self.ALLOWED_CURRENCIES))
            ))
        return errors

    def _validate_payment_terms(self, invoice: Invoice) -> List[ValidationError]:
        errors = []
        if invoice.payment_terms and invoice.payment_terms.code not in self.ALLOWED_PAYMENT_TERMS:
            errors.append(ValidationError(
                field="payment_terms.code",
                code="INVALID_PAYMENT_TERMS",
                message=f"Payment terms {invoice.payment_terms.code} not recognized",
                severity="warning",
                actual=invoice.payment_terms.code,
                expected=", ".join(sorted(self.ALLOWED_PAYMENT_TERMS))
            ))

        # Check consistency with due date
        if invoice.payment_terms and invoice.payment_terms.days and invoice.due_date:
            expected_due = invoice.invoice_date
            from datetime import timedelta
            expected_due = invoice.invoice_date + timedelta(days=invoice.payment_terms.days)
            if invoice.due_date != expected_due:
                errors.append(ValidationError(
                    field="due_date",
                    code="PAYMENT_TERMS_MISMATCH",
                    message=f"Due date {invoice.due_date} doesn't match payment terms "
                           f"({invoice.payment_terms.days} days from invoice date = {expected_due})",
                    severity="warning",
                    actual=str(invoice.due_date),
                    expected=str(expected_due)
                ))
        return errors

    def _validate_tax_ids(self, invoice: Invoice) -> List[ValidationError]:
        errors = []
        vendor = invoice.vendor

        if vendor.tax_id and vendor.address and vendor.address.country:
            country = vendor.address.country.upper()
            pattern = self.TAX_ID_PATTERNS.get(country)

            if pattern and not re.match(pattern, vendor.tax_id):
                errors.append(ValidationError(
                    field="vendor.tax_id",
                    code="INVALID_TAX_ID_FORMAT",
                    message=f"Tax ID {vendor.tax_id} doesn't match expected format for {country}",
                    severity="warning",
                    actual=vendor.tax_id,
                    expected=f"Pattern: {pattern}"
                ))

        return errors

    def _validate_vendor_consistency(self, invoice: Invoice) -> List[ValidationError]:
        errors = []
        vendor_key = invoice.vendor.name.lower().strip()

        if vendor_key in self.known_vendors:
            known = self.known_vendors[vendor_key]

            # Check tax ID consistency
            if known.tax_id and invoice.vendor.tax_id and known.tax_id != invoice.vendor.tax_id:
                errors.append(ValidationError(
                    field="vendor.tax_id",
                    code="VENDOR_TAX_ID_MISMATCH",
                    message=f"Tax ID differs from master data: {known.tax_id} vs {invoice.vendor.tax_id}",
                    severity="error",
                    actual=invoice.vendor.tax_id,
                    expected=known.tax_id
                ))

            # Check address consistency (warn only)
            if known.address and invoice.vendor.address:
                if known.address.country != invoice.vendor.address.country:
                    errors.append(ValidationError(
                        field="vendor.address.country",
                        code="VENDOR_COUNTRY_MISMATCH",
                        message=f"Vendor country differs from master data",
                        severity="warning"
                    ))

        return errors

    def _validate_amounts(self, invoice: Invoice) -> List[ValidationError]:
        errors = []

        # All amounts positive
        for field_name in ['subtotal', 'tax_amount', 'total_amount']:
            value = getattr(invoice, field_name)
            if value <= 0:
                errors.append(ValidationError(
                    field=field_name,
                    code="NON_POSITIVE_AMOUNT",
                    message=f"{field_name} must be positive, got {value}",
                    severity="error",
                    actual=str(value)
                ))

        # Tax amount reasonable (not > 50% of subtotal unless special case)
        if invoice.subtotal > 0 and invoice.tax_amount > invoice.subtotal * Decimal('0.5'):
            errors.append(ValidationError(
                field="tax_amount",
                code="HIGH_TAX_RATE",
                message=f"Tax amount ({invoice.tax_amount}) exceeds 50% of subtotal ({invoice.subtotal})",
                severity="warning",
                actual=str(invoice.tax_amount),
                expected=f"< {invoice.subtotal * Decimal('0.5')}"
            ))

        return errors

    def _validate_line_items(self, invoice: Invoice) -> List[ValidationError]:
        errors = []

        for idx, item in enumerate(invoice.line_items):
            prefix = f"line_items[{idx}]"

            # Quantity reasonable
            if item.quantity > 10000:
                errors.append(ValidationError(
                    field=f"{prefix}.quantity",
                    code="UNUSUAL_QUANTITY",
                    message=f"Quantity {item.quantity} is unusually high",
                    severity="warning",
                    actual=str(item.quantity)
                ))

            # Unit price reasonable
            if item.unit_price > 100000:
                errors.append(ValidationError(
                    field=f"{prefix}.unit_price",
                    code="UNUSUAL_UNIT_PRICE",
                    message=f"Unit price {item.unit_price} is unusually high",
                    severity="warning",
                    actual=str(item.unit_price)
                ))

            # Tax rate valid
            if item.tax_rate > 1:
                errors.append(ValidationError(
                    field=f"{prefix}.tax_rate",
                    code="INVALID_TAX_RATE",
                    message=f"Tax rate {item.tax_rate} > 100%",
                    severity="error",
                    actual=str(item.tax_rate)
                ))

        return errors

    def _check_duplicates(self, invoice: Invoice) -> List[ValidationError]:
        errors = []
        vendor_key = invoice.vendor.name.lower().strip()
        dup_key = (vendor_key, invoice.invoice_number.lower().strip())

        if dup_key in self.existing_invoices:
            errors.append(ValidationError(
                field="invoice_number",
                code="DUPLICATE_INVOICE",
                message=f"Duplicate invoice: vendor '{invoice.vendor.name}' already has invoice '{invoice.invoice_number}'",
                severity="error",
                actual=invoice.invoice_number
            ))

        return errors

    def _check_confidence_warnings(self, invoice: Invoice) -> List[ValidationError]:
        warnings = []

        if invoice.confidence_score < 0.7:
            warnings.append(ValidationError(
                field="confidence_score",
                code="LOW_OVERALL_CONFIDENCE",
                message=f"Overall confidence {invoice.confidence_score:.2f} is below 0.70",
                severity="warning",
                actual=f"{invoice.confidence_score:.2f}"
            ))

        # Check critical fields
        critical = ['invoice_number', 'invoice_date', 'vendor.name', 'total_amount', 'currency']
        for field in critical:
            conf = invoice.field_confidences.get(field, 1.0)
            if conf < 0.8:
                warnings.append(ValidationError(
                    field=field,
                    code="LOW_FIELD_CONFIDENCE",
                    message=f"Low confidence ({conf:.2f}) for critical field {field}",
                    severity="warning",
                    actual=f"{conf:.2f}"
                ))

        return warnings

    def _check_unusual_amounts(self, invoice: Invoice) -> List[ValidationError]:
        warnings = []

        # Very large invoice
        if invoice.total_amount > 100000:
            warnings.append(ValidationError(
                field="total_amount",
                code="LARGE_INVOICE",
                message=f"Large invoice amount: {invoice.total_amount} {invoice.currency}",
                severity="warning",
                actual=str(invoice.total_amount)
            ))

        # Zero tax on large amount (might be missing)
        if invoice.subtotal > 1000 and invoice.tax_amount == 0:
            warnings.append(ValidationError(
                field="tax_amount",
                code="ZERO_TAX_ON_LARGE_AMOUNT",
                message=f"Zero tax on subtotal {invoice.subtotal} - verify if tax-exempt",
                severity="warning"
            ))

        return warnings


class ValidationPipeline:
    """
    Orchestrates schema validation + business rule validation.
    """

    def __init__(self, business_validator: BusinessRuleValidator = None):
        self.business_validator = business_validator or BusinessRuleValidator()

    def validate(self, invoice: Invoice) -> ValidationResult:
        """
        Run complete validation pipeline.
        Note: Pydantic schema validation happens at model creation time.
        This runs business rules only.
        """
        return self.business_validator.validate(invoice)

    def validate_with_details(self, invoice: Invoice) -> Dict[str, Any]:
        """Return detailed validation results for review queue."""
        result = self.validate(invoice)

        return {
            "is_valid": result.is_valid,
            "errors": [e.model_dump() for e in result.errors],
            "warnings": [w.model_dump() for w in result.warnings],
            "error_count": len(result.errors),
            "warning_count": len(result.warnings),
            "critical_errors": [
                e for e in result.errors if e.severity == "error"
            ],
            "invoice_summary": {
                "invoice_number": invoice.invoice_number,
                "vendor": invoice.vendor.name,
                "total_amount": str(invoice.total_amount),
                "currency": invoice.currency,
                "confidence": invoice.confidence_score
            }
        }