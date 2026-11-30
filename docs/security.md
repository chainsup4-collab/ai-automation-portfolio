# Security & Compliance Considerations

## Threat Model

### Assets
| Asset | Classification | Risk if Compromised |
|-------|----------------|---------------------|
| Raw invoice documents | Confidential (financial data, PII) | Financial fraud, vendor impersonation, regulatory fines |
| Extracted invoice data | Confidential | Business intelligence leakage, tax fraud |
| Vendor master data | Internal | Supply chain attacks, payment diversion |
| API credentials (LLM, ERP, Email) | Secret | Unauthorized access, cost abuse, data exfiltration |
| Audit logs | Internal | Compliance violations, forensic blind spots |

### Threat Actors
- **External attackers**: Credential stuffing, API abuse, injection attacks
- **Malicious insiders**: Data exfiltration, unauthorized access to financial data
- **Compromised vendors**: Invoice fraud, business email compromise (BEC)
- **Supply chain**: Malicious dependencies, compromised LLM providers

---

## Security Controls by Layer

### 1. Network & Infrastructure
- **Private networking**: All components in VPC/VNet, no public IPs
- **WAF**: Rate limiting, IP allowlists for webhook endpoints
- **DDoS protection**: Cloud provider native (AWS Shield, Cloud Armor)
- **Service mesh**: mTLS between services (Istio/Linkerd or cloud-native)

### 2. Identity & Access
| Component | Auth Method | Principle |
|-----------|-------------|-----------|
| Ingestion APIs | OAuth 2.0 / OIDC | Least privilege scopes |
| Internal service-to-service | mTLS + SPIFFE / Cloud IAM | Zero trust |
| LLM API keys | Secret Manager + IAM | Rotation every 90 days |
| Database | IAM auth / cert-based | No passwords in config |
| Admin UI | SSO (SAML/OIDC) + MFA | RBAC: viewer, operator, admin |

### 3. Data Protection

#### Encryption
| State | Standard | Key Management |
|-------|----------|----------------|
| In transit | TLS 1.3 (min) | Provider-managed |
| At rest (S3) | AES-256 (SSE-S3 or SSE-KMS) | Customer-managed KMS key |
| At rest (DB) | TDE (Transparent Data Encryption) | Cloud KMS |
| In memory | Application-level for PII fields | Envelope encryption |

#### Data Minimization
- Extract only fields defined in schema
- Discard raw document text after extraction (configurable, default 7 days)
- Never log full document content or extracted PII (tax IDs, bank details)
- Hash-based dedup uses content hash, not content

#### PII Handling
```python
# Example: PII detection before LLM call
from presidio_analyzer import AnalyzerEngine

analyzer = AnalyzerEngine()
results = analyzer.analyze(text=document_text, language="en")

# Redact or tokenize sensitive entities
for result in results:
    if result.entity_type in ["CREDIT_CARD", "US_SSN", "US_BANK_NUMBER", "IBAN"]:
        document_text = document_text[:result.start] + f"[{result.entity_type}]" + document_text[result.end:]
```

### 4. Application Security

#### Input Validation
- MIME type verification via `python-magic` (not extension)
- File size limits: 50MB max per document
- Page count limits: 50 pages max
- Sanitize filenames (path traversal prevention)

#### LLM Security
- **Prompt injection defense**: 
  - System prompt separated from user content
  - Input length limits
  - Output parsing via strict JSON Schema (not free text)
- **Data leakage prevention**:
  - No few-shot examples with real data
  - Temperature = 0 for deterministic extraction
  - No conversation history between requests

#### Output Encoding
- All webhook deliveries: JSON with proper content-type
- CSV exports: RFC 4180 compliant, injection-safe (=@+- prefix handling)

