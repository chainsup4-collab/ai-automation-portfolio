# Cost Analysis

## Executive Summary

| Volume Tier | Monthly Documents | Recommended Architecture | Est. Monthly Cost | Cost/Invoice |
|-------------|-------------------|-------------------------|-------------------|--------------|
| **Startup** | 1,000 | Serverless (Lambda + Step Functions) | $12-25 | $0.012-0.025 |
| **Growth** | 10,000 | Containerized (Cloud Run / Fargate) | $45-120 | $0.0045-0.012 |
| **Scale** | 100,000 | Kubernetes (EKS/GKE) + Spot | $300-800 | $0.003-0.008 |
| **Enterprise** | 1,000,000+ | Dedicated + Reserved + Local Models | $2,000-5,000 | $0.002-0.005 |

---

## Cost Breakdown by Component

### 1. LLM API Costs (Dominant Variable Cost)

| Model | Input Cost/1M tokens | Output Cost/1M tokens | Avg Tokens/Invoice | Cost/Invoice |
|-------|---------------------|----------------------|-------------------|--------------|
| **Claude 3.5 Sonnet** | $3.00 | $15.00 | ~2,500 | **$0.0225** |
| **GPT-4o** | $2.50 | $10.00 | ~2,500 | **$0.0156** |
| **Claude 3 Haiku** | $0.25 | $1.25 | ~2,500 | **$0.0019** |
| **GPT-4o-mini** | $0.15 | $0.60 | ~2,500 | **$0.0009** |
| **Llama 3.1 70B (API)** | $0.80 | $0.80 | ~2,500 | **$0.0020** |
| **Llama 3.1 70B (Self-hosted)** | — | — | — | **$0.0005** (compute only) |

**Optimization Strategies:**
- **Tiered routing**: Haiku/mini for simple invoices → Sonnet/4o for complex
- **Caching**: Vendor-specific prompts cached (90%+ cache hit for repeat vendors)
- **Batch API**: 50% discount for async processing (OpenAI Batch, Anthropic Message Batches)
- **Local models**: Self-host Llama for high-volume, lower-complexity documents

### 2. OCR & Document Intelligence

| Service | Cost/1,000 pages | Best For |
|---------|------------------|----------|
| **Azure Document Intelligence (prebuilt-invoice)** | $10.00 | Highest accuracy, structured output |
| **AWS Textract (AnalyzeExpense)** | $15.00 | AWS-native, good table extraction |
| **Google Document AI (Invoice Parser)** | $20.00 | GCP-native |
| **Tesseract (Self-hosted)** | $0.00 (compute only) | Cost optimization, lower accuracy |
| **pdfplumber/PyMuPDF (Digital PDF)** | $0.00 | Free, perfect for digital PDFs |

**Recommendation**: Hybrid approach
- Digital PDFs → pdfplumber (free)
- Scanned images → Azure Document Intelligence (best accuracy/price)
- Fallback → Tesseract

### 3. Compute Infrastructure

#### Serverless (AWS Lambda + Step Functions / GCP Cloud Run)
| Volume | Lambda Invocations | Duration (avg) | Monthly Cost |
|--------|-------------------|----------------|--------------|
| 1,000 | 1,000 | 15s | $0.50 |
| 10,000 | 10,000 | 15s | $5.00 |
| 100,000 | 100,000 | 15s | $50.00 |

**Step Functions / Workflows**: $0.025 per 1,000 state transitions
- 10,000 invoices × 7 states = 70,000 transitions = **$1.75/month**

#### Containerized (Cloud Run / Fargate)
| Configuration | vCPU | Memory | Monthly Cost (10k invoices) |
|---------------|------|--------|----------------------------|
| Cloud Run (min 0, max 10) | 2 | 4 GiB | $15-40 |
| Fargate (2 tasks constant) | 2 | 4 GiB | $60-80 |
| Cloud Run (GPU for local LLM) | 4 | 16 GiB + T4 | $200-400 |

#### Kubernetes (EKS/GKE) - Spot Instances
| Configuration | Monthly Cost (100k invoices) |
|---------------|------------------------------|
| 3× m6i.large (Spot) + 1× g5.xlarge (Spot) | $150-300 |

### 4. Storage & Data Transfer

| Component | Monthly Cost (10k invoices) |
|-----------|----------------------------|
| S3 Standard (raw docs, 30-day retention) | $0.50 |
| S3 Glacier (archive, 7-year) | $2.00 |
| PostgreSQL (RDS/Cloud SQL, db.t3.micro) | $15.00 |
| Redis (ElastiCache/Memorystore, cache) | $15.00 |
| Data Transfer (ingress free, egress) | $5.00 |

### 5. Observability

