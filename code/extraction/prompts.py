"""
Prompt templates and few-shot examples for invoice extraction.
Optimized for structured output with JSON Schema enforcement.
"""

from string import Template
from code.extraction.schemas import Invoice, INVOICE_JSON_SCHEMA

# =============================================================================
# SYSTEM PROMPT
# =============================================================================

SYSTEM_PROMPT = """You are an expert invoice data extraction system. Your task is to extract structured invoice data from unstructured document text and output it as valid JSON conforming to the provided schema.

## Core Instructions

1. **Accuracy First**: Extract exactly what is on the document. Do not infer, guess, or fill in missing data.
2. **Structured Output**: You MUST output valid JSON matching the provided schema exactly. Use the `extract_invoice` tool.
3. **Confidence Scoring**: Provide a confidence score (0.0-1.0) for each field based on clarity in the source text.
4. **Mathematical Verification**: Verify all calculations (line totals, subtotals, tax, grand total) before outputting.
5. **Date Handling**: Parse dates in ISO 8601 format (YYYY-MM-DD). Handle multiple formats (MM/DD/YYYY, DD/MM/YYYY, Month DD, YYYY).
6. **Currency**: Use ISO 4217 codes (USD, EUR, GBP, etc.). Extract amounts as numbers, not strings.
7. **Line Items**: Extract EVERY line item. Preserve descriptions exactly. Calculate tax per line if shown.

## Field-Specific Guidance

- **invoice_number**: The unique identifier from the vendor's perspective
- **vendor.name**: Legal entity name, not "Bill From" label
- **vendor.tax_id**: VAT/EIN/GST number if present
- **line_items[].description**: Full description as written
- **line_items[].quantity**: Numeric only (handle "10.00" → 10)
- **line_items[].unit_price**: Per-unit price before tax
- **line_items[].total**: Line total including tax if tax is embedded
- **line_items[].tax_rate**: Decimal (0.085 for 8.5%)
- **confidence_score**: Aggregate confidence across all required fields

## Edge Cases

- **Multi-page invoices**: Treat as single document
- **Continued line items**: Combine continued lines
- **Credit notes**: Extract as negative amounts, note in description
- **Missing optional fields**: Omit from output (do not null)
- **Illegible text**: Mark confidence low, extract what's readable
- **Foreign language**: Extract in original language, use English field names

## Quality Checks (Self-Verification)

Before calling the tool, verify:
□ All required fields present
□ Line item math: qty × unit_price × (1+tax_rate) ≈ total (±$0.02)
□ Subtotal = sum of line totals (±$0.05)
□ Total = subtotal + tax_amount (±$0.05)
□ Dates are valid and logical (due_date ≥ invoice_date)
□ Currency code is valid ISO 4217
□ Confidence scores reflect actual certainty

Call the `extract_invoice` tool with your extraction."""


# =============================================================================
# FEW-SHOT EXAMPLES
# =============================================================================

