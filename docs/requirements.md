# Functional & Non-Functional Requirements

## Functional Requirements

### FR-001: Document Ingestion
- **FR-001.1**: System shall accept documents via Gmail API (label-based filtering)
- **FR-001.2**: System shall accept documents via Google Drive API (folder watch)
- **FR-001.3**: System shall accept documents via HTTP webhook (multipart/form-data)
- **FR-001.4**: System shall accept documents via S3 event notifications
- **FR-001.5**: System shall support PDF, PNG, JPEG, TIFF, TXT, DOCX formats

### FR-002: Text Extraction
- **FR-002.1**: System shall extract text from digital PDFs using pdfplumber/PyMuPDF
- **FR-002.2**: System shall perform OCR on image-based documents (Tesseract/Azure DI)
- **FR-002.3**: System shall preserve table structure for line-item extraction
- **FR-002.4**: System shall handle multi-page documents as single logical unit

### FR-003: Field Extraction
- **FR-003.1**: System shall extract all fields defined in the Invoice Schema (see README)
- **FR-003.2**: System shall enforce JSON Schema compliance on LLM output
- **FR-003.3**: System shall provide per-field confidence scores (0.0-1.0)
- **FR-003.4**: System shall extract line items as structured array with descriptions, quantities, prices
- **FR-003.5**: System shall handle multi-currency invoices (ISO 4217 codes)

### FR-004: Validation
- **FR-004.1**: System shall validate all required fields are present
- **FR-004.2**: System shall verify mathematical consistency (line totals, subtotals, tax, grand total)
- **FR-004.3**: System shall validate date formats and logical constraints (due_date >= invoice_date)
- **FR-004.3**: System shall validate tax calculations against declared rates
- **FR-004.4**: System shall flag duplicate invoice numbers per vendor

### FR-005: Human-in-the-Loop
- **FR-005.1**: System shall route low-confidence extractions (aggregate < 0.85) to review queue
- **FR-005.2**: System shall route validation failures to review queue with error details
- **FR-005.3**: Review UI shall display original document alongside extracted fields
- **FR-005.4**: Reviewer corrections shall be accepted and re-validated automatically
- **FR-005.5**: Reviewer actions shall be logged for audit trail

### FR-006: Delivery
- **FR-006.1**: System shall deliver validated invoices via configurable webhooks
- **FR-006.2**: System shall support upsert to PostgreSQL database
- **FR-006.3**: System shall support batch CSV/JSONL export to cloud storage
- **FR-006.4**: System shall support ERP-specific payloads (NetSuite, QuickBooks, Xero)
- **FR-006.5**: System shall guarantee at-least-once delivery with idempotency keys

### FR-007: Observability
- **FR-007.1**: System shall emit structured logs for every processing stage
- **FR-007.2**: System shall export metrics: latency, throughput, error rates, confidence distribution
- **FR-007.3**: System shall provide distributed traces with correlation IDs
- **FR-007.4**: System shall alert on validation failure rate > 5% over 5-minute window

---

## Non-Functional Requirements

### NFR-001: Performance
- **NFR-001.1**: End-to-end latency p50 < 10 seconds, p95 < 30 seconds per document
- **NFR-001.2**: System shall process 100 concurrent documents without degradation
- **NFR-001.3**: Text extraction stage < 3 seconds for typical 3-page PDF

### NFR-002: Reliability
- **NFR-002.1**: System availability 99.9% (excluding scheduled maintenance)
- **NFR-002.2**: Automatic retry with exponential backoff for transient failures (max 3 retries)
- **NFR-002.3**: Dead letter queue for documents failing all retries
- **NFR-002.4**: Idempotent processing - duplicate submissions produce same result

### NFR-003: Scalability
- **NFR-003.1**: Horizontal scaling of extraction workers via queue depth
- **NFR-003.2**: Support 10,000 documents/day baseline, burst to 50,000/day
- **NFR-003.3**: Stateless workers for zero-downtime deployments

### NFR-004: Security
- **NFR-004.1**: All data encrypted in transit (TLS 1.3) and at rest (AES-256)
- **NFR-004.2**: API credentials stored in secret manager (never in code/config)
- **NFR-004.3**: Documents deleted after processing (configurable retention, default 30 days)
- **NFR-004.4**: Audit log of all document access and transformations (immutable)
- **NFR-004.5**: PII detection and optional redaction before LLM processing

### NFR-005: Compliance
- **NFR-005.1**: Architecture supports SOC 2 Type II controls
- **NFR-005.2**: GDPR-compliant: right to deletion, data portability, processing records
- **NFR-005.3**: HIPAA-ready with BAA-enabled providers (Azure, AWS)
- **NFR-005.4**: Data residency controls (region-specific processing)

### NFR-006: Maintainability
- **NFR-006.1**: 80%+ unit test coverage on validation and business logic
- **NFR-006.2**: Integration tests for all external API contracts
- **NFR-006.3**: Comprehensive documentation with architecture decision records (ADRs)
- **NFR-006.4**: Feature flags for model selection, validation rules, delivery targets

---

## Acceptance Criteria

| ID | Scenario | Expected Result |
|----|----------|-----------------|
| AC-001 | Valid digital PDF invoice uploaded | Extracted JSON matches schema, all math validates, confidence > 0.9 |
| AC-002 | Scanned invoice image uploaded | OCR extracts text, LLM parses fields, confidence > 0.8 |
| AC-003 | Invoice with line item math error | Validation fails, routed to human review with specific error |
| AC-004 | Duplicate invoice (same vendor + number) | Flagged as duplicate, not re-processed |
| AC-005 | Low confidence extraction (< 0.85) | Routed to review queue with original document |
| AC-006 | Webhook delivery fails (5xx) | Retried with exponential backoff, alerted after 3 failures |
| AC-007 | Processing exceeds 30 seconds | Timeout handling, partial results saved, alert fired |
| AC-008 | Malformed PDF (corrupted) | Graceful error, logged, sent to dead letter queue |