### 5. Secrets Management
```yaml
# .env.example (COMMITTED - no secrets)
ANTHROPIC_API_KEY=
OPENAI_API_KEY=
AZURE_DOC_INTEL_KEY=
AZURE_DOC_INTEL_ENDPOINT=
GMAIL_CLIENT_ID=
GMAIL_CLIENT_SECRET=
DATABASE_URL=
WEBHOOK_SECRET=
ENCRYPTION_KEY=

# Actual secrets in: AWS Secrets Manager / GCP Secret Manager / HashiCorp Vault
# Referenced at runtime via environment variable injection
```

### 6. Audit Logging
**Immutable audit trail for:**
- Document ingestion (source, hash, user/API key)
- Extraction (model, tokens, confidence)
- Validation (pass/fail, errors)
- Human review (reviewer, action, before/after)
- Delivery (target, status, response)
- Admin actions (config changes, user management, secret rotation)

**Log format (JSON):**
```json
{
  "timestamp": "2024-01-15T10:30:00.123Z",
  "correlation_id": "doc_abc123",
  "event_type": "InvoiceValidated",
  "actor": "system",
  "action": "validation_passed",
  "resource": "invoice",
  "resource_id": "doc_abc123",
  "details": {"errors": 0, "duration_ms": 45},
  "outcome": "success"
}
```

---

## Compliance Mapping

### SOC 2 Type II
| Trust Criterion | Implementation |
|-----------------|----------------|
| **Security** | Access controls, encryption, monitoring, incident response |
| **Availability** | 99.9% SLA, health checks, auto-scaling, multi-AZ |
| **Processing Integrity** | Validation pipeline, idempotency, dead letter queue, audit logs |
| **Confidentiality** | Encryption, data minimization, access controls, retention policies |
| **Privacy** | PII detection, consent records, deletion workflows, DPIA |

### GDPR
| Requirement | Implementation |
|-------------|----------------|
| **Lawful basis** | Legitimate interest (vendor contract processing) |
| **Data minimization** | Schema-defined extraction only |
| **Storage limitation** | Configurable retention (default 30 days raw, 7 years structured) |
| **Right to access** | Export all data for a vendor/invoice via API |
| **Right to erasure** | Admin API to purge document + derived data |
| **DPIA** | Completed for invoice processing pipeline |
| **Breach notification** | 72-hour alerting via monitoring stack |

### HIPAA (if processing medical billing)
- BAA with cloud provider and LLM vendor (Azure OpenAI, AWS Bedrock)
- Encryption at rest/in transit mandatory
- Audit logs 6+ years
- Minimum necessary rule enforced by schema
- Business Associate Agreement with all subprocessors

---

## Incident Response

### Severity Levels
| Level | Criteria | Response Time | Escalation |
|-------|----------|---------------|------------|
| **SEV-1** | Data breach, complete outage, PII exposure | 15 min | CTO, Legal, CISO |
| **SEV-2** | Partial outage, validation failure spike, credential leak | 1 hour | Engineering Lead, Security |
| **SEV-3** | Single document processing failure, minor bug | 4 hours | On-call Engineer |

### Runbooks
- **Credential rotation**: Automated via secret manager rotation + deployment
- **Data breach**: Contain → Assess → Notify → Remediate → Postmortem
- **Model hallucination spike**: Rollback to previous prompt version, increase human review threshold
- **Vendor compromise**: Block vendor domain, alert AP team, review recent invoices

---

## Security Testing

| Test | Frequency | Tool |
|------|-----------|------|
| SAST | Every PR | GitHub CodeQL / Semgrep |
| Dependency scanning | Daily | Dependabot / Snyk |
| Container scanning | Every build | Trivy / Grype |
| Penetration test | Annual | Third-party |
| Red team exercise | Annual | Internal/External |
| Chaos engineering | Quarterly | Chaos Mesh / Gremlin |

---

## Secure Development Practices

1. **Threat modeling** for every new feature (STRIDE)
2. **Security requirements** in PR template
3. **No secrets in code** - pre-commit hooks + CI checks
4. **Signed commits** - GPG verification required
5. **Dependency pinning** - `pip-tools` / `renovate` for updates
6. **Security training** - Annual for all engineers