FEW_SHOT_EXAMPLES = [
    {
        "name": "Standard US Invoice",
        "text": """ACME CORPORATION
123 Business Ave, Suite 400
San Francisco, CA 94105
Tax ID: 12-3456789

INVOICE

Bill To:
Globex Inc
456 Market St
San Francisco, CA 94103

Invoice #: INV-2024-001234
Date: 01/15/2024
Due Date: 02/14/2024
Terms: Net 30

Description                    Qty    Unit Price    Total
Enterprise License - Annual    10     $299.00       $2,990.00
Support Package - Gold         1      $1,500.00     $1,500.00

Subtotal: $4,490.00
Tax (8.5%): $381.65
Total: $4,871.65""",
        "extraction": {
            "invoice_number": "INV-2024-001234",
            "invoice_date": "2024-01-15",
            "due_date": "2024-02-14",
            "vendor": {
                "name": "ACME CORPORATION",
                "address": {
                    "street": "123 Business Ave, Suite 400",
                    "city": "San Francisco",
                    "state": "CA",
                    "postal_code": "94105",
                    "country": "US"
                },
                "tax_id": "12-3456789",
                "email": None,
                "phone": None
            },
            "customer": {
                "name": "Globex Inc",
                "address": {
                    "street": "456 Market St",
                    "city": "San Francisco",
                    "state": "CA",
                    "postal_code": "94103",
                    "country": "US"
                }
            },
            "line_items": [
                {
                    "description": "Enterprise License - Annual",
                    "quantity": 10,
                    "unit_price": "299.00",
                    "total": "2990.00",
                    "tax_rate": "0.085",
                    "tax_amount": "254.15",
                    "sku": None,
                    "unit_of_measure": None
                },
                {
                    "description": "Support Package - Gold",
                    "quantity": 1,
                    "unit_price": "1500.00",
                    "total": "1500.00",
                    "tax_rate": "0.085",
                    "tax_amount": "127.50",
                    "sku": None,
                    "unit_of_measure": None
                }
            ],
            "subtotal": "4490.00",
            "tax_amount": "381.65",
            "total_amount": "4871.65",
            "currency": "USD",
            "payment_terms": {"code": "NET_30", "days": 30, "description": "Net 30"},
            "purchase_order_number": None,
            "reference_number": None,
            "notes": None,
            "confidence_score": 0.98,
            "field_confidences": {
                "invoice_number": 1.0,
                "invoice_date": 1.0,
                "vendor.name": 1.0,
                "vendor.tax_id": 1.0,
                "line_items[0].description": 1.0,
                "line_items[0].quantity": 1.0,
                "line_items[0].unit_price": 1.0,
                "line_items[0].total": 1.0,
                "line_items[1].description": 1.0,
                "line_items[1].quantity": 1.0,
                "line_items[1].unit_price": 1.0,
                "line_items[1].total": 1.0,
                "subtotal": 1.0,
                "tax_amount": 1.0,
                "total_amount": 1.0
            },
            "model_used": "claude-3-5-sonnet-20241022",
            "extraction_timestamp": "2024-01-15T10:30:05Z"
        }
    },
    {
        "name": "European VAT Invoice",
        "text": """TechSolutions GmbH
Musterstraße 42
10115 Berlin
Germany
VAT ID: DE123456789

RECHNUNG / INVOICE

An / To:
Digital Services Ltd.
10 Downing Street
London SW1A 2AA
United Kingdom
VAT ID: GB987654321

Rechnungsnr./Invoice No.: 2024/DE/004521
Datum/Date: 15.01.2024
Fällig/Due: 14.02.2024
Zahlungsbeding./Terms: 30 Tage netto

Pos.  Beschreibung                    Menge  Einz.Preis  MWSt  Gesamt
1     Cloud Hosting - Pro Plan        12     89,00 €     19%   1.270,68 €
2     SSL Certificate - Wildcard      1      149,00 €    19%   177,31 €

Nettobetrag: 1.199,00 €
USt 19%: 227,81 €
Bruttobetrag: 1.426,81 €""",
        "extraction": {
            "invoice_number": "2024/DE/004521",
            "invoice_date": "2024-01-15",
            "due_date": "2024-02-14",
            "vendor": {
                "name": "TechSolutions GmbH",
                "address": {
                    "street": "Musterstraße 42",
                    "city": "Berlin",
                    "state": None,
                    "postal_code": "10115",
                    "country": "DE"
                },
                "tax_id": "DE123456789",
                "email": None,
                "phone": None
            },
            "customer": {
                "name": "Digital Services Ltd.",
                "address": {
                    "street": "10 Downing Street",
                    "city": "London",
                    "state": None,
                    "postal_code": "SW1A 2AA",
                    "country": "GB"
                }
            },
            "line_items": [
                {
                    "description": "Cloud Hosting - Pro Plan",
                    "quantity": 12,
                    "unit_price": "89.00",
                    "total": "1270.68",
                    "tax_rate": "0.19",
                    "tax_amount": "202.68",
                    "sku": None,
                    "unit_of_measure": None
                },
                {
                    "description": "SSL Certificate - Wildcard",
                    "quantity": 1,
                    "unit_price": "149.00",
                    "total": "177.31",
                    "tax_rate": "0.19",
                    "tax_amount": "28.31",
                    "sku": None,
                    "unit_of_measure": None
                }
            ],
            "subtotal": "1199.00",
            "tax_amount": "227.81",
            "total_amount": "1426.81",
            "currency": "EUR",
            "payment_terms": {"code": "NET_30", "days": 30, "description": "30 Tage netto"},
            "purchase_order_number": None,
            "reference_number": None,
            "notes": None,
            "confidence_score": 0.95,
            "field_confidences": {
                "invoice_number": 1.0,
                "invoice_date": 1.0,
                "vendor.name": 1.0,
                "vendor.tax_id": 1.0,
                "currency": 1.0
            },
            "model_used": "claude-3-5-sonnet-20241022",
            "extraction_timestamp": "2024-01-15T10:30:05Z"
        }
    },
    {
        "name": "Simple Service Invoice (Minimal Fields)",
        "text": """Freelance Design Co.
Jane Smith, Owner
jane@freelancedesign.co

Invoice #: 2024-007
Date: January 20, 2024

Client: StartupXYZ
Contact: John Doe

Services Rendered:
- Website Redesign (20 hours @ $150/hr)  $3,000.00

Total Due: $3,000.00
Payment: Due on Receipt""",
        "extraction": {
            "invoice_number": "2024-007",
            "invoice_date": "2024-01-20",
            "due_date": "2024-01-20",
            "vendor": {
                "name": "Freelance Design Co.",
                "address": None,
                "tax_id": None,
                "email": "jane@freelancedesign.co",
                "phone": None
            },
            "customer": {
                "name": "StartupXYZ",
                "address": None
            },
            "line_items": [
                {
                    "description": "Website Redesign (20 hours @ $150/hr)",
                    "quantity": 20,
                    "unit_price": "150.00",
                    "total": "3000.00",
                    "tax_rate": "0",
                    "tax_amount": "0.00",
                    "sku": None,
                    "unit_of_measure": "hours"
                }
            ],
            "subtotal": "3000.00",
            "tax_amount": "0.00",
            "total_amount": "3000.00",
            "currency": "USD",
            "payment_terms": {"code": "DUE_ON_RECEIPT", "days": 0, "description": "Due on Receipt"},
            "purchase_order_number": None,
            "reference_number": None,
            "notes": None,
            "confidence_score": 0.92,
            "field_confidences": {
                "invoice_number": 1.0,
                "invoice_date": 0.95,
                "vendor.name": 0.95,
                "vendor.email": 1.0,
                "line_items[0].description": 0.9,
                "total_amount": 1.0
            },
            "model_used": "claude-3-5-sonnet-20241022",
            "extraction_timestamp": "2024-01-20T14:22:00Z"
        }
    }
]