| Tool | Monthly Cost |
|------|-------------|
| **Datadog** (full stack) | $150-500 |
| **Grafana Cloud** (metrics + logs + traces) | $50-200 |
| **Self-hosted** (Prometheus + Loki + Tempo) | $20-50 (compute only) |
| **CloudWatch / Cloud Logging** | $10-50 |

---

## Detailed Monthly Cost Scenarios

### Scenario A: Startup (1,000 invoices/month)
**Architecture**: Serverless, Haiku for extraction, pdfplumber + Azure DI for OCR

| Component | Cost |
|-----------|------|
| LLM (Haiku, 1k × 2.5k tokens) | $2.50 |
| OCR (200 scanned × $10/1k) | $2.00 |
| Lambda + Step Functions | $1.00 |
| Storage + DB | $20.00 |
| Observability (Grafana Cloud) | $50.00 |
| **Total** | **~$75/month** |

### Scenario B: Growth (10,000 invoices/month)
**Architecture**: Cloud Run, tiered routing (Haiku → Sonnet), Azure DI

| Component | Cost |
|-----------|------|
| LLM (8k Haiku + 2k Sonnet) | $45.00 |
| OCR (2,000 scanned) | $20.00 |
| Cloud Run (2 vCPU, 4GB) | $35.00 |
| PostgreSQL (db.t3.small) | $30.00 |
| Redis + Storage | $25.00 |
| Observability | $100.00 |
| **Total** | **~$255/month** |

### Scenario C: Scale (100,000 invoices/month)
**Architecture**: EKS Spot, batch API, self-hosted Llama for 60%

| Component | Cost |
|-----------|------|
| LLM (40k Sonnet batch + 60k Llama self-hosted) | $400.00 |
| OCR (20,000 scanned) | $200.00 |
| EKS (Spot instances) | $300.00 |
| RDS (db.r6g.large) | $150.00 |
| ElastiCache + S3 | $100.00 |
| Observability (self-hosted) | $50.00 |
| **Total** | **~$1,200/month** |

---

## Cost Optimization Checklist

### Immediate (No Code Changes)
- [ ] Enable **prompt caching** (Anthropic: 90% discount on cached tokens)
- [ ] Use **Batch API** for non-urgent processing (50% off)
- [ ] Right-size **Cloud Run/Fargate** CPU/memory
- [ ] Enable **S3 Intelligent Tiering** for document storage
- [ ] Use **Spot instances** for batch workers

### Short-term (Code Changes)
- [ ] Implement **vendor learning** (cache vendor-specific prompts/layouts)
- [ ] Add **confidence-based routing** (Haiku → Sonnet escalation)
- [ ] Implement **deduplication** at ingestion (avoid reprocessing)
- [ ] Compress **OCR input images** (reduce Azure DI page count)

### Long-term (Architecture Changes)
- [ ] **Self-host Llama 3.1 70B** on GPU spot instances for high volume
- [ ] **Fine-tune smaller model** (Llama 3.1 8B) on your invoice data
- [ ] **Pre-extraction classifier** to route simple vs complex docs
- [ ] **Active learning loop** to continuously improve extraction accuracy

---

## ROI Calculation

### Manual Processing Baseline
| Metric | Value |
|--------|-------|
| Time per invoice | 3 minutes |
| Hourly cost (fully loaded) | $35/hour |
| Cost per invoice | $1.75 |
| Monthly cost (10k invoices) | $17,500 |

### Automated Processing (Growth Tier)
| Metric | Value |
|--------|-------|
| Monthly infrastructure | $255 |
| Cost per invoice | $0.0255 |
| Monthly savings | $17,245 |
| **Annual savings** | **$206,940** |
| **ROI** | **6,762%** |

### Payback Period
- Development effort: ~3 weeks (1 engineer)
- Development cost: ~$15,000
- **Payback: < 1 month**

---

## Budget Planning Template

```yaml
# Annual budget by volume tier
annual_budget:
  startup_1k:
    infrastructure: $900
    development: $15,000
    maintenance: $5,000
    total: $20,900
    
  growth_10k:
    infrastructure: $3,060
    development: $25,000
    maintenance: $10,000
    total: $38,060
    
  scale_100k:
    infrastructure: $14,400
    development: $50,000
    maintenance: $25,000
    total: $89,400

# Cost per invoice at scale
cost_per_invoice:
  startup_1k: $0.075
  growth_10k: $0.0255
  scale_100k: $0.012
  enterprise_1M: $0.005
```

---

## Vendor Negotiation Levers

| Vendor | Negotiation Points |
|--------|-------------------|
| **Anthropic** | Volume discounts >10M tokens/mo, committed use discounts |
| **OpenAI** | Batch API, enterprise agreement, dedicated capacity |
| **Azure/AWS/GCP** | Enterprise agreement, reserved capacity, support tier |
| **Datadog/Grafana** | Annual commit, log-based vs host-based pricing |

---

*Last updated: 2024 | Prices subject to change | Verify current pricing before budgeting*