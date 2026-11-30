# Document Intelligent Processor (DIP) — Architecture Portfolio Project

**AI Automation Specialist Portfolio Project**

> **This is an architecture and design portfolio project.** It contains system specifications, data models, validation logic, and AI-generated implementation code. It has not been deployed or run in production. All metrics below are **illustrative estimates based on industry benchmarks**, not measured outcomes.

---

## What This Repository Contains

This repository demonstrates the ability to **design** an end-to-end AI automation pipeline for invoice processing. It includes:

1. **Architecture & Design (`/docs`)**: Requirements, data flow specifications, security/compliance considerations, and cost/ROI modeling with illustrative estimates.
2. **Core Pipeline Design (`/code`)**: Python module specifications for:
   - **Extraction (`/extraction`)**: Multi-model LLM extractor design with structured output enforcement, Pydantic schema validation, and fallback routing.
   - **Ingestion (`/ingestion`)**: Gmail API and PDF text/table extraction client specifications.
   - **Preprocessing (`/preprocessing`)**: OCR engine client design (Tesseract, Azure Document Intelligence).
   - **Delivery (`/delivery`)**: Webhook dispatcher, ERP integration client specs, database upsert patterns.
   - **Resilience Patterns (`/pipeline`)**: Retry decorators, circuit breaker, idempotency, observability specifications.
3. **Testing Strategy (`/tests`)**: Test specifications for schema validation and cross-field mathematical consistency.
4. **Honest AI Disclosure**: [`AI_USAGE.md`](AI_USAGE.md) detailing what was architected vs. AI-generated.

---

## System Architecture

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

## Illustrative Business Case (Estimates)

| Metric | Manual Baseline (Est.) | Automated Target (Est.) | Improvement (Est.) |
|--------|------------------------|------------------------|---------------------|
| Processing Time | 3 min/invoice | 8 sec/invoice | ~95% faster |
| Error Rate | 3-5% | <0.5% | ~10x reduction |
| Cost/Invoice | $2.50 (labor) | $0.03 (API) | ~98% cheaper |

> **Note:** These are illustrative estimates based on industry benchmarks for similar document processing automations. They have not been measured in production.

---

## Documentation Index

- [System Requirements](docs/requirements.md) — Functional & non-functional requirements
- [Data Flow Specification](docs/data_flow.md) — Detailed stage-by-stage data flow
- [Security & Compliance](docs/security.md) — Threat model, controls, compliance mapping
- [Cost & ROI Analysis](docs/cost_analysis.md) — Detailed cost breakdown with estimates

---

## Code Structure

```
ai-automation-portfolio/
├── README.md
├── architecture.mmd
├── AI_USAGE.md              # Honest AI usage disclosure
├── docs/
│   ├── requirements.md
│   ├── data_flow.md
│   ├── security.md
│   └── cost_analysis.md
├── code/
│   ├── extraction/
│   │   ├── schemas.py       # Pydantic models with cross-field validation
│   │   ├── prompts.py       # Few-shot prompts, structured output schema
│   │   ├── extractor.py     # Multi-model extractor with fallback
│   │   └── validators.py    # Business rule validators
│   ├── ingestion/
│   ├── preprocessing/
│   ├── delivery/
│   └── pipeline/
├── tests/
│   └── test_schemas.py      # Schema validation tests
├── requirements.txt
└── LICENSE
```

---

## What Works vs. What's Specified

| Component | Status |
|-----------|--------|
| Pydantic schemas with cross-field validation | **Implemented** (in `code/extraction/schemas.py`) |
| Unit tests for schemas | **Implemented** (in `tests/test_schemas.py`) |
| Prompt templates & few-shot examples | **Implemented** (in `code/extraction/prompts.py`) |
| Extractor with multi-model fallback | **AI-generated implementation** (not tested in production) |
| Ingestion clients (Gmail, Drive, OCR) | **AI-generated implementation** (not tested in production) |
| Delivery clients (ERP, DB, Webhook) | **AI-generated implementation** (not tested in production) |
| Retry/circuit breaker patterns | **AI-generated implementation** (not tested in production) |
| Docker, CI/CD, deployment configs | **AI-generated** (not tested) |

---

## Quick Start (For Code Review Only)

```bash
# 1. Clone repository
git clone https://github.com/chainsup4-collab/ai-automation-portfolio
cd ai-automation-portfolio

# 2. Set up virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Run schema tests (only validated working component)
pytest tests/test_schemas.py -v
```

> **Note:** Only the schema tests are validated to run. The implementation code in `code/` was AI-generated and has not been integration-tested. The `code/` folder may have import issues (see known issues below).

---

## Known Issues

1. **Module name conflict**: The `code/` folder may conflict with Python's built-in `code` module. Rename to `src/` for execution.
2. **Missing dependencies**: `email-validator` is required for Pydantic v2 email validation but not in `requirements.txt`.
3. **No Dockerfile**: Referenced in docs but not present in repo.
4. **Not integration tested**: The AI-generated implementation code has not been run end-to-end.

---

## Author

**Darren Kyle G. Espino** — Mechanical Engineering Graduate, aspiring AI Automation Specialist  
[GitHub](https://github.com/chainsup4-collab) | [Portfolio Index](https://github.com/chainsup4-collab/ai-automation-portfolio-index)

---

## License

MIT License — See [LICENSE](LICENSE) for details.