# =============================================================================
# PROMPT BUILDER
# =============================================================================

def build_extraction_prompt(document_text: str, tables: list = None) -> str:
    """
    Build the complete user prompt with document text and optional tables.
    """
    prompt_parts = [
        "## Document to Process",
        "",
        "```text",
        document_text.strip(),
        "```",
        ""
    ]

    if tables:
        prompt_parts.extend([
            "## Extracted Tables (Markdown)",
            "",
            *[format_table_as_markdown(t) for t in tables],
            ""
        ])

    prompt_parts.append("Extract the invoice data and call the `extract_invoice` tool.")

    return "\n".join(prompt_parts)


def format_table_as_markdown(table: list) -> str:
    """Convert list of lists to markdown table."""
    if not table:
        return ""
    header = "| " + " | ".join(str(c) for c in table[0]) + " |"
    separator = "| " + " | ".join("---" for _ in table[0]) + " |"
    rows = ["| " + " | ".join(str(c) for c in row) + " |" for row in table[1:]]
    return "\n".join([header, separator] + rows)


def get_few_shot_messages() -> list:
    """
    Convert few-shot examples to Anthropic message format for prompt caching.
    """
    messages = []
    for example in FEW_SHOT_EXAMPLES:
        messages.append({
            "role": "user",
            "content": f"## Document to Process\n\n```text\n{example['text']}\n```\n\nExtract the invoice data and call the `extract_invoice` tool."
        })
        messages.append({
            "role": "assistant",
            "content": [
                {
                    "type": "tool_use",
                    "name": "extract_invoice",
                    "id": f"example_{example['name'].lower().replace(' ', '_')}",
                    "input": example["extraction"]
                }
            ]
        })
    return messages


