# Data Flow Documentation

## Overview
This document describes the complete data flow through the Document Intelligent Processor pipeline, from document ingestion to final delivery.

---

## Stage 1: Ingestion

### Input Sources
| Source | Trigger | Auth Method | Polling/Event |
|--------|---------|-------------|---------------|
| Gmail | New email with label `invoice` | OAuth 2.0 | Push (Gmail Push Notifications) / Poll (5 min) |
| Google Drive | New file in `Invoices/` folder | OAuth 2.0 | Push (Drive Changes API) / Poll (5 min) |
| S3 | `ObjectCreated` event | IAM Role | Event (SNS → SQS) |
| Webhook | HTTP POST to `/ingest` | API Key / HMAC | Event |
| Manual | UI Upload | Session Auth | User Action |

### Ingestion Process
1. **Fetch Metadata**: Retrieve message/file metadata (ID, timestamp, sender, subject)
2. **Download**: Stream document content to temporary storage (memory or `/tmp`)
3. **Compute Hash**: SHA256 of raw content for idempotency
4. **Check Dedup**: Query Redis/DB for existing hash → skip if processed
5. **Enqueue**: Push `DocumentIngested` event to processing queue with:
   ```json
   {
     "document_id": "doc_abc123",
     "source": "gmail",
     "source_id": "msg_123",
     "filename": "invoice_001.pdf",
     "content_hash": "sha256:...",
     "mime_type": "application/pdf",
     "received_at": "2024-01-15T10:30:00Z",
     "metadata": {"from": "vendor@acme.com", "subject": "Invoice INV-001"}
   }
   ```

---

## Stage 2: Preprocessing

### Input
`DocumentIngested` event from queue

### Processing Steps

