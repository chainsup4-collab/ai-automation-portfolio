# AI Automation Specialist Portfolio Project

Welcome to the **Document Intelligent Processor (DIP)** repository! This repository showcases an enterprise-grade AI automation pipeline designed to extract structured invoice data from unstructured documents (PDFs, images, emails) and deliver clean, validated JSON into ERP/accounting systems.

---

## 🚀 What's Inside

This repository is built to demonstrate senior-level AI automation and systems engineering skills:

1. **Architecture & Design (`/docs`)**: Comprehensive requirements, data flow diagrams, security/compliance considerations, and detailed cost-benefit/ROI analysis.
2. **Core Pipeline (`/code`)**: Production-ready Python modules for:
   - **Extraction (`/extraction`)**: Multi-model LLM extractor (Anthropic Claude 3.5 Sonnet + OpenAI GPT-4o) with few-shot prompt caching, strict Pydantic JSON schema validation, and fallback mechanisms.
   - **Ingestion (`/ingestion`)**: Gmail API client and PDF text/table extraction (`pdfplumber` / PyMuPDF).
   - **Preprocessing (`/preprocessing`)**: OCR engine client supporting Tesseract and Azure Document Intelligence.
   - **Delivery (`/delivery`)**: Webhook dispatcher (with HMAC signing), NetSuite/QuickBooks ERP integrations, PostgreSQL upsert client, and batch file exporter.
   - **Resilience & Monitoring (`/pipeline`)**: Retry decorators, circuit breaker pattern, idempotency store, Prometheus metrics, OpenTelemetry tracing, and structured JSON logging.
3. **Testing (`/tests`)**: Robust unit tests with `pytest` covering schema validation and cross-field mathematical consistency.

---

## 🏗️ System Architecture

```mermaid
flowchart TD
    A[Email / API / Drive] --> B[Document Ingestion Layer]
    B --> C{File Type?}
    C -->|PDF| D[PDF Text Extraction]
    C -->|Image| E[OCR - Tesseract/Azure]
    C -->|Text| F[Direct Pass-through]
    D --> G[LLM Extraction Engine]
    E --> G
    F --> G
    G --> H[Schema & Rule Validation]
    H -->|Valid| I[Structured JSON Output]
    H -->|Invalid| J[Human Review Queue]
    I --> K[ERP / Database / Webhook]
```

---

## 📋 Quick Start

```bash
# 1. Clone repository
git clone https://github.com/chainsup4-collab/ai-automation-portfolio
cd ai-automation-portfolio

# 2. Set up virtual environment
python -m venv .venv
source .venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Run tests
pytest tests/ -v
```

---

## 📄 Documentation Index

- [System Requirements](docs/requirements.md)
- [Data Flow Specification](docs/data_flow.md)
- [Security & Compliance](docs/security.md)
- [Cost & ROI Analysis](docs/cost_analysis.md)

---

## 👤 Author

**Darren** — AI Automation Specialist  
[GitHub](https://github.com/chainsup4-collab)