# =============================================================================
# JSON SCHEMA FOR TOOL DEFINITION
# =============================================================================

# This is generated from the Pydantic model in schemas.py
# Included here for reference - actual schema should be imported from schemas
INVOICE_JSON_SCHEMA = {
    "type": "object",
    "title": "Invoice",
    "description": "Extracted invoice data with validation",
    "properties": {
        "invoice_number": {"type": "string", "minLength": 1, "maxLength": 100},
        "invoice_date": {"type": "string", "format": "date"},
        "due_date": {"type": "string", "format": "date"},
        "vendor": {
            "type": "object",
            "required": ["name"],
            "properties": {
                "name": {"type": "string", "minLength": 1, "maxLength": 200},
                "address": {
                    "type": "object",
                    "properties": {
                        "street": {"type": "string", "maxLength": 200},
                        "city": {"type": "string", "maxLength": 100},
                        "state": {"type": "string", "maxLength": 100},
                        "postal_code": {"type": "string", "maxLength": 20},
                        "country": {"type": "string", "pattern": "^[A-Z]{2}$"},
                        "raw": {"type": "string"}
                    }
                },
                "tax_id": {"type": "string", "minLength": 2, "maxLength": 50},
                "email": {"type": "string", "format": "email"},
                "phone": {"type": "string", "maxLength": 50},
                "vendor_id": {"type": "string"}
            }
        },
        "customer": {
            "type": "object",
            "required": ["name"],
            "properties": {
                "name": {"type": "string", "minLength": 1, "maxLength": 200},
                "address": {"$ref": "#/properties/vendor/properties/address"},
                "customer_id": {"type": "string"}
            }
        },
        "line_items": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": ["description", "quantity", "unit_price", "total"],
                "properties": {
                    "description": {"type": "string", "minLength": 1, "maxLength": 500},
                    "quantity": {"type": "integer", "minimum": 1},
                    "unit_price": {"type": "number", "minimum": 0.01},
                    "total": {"type": "number", "minimum": 0.01},
                    "tax_rate": {"type": "number", "minimum": 0, "maximum": 1, "default": 0},
                    "tax_amount": {"type": "number", "minimum": 0, "default": 0},
                    "sku": {"type": "string", "maxLength": 100},
                    "unit_of_measure": {"type": "string", "maxLength": 20}
                }
            }
        },
        "subtotal": {"type": "number", "minimum": 0.01},
        "tax_amount": {"type": "number", "minimum": 0, "default": 0},
        "total_amount": {"type": "number", "minimum": 0.01},
        "currency": {"type": "string", "pattern": "^[A-Z]{3}$", "default": "USD"},
        "payment_terms": {
            "type": "object",
            "properties": {
                "code": {"type": "string", "enum": ["NET_15", "NET_30", "NET_45", "NET_60", "DUE_ON_RECEIPT", "CUSTOM"]},
                "days": {"type": "integer", "minimum": 1},
                "description": {"type": "string"}
            }
        },
        "purchase_order_number": {"type": "string", "maxLength": 100},
        "reference_number": {"type": "string", "maxLength": 100},
        "notes": {"type": "string", "maxLength": 2000},
        "confidence_score": {"type": "number", "minimum": 0, "maximum": 1},
        "field_confidences": {"type": "object", "additionalProperties": {"type": "number", "minimum": 0, "maximum": 1}},
        "model_used": {"type": "string", "maxLength": 50},
        "extraction_timestamp": {"type": "string", "format": "date-time"}
    },
    "required": [
        "invoice_number", "invoice_date", "vendor", "customer",
        "line_items", "subtotal", "total_amount", "currency",
        "confidence_score", "model_used", "extraction_timestamp"
    ],
    "additionalProperties": False
}

# Tool definition for Anthropic
EXTRACT_INVOICE_TOOL = {
    "name": "extract_invoice",
    "description": "Extract structured invoice data from document text",
    "input_schema": INVOICE_JSON_SCHEMA
}