#### 2.1 File Type Detection
- Use `python-magic` for MIME type verification (don't trust extension)
- Route to appropriate extractor

#### 2.2 Text Extraction

**PDF (Digital)**
```python
# pdfplumber for text + tables
with pdfplumber.open(pdf_path) as pdf:
    full_text = "\n\n".join(page.extract_text() for page in pdf.pages)
    tables = [table for page in pdf.pages for table in page.extract_tables()]
```

**PDF (Scanned/Image-based)**
- Detect: `len(text) < 100 chars per page` → trigger OCR
- Azure Document Intelligence `prebuilt-invoice` model (best for invoices)
- Fallback: Tesseract with `--psm 6` (uniform block of text)

**Images (PNG, JPEG, TIFF)**
- Azure Document Intelligence `prebuilt-invoice` or `prebuilt-read`
- Tesseract fallback with invoice-specific config

**DOCX**
- `python-docx` for paragraphs + tables
- Convert to markdown-like text preserving structure

#### 2.3 Text Normalization
- Unicode normalization (NFC)
- Remove zero-width chars, BOMs
- Normalize whitespace (tabs → spaces, multiple newlines → double)
- Preserve table markers for line items

### Output
`DocumentPreprocessed` event:
```json
{
  "document_id": "doc_abc123",
  "raw_text": "ACME CORPORATION\nInvoice #: INV-2024-001...\n\nItem          Qty  Price  Total\nLicense       10   299.00 2990.00\n",
  "tables": [
    [["Item", "Qty", "Price", "Total"], ["License", "10", "299.00", "2990.00"]]
  ],
  "page_count": 2,
  "extraction_method": "pdfplumber",
  "preprocessed_at": "2024-01-15T10:30:02Z"
}
```

---

## Stage 3: LLM Extraction

### Input
`DocumentPreprocessed` event

### Prompt Assembly
1. **System Prompt**: Role, instructions, output schema, few-shot examples
2. **User Prompt**: Document text + tables (if any)
3. **Schema Injection**: JSON Schema for structured output enforcement

### Model Selection Logic
```
Primary: Claude 3.5 Sonnet (best reasoning + JSON mode)
  ↓ failure / low confidence / rate limit
Fallback: GPT-4o (excellent structured output)
  ↓ failure
Local: Llama 3.1 70B (via Ollama/TGI) - cost savings for high volume
```

### Extraction Call
```python
# Anthropic example with tool use for structured output
response = client.messages.create(
    model="claude-3-5-sonnet-20241022",
    system=SYSTEM_PROMPT,
    messages=[{"role": "user", "content": document_text}],
    tools=[{
        "name": "extract_invoice",
        "description": "Extract invoice fields",
        "input_schema": INVOICE_JSON_SCHEMA
    }],
    tool_choice={"type": "tool", "name": "extract_invoice"},
    max_tokens=4000,
    temperature=0.0
)
```

### Confidence Scoring
- Per-field: LLM self-assessment (0.0-1.0) via additional output field
- Aggregate: Weighted average (required fields weighted higher)
- Threshold: < 0.85 → Human Review Queue

### Output
`InvoiceExtracted` event:
```json
{
  "document_id": "doc_abc123",
  "extracted_data": {
    "invoice_number": "INV-2024-001",
    "invoice_date": "2024-01-15",
    "vendor": {"name": "Acme Corp", "tax_id": "12-3456789"},
    "line_items": [...],
    "total_amount": 3244.15,
    "confidence_score": 0.97
  },
  "field_confidences": {
    "invoice_number": 1.0,
    "vendor.name": 0.95,
    "line_items[0].total": 0.92
  },
  "model_used": "claude-3-5-sonnet",
  "tokens_used": 1234,
  "extracted_at": "2024-01-15T10:30:05Z"
}
```

---

## Stage 4: Validation

### Input
`InvoiceExtracted` event

### Validation Pipeline

#### 4.1 Schema Validation (Pydantic)
- Type checking, required fields, enum constraints
- Regex patterns (currency codes, tax ID formats)

#### 4.2 Mathematical Validation
```python
# Line item level
assert abs(qty * unit_price * (1 + tax_rate) - total) < 0.02

# Document level
assert abs(sum(line.totals) - subtotal) < 0.05
assert abs(subtotal + tax_amount - total_amount) < 0.05
```

#### 4.3 Business Rules
- `due_date >= invoice_date`
- `payment_terms` in allowed list (Net 15, Net 30, Net 60, Due on Receipt)
- Vendor tax ID format validation (per country)
- Duplicate check: `vendor_id + invoice_number` unique

#### 4.4 Cross-Reference (Optional)
- Vendor master data lookup (known vendors → pre-filled addresses)
- PO matching (if PO number present)

### Output
`InvoiceValidated` event (success):
```json
{
  "document_id": "doc_abc123",
  "validated_invoice": { ...full invoice object... },
  "validation_passed": true,
  "validated_at": "2024-01-15T10:30:06Z"
}
```

`ValidationFailed` event (failure):
```json
{
  "document_id": "doc_abc123",
  "extracted_data": { ... },
  "errors": [
    {"field": "line_items[0].total", "code": "MATH_MISMATCH", "message": "Expected 2990.00, got 3000.00"},
    {"field": "vendor.tax_id", "code": "INVALID_FORMAT", "message": "US EIN must be XX-XXXXXXX"}
  ],
  "validation_passed": false,
  "validated_at": "2024-01-15T10:30:06Z"
}
```

---

## Stage 5: Human Review (Conditional)

### Trigger Conditions
- Aggregate confidence < 0.85
- Any validation error (math, format, missing required)
- New vendor not in master data
- Amount > threshold (e.g., $10,000)

### Review Queue Data
```json
{
  "review_id": "rev_xyz789",
  "document_id": "doc_abc123",
  "original_document_url": "s3://bucket/doc_abc123.pdf",
  "extracted_data": { ... },
  "validation_errors": [ ... ],
  "field_confidences": { ... },
  "priority": "high",  // based on amount, confidence, vendor tier
  "created_at": "2024-01-15T10:30:06Z"
}
```

### Reviewer Actions
| Action | Result |
|--------|--------|
| **Approve** | Re-run validation with corrected data → proceed to delivery |
| **Correct Field** | Update specific field → re-validate |
| **Reject** | Mark as unprocessible → alert vendor management |
| **Escalate** | Assign to senior reviewer / AP team |

### Correction Flow
1. Reviewer submits corrected JSON
2. System re-runs full validation pipeline
3. If passes → `InvoiceValidated` event
4. If fails → back to review with new errors

---

## Stage 6: Delivery

### Input
`InvoiceValidated` event

### Delivery Targets (Configurable per tenant)

#### 6.1 ERP Webhooks
```python
# NetSuite SuiteTalk REST
payload = {
    "externalId": invoice.invoice_number,
    "entity": {"id": vendor_netsuite_id},
    "tranDate": invoice.invoice_date,
    "dueDate": invoice.due_date,
    "currency": {"name": invoice.currency},
    "itemList": { ... }
}
```

#### 6.2 Database Upsert
```sql
INSERT INTO invoices (id, vendor_id, invoice_number, data, status)
VALUES (?, ?, ?, ?, 'validated')
ON CONFLICT (vendor_id, invoice_number) DO UPDATE SET
  data = EXCLUDED.data,
  status = EXCLUDED.status,
  updated_at = NOW()
```

#### 6.3 File Export (Batch)
- Daily/hourly batch job
- Partitioned by date: `s3://bucket/exports/2024/01/15/invoices.jsonl`
- Formats: JSONL, CSV, Parquet

#### 6.4 Message Queue
- Kafka topic: `invoices.validated`
- Schema: Avro/Protobuf for downstream consumers

### Idempotency
- Every delivery includes `idempotency_key = f"{vendor_id}:{invoice_number}"`
- Target systems must support idempotent receives (or we track delivered keys in Redis)

### Delivery Confirmation
`InvoiceDelivered` event:
```json
{
  "document_id": "doc_abc123",
  "delivery_targets": [
    {"target": "netsuite_webhook", "status": "success", "external_id": "NS-12345"},
    {"target": "postgresql", "status": "success", "row_id": 456}
  ],
  "delivered_at": "2024-01-15T10:30:08Z"
}
```

---

## Stage 7: Observability Events

Every stage emits structured events for monitoring:

| Event | Key Metrics |
|-------|-------------|
| `DocumentIngested` | source, mime_type, size_bytes |
| `DocumentPreprocessed` | method, page_count, duration_ms |
| `InvoiceExtracted` | model, tokens, confidence, duration_ms |
| `InvoiceValidated` | passed, error_count, duration_ms |
| `ReviewCreated` | priority, confidence |
| `ReviewCompleted` | action, reviewer_id, duration_ms |
| `InvoiceDelivered` | targets, status, duration_ms |

### Correlation ID
All events share `document_id` for end-to-end tracing.

---

## Error Handling & Dead Letter

### Transient Failures (Retry)
- Network timeouts, 5xx errors, rate limits
- Exponential backoff: 1s, 4s, 15s, 60s (max 3 retries)
- After max retries → `ProcessingFailed` event

### Permanent Failures (Dead Letter)
- Corrupted files, unsupported formats, validation logic bugs
- Stored in: `s3://bucket/dead-letter/{date}/{document_id}.json`
- Alert: Slack + PagerDuty with error details
- Manual replay capability via admin UI

---

## Data Retention

| Data Type | Retention | Storage |
|-----------|-----------|---------|
| Raw documents | 30 days (configurable) | S3 (encrypted) |
| Extracted text | 7 days | Redis / Temp |
| Validated invoices | 7 years (audit) | PostgreSQL / Data Lake |
| Review actions | 7 years | PostgreSQL |
| Observability events | 90 days | Loki / CloudWatch |
| Dead letter | 1 year | S3 |