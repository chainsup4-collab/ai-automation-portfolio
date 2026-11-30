"""
Delivery layer for sending validated invoices to downstream systems.
Supports webhooks, ERP APIs, databases, and file exports.
"""

import os
import json
import logging
import hashlib
import hmac
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone
from urllib.parse import urljoin

import requests
import psycopg2
from psycopg2.extras import RealDictCursor
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

logger = logging.getLogger(__name__)


@dataclass
class DeliveryResult:
    """Result of a delivery attempt."""
    target: str
    status: str  # success, failed, retry
    external_id: Optional[str] = None
    error: Optional[str] = None
    response_data: Optional[Dict] = None
    timestamp: str = None

    def __post_init__(self):
        if self.timestamp is None:
            self.timestamp = datetime.now(timezone.utc).isoformat()


class DeliveryTarget(ABC):
    """Abstract base class for delivery targets."""

    @abstractmethod
    def deliver(self, invoice: 'Invoice', idempotency_key: str) -> DeliveryResult:
        """Deliver invoice to target system."""
        pass

    @abstractmethod
    def get_name(self) -> str:
        """Return target name."""
        pass


class WebhookDelivery(DeliveryTarget):
    """Generic webhook delivery with HMAC signing."""

    def __init__(
        self,
        url: str,
        secret: str = None,
        timeout: int = 30,
        headers: Dict[str, str] = None
    ):
        self.url = url
        self.secret = secret
        self.timeout = timeout
        self.headers = headers or {'Content-Type': 'application/json'}

    def get_name(self) -> str:
        return f'webhook:{self.url}'

    def _sign_payload(self, payload: bytes) -> str:
        """Generate HMAC signature for payload."""
        if not self.secret:
            return ''
        return hmac.new(
            self.secret.encode(),
            payload,
            hashlib.sha256
        ).hexdigest()

    @retry(
        wait=wait_exponential(multiplier=1, min=2, max=30),
        stop=stop_after_attempt(3),
        retry=retry_if_exception_type((requests.Timeout, requests.ConnectionError, requests.HTTPError)),
        reraise=True
    )
    def deliver(self, invoice: 'Invoice', idempotency_key: str) -> DeliveryResult:
        payload = invoice.model_dump(mode='json')
        payload_bytes = json.dumps(payload, separators=(',', ':')).encode()

        headers = self.headers.copy()
        headers['X-Idempotency-Key'] = idempotency_key
        if self.secret:
            headers['X-Signature'] = self._sign_payload(payload_bytes)

        try:
            response = requests.post(
                self.url,
                data=payload_bytes,
                headers=headers,
                timeout=self.timeout
            )
            response.raise_for_status()

            return DeliveryResult(
                target=self.get_name(),
                status='success',
                external_id=response.headers.get('X-External-ID'),
                response_data=response.json() if response.content else {}
            )

        except requests.HTTPError as e:
            return DeliveryResult(
                target=self.get_name(),
                status='failed',
                error=f"HTTP {e.response.status_code}: {e.response.text}"
            )
        except requests.RequestException as e:
            raise  # Let tenacity handle retry


class NetSuiteDelivery(DeliveryTarget):
    """NetSuite SuiteTalk REST API delivery."""

    def __init__(
        self,
        account_id: str,
        consumer_key: str,
        consumer_secret: str,
        token_id: str,
        token_secret: str,
        base_url: str = None
    ):
        self.account_id = account_id
        self.base_url = base_url or f"https://{account_id}.suitetalk.api.netsuite.com"
        self.auth = self._build_oauth1_auth(consumer_key, consumer_secret, token_id, token_secret)

    def _build_oauth1_auth(self, ck, cs, tk, ts):
        from requests_oauthlib import OAuth1
        return OAuth1(ck, client_secret=cs, resource_owner_key=tk, resource_owner_secret=ts, signature_method='HMAC-SHA256')

    def get_name(self) -> str:
        return 'netsuite'

    def _transform_to_netsuite(self, invoice: 'Invoice') -> Dict:
        """Transform invoice to NetSuite VendorBill format."""
        return {
            'externalId': invoice.invoice_number,
            'entity': {'id': self._get_or_create_vendor(invoice.vendor)},
            'tranDate': invoice.invoice_date.isoformat(),
            'dueDate': invoice.due_date.isoformat() if invoice.due_date else None,
            'currency': {'name': invoice.currency},
            'itemList': {
                'items': [
                    {
                        'item': {'name': item.description[:80]},
                        'quantity': item.quantity,
                        'rate': float(item.unit_price),
                        'amount': float(item.total),
                        'description': item.description
                    }
                    for item in invoice.line_items
                ]
            },
            'memo': f"Auto-imported from {invoice.vendor.name}",
            'customFieldList': [
                {'scriptId': 'custbody_ai_extracted', 'value': True},
                {'scriptId': 'custbody_ai_confidence', 'value': invoice.confidence_score}
            ]
        }

    def _get_or_create_vendor(self, vendor) -> int:
        """Look up or create vendor in NetSuite. Returns internal ID."""
        # Implementation would search/create via NetSuite API
        # Placeholder - in production, implement vendor sync
        return 12345

    @retry(
        wait=wait_exponential(multiplier=1, min=5, max=60),
        stop=stop_after_attempt(3),
        retry=retry_if_exception_type((requests.Timeout, requests.ConnectionError)),
        reraise=True
    )
    def deliver(self, invoice: 'Invoice', idempotency_key: str) -> DeliveryResult:
        payload = self._transform_to_netsuite(invoice)

        try:
            response = requests.post(
                urljoin(self.base_url, '/services/rest/record/v1/vendorBill'),
                json=payload,
                auth=self.auth,
                headers={'Content-Type': 'application/json', 'Prefer': 'return=representation'},
                timeout=60
            )
            response.raise_for_status()

            result = response.json()
            return DeliveryResult(
                target=self.get_name(),
                status='success',
                external_id=result.get('id'),
                response_data=result
            )

        except requests.HTTPError as e:
            if e.response.status_code == 409:  # Duplicate
                return DeliveryResult(
                    target=self.get_name(),
                    status='success',  # Idempotent - already exists
                    external_id=idempotency_key,
                    error='Duplicate (already exists)'
                )
            raise


class QuickBooksDelivery(DeliveryTarget):
    """QuickBooks Online API delivery."""

    def __init__(
        self,
        company_id: str,
        access_token: str,
        refresh_token: str,
        client_id: str,
        client_secret: str,
        sandbox: bool = False
    ):
        self.company_id = company_id
        self.access_token = access_token
        self.base_url = (
            'https://sandbox-quickbooks.api.intuit.com' if sandbox
            else 'https://quickbooks.api.intuit.com'
        )
        self.token_info = {
            'access_token': access_token,
            'refresh_token': refresh_token,
            'client_id': client_id,
            'client_secret': client_secret
        }

    def get_name(self) -> str:
        return 'quickbooks'

    def _get_headers(self) -> Dict:
        return {
            'Authorization': f'Bearer {self.access_token}',
            'Content-Type': 'application/json',
            'Accept': 'application/json'
        }

    def _transform_to_qbo(self, invoice: 'Invoice') -> Dict:
        """Transform to QuickBooks Bill format."""
        return {
            'VendorRef': {'name': invoice.vendor.name},
            'TxnDate': invoice.invoice_date.isoformat(),
            'DueDate': invoice.due_date.isoformat() if invoice.due_date else None,
            'CurrencyRef': {'value': invoice.currency},
            'Line': [
                {
                    'DetailType': 'AccountBasedExpenseLineDetail',
                    'Amount': float(item.total),
                    'Description': item.description,
                    'AccountBasedExpenseLineDetail': {
                        'AccountRef': {'name': 'Cost of Goods Sold'},
                        'Qty': item.quantity,
                        'UnitPrice': float(item.unit_price)
                    }
                }
                for item in invoice.line_items
            ],
            'PrivateNote': f"AI Extracted - Confidence: {invoice.confidence_score}"
        }

    @retry(
        wait=wait_exponential(multiplier=1, min=5, max=60),
        stop=stop_after_attempt(3),
        reraise=True
    )
    def deliver(self, invoice: 'Invoice', idempotency_key: str) -> DeliveryResult:
        payload = self._transform_to_qbo(invoice)

        try:
            response = requests.post(
                f'{self.base_url}/v3/company/{self.company_id}/bill',
                json=payload,
                headers=self._get_headers(),
                params={'minorversion': '65'},
                timeout=60
            )
            response.raise_for_status()

            result = response.json()
            return DeliveryResult(
                target=self.get_name(),
                status='success',
                external_id=result.get('Bill', {}).get('Id'),
                response_data=result
            )

        except requests.HTTPError as e:
            if e.response.status_code == 400 and 'duplicate' in str(e).lower():
                return DeliveryResult(
                    target=self.get_name(),
                    status='success',
                    external_id=idempotency_key,
                    error='Duplicate (already exists)'
                )
            raise


class DatabaseDelivery(DeliveryTarget):
    """PostgreSQL database delivery with upsert."""

    def __init__(
        self,
        dsn: str = None,
        host: str = None,
        port: int = 5432,
        database: str = None,
        user: str = None,
        password: str = None,
        table: str = 'invoices'
    ):
        self.dsn = dsn or os.getenv('DATABASE_URL')
        if not self.dsn and host:
            self.dsn = f"postgresql://{user}:{password}@{host}:{port}/{database}"
        self.table = table
        self._conn = None

    def get_name(self) -> str:
        return f'postgresql:{self.table}'

    def _get_connection(self):
        if self._conn is None or self._conn.closed:
            self._conn = psycopg2.connect(self.dsn, cursor_factory=RealDictCursor)
        return self._conn

    def _ensure_table(self):
        """Create table if not exists."""
        conn = self._get_connection()
        with conn.cursor() as cur:
            cur.execute(f"""
                CREATE TABLE IF NOT EXISTS {self.table} (
                    id BIGSERIAL PRIMARY KEY,
                    vendor_id VARCHAR(255) NOT NULL,
                    invoice_number VARCHAR(255) NOT NULL,
                    invoice_date DATE NOT NULL,
                    due_date DATE,
                    vendor_name VARCHAR(500) NOT NULL,
                    vendor_tax_id VARCHAR(100),
                    customer_name VARCHAR(500) NOT NULL,
                    currency CHAR(3) NOT NULL DEFAULT 'USD',
                    subtotal NUMERIC(14,2) NOT NULL,
                    tax_amount NUMERIC(14,2) NOT NULL DEFAULT 0,
                    total_amount NUMERIC(14,2) NOT NULL,
                    payment_terms VARCHAR(50),
                    po_number VARCHAR(100),
                    data JSONB NOT NULL,
                    confidence_score NUMERIC(3,2),
                    status VARCHAR(20) NOT NULL DEFAULT 'validated',
                    idempotency_key VARCHAR(64) UNIQUE NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                CREATE INDEX IF NOT EXISTS idx_{self.table}_vendor_invoice
                ON {self.table} (vendor_id, invoice_number);
                CREATE INDEX IF NOT EXISTS idx_{self.table}_idempotency
                ON {self.table} (idempotency_key);
            """)
            conn.commit()

    def deliver(self, invoice: 'Invoice', idempotency_key: str) -> DeliveryResult:
        self._ensure_table()

        conn = self._get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(f"""
                    INSERT INTO {self.table} (
                        vendor_id, invoice_number, invoice_date, due_date,
                        vendor_name, vendor_tax_id, customer_name,
                        currency, subtotal, tax_amount, total_amount,
                        payment_terms, po_number, data, confidence_score,
                        status, idempotency_key
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                    )
                    ON CONFLICT (idempotency_key) DO UPDATE SET
                        data = EXCLUDED.data,
                        status = EXCLUDED.status,
                        confidence_score = EXCLUDED.confidence_score,
                        updated_at = NOW()
                    RETURNING id;
                """, (
                    invoice.vendor.vendor_id or invoice.vendor.name.lower().replace(' ', '_'),
                    invoice.invoice_number,
                    invoice.invoice_date,
                    invoice.due_date,
                    invoice.vendor.name,
                    invoice.vendor.tax_id,
                    invoice.customer.name,
                    invoice.currency,
                    float(invoice.subtotal),
                    float(invoice.tax_amount),
                    float(invoice.total_amount),
                    invoice.payment_terms.code if invoice.payment_terms else None,
                    invoice.purchase_order_number,
                    json.dumps(invoice.model_dump(mode='json')),
                    invoice.confidence_score,
                    'validated',
                    idempotency_key
                ))

                row = cur.fetchone()
                conn.commit()

                return DeliveryResult(
                    target=self.get_name(),
                    status='success',
                    external_id=str(row['id']) if row else idempotency_key
                )

        except Exception as e:
            conn.rollback()
            raise
        finally:
            conn.close()


class FileExportDelivery(DeliveryTarget):
    """Batch file export to cloud storage (S3, GCS, Azure Blob)."""

    def __init__(
        self,
        bucket: str,
        prefix: str = 'exports/invoices',
        format: str = 'jsonl',  # jsonl, csv, parquet
        partition_by: str = 'date',  # date, month, vendor
        s3_client=None
    ):
        self.bucket = bucket
        self.prefix = prefix
        self.format = format
        self.partition_by = partition_by
        self.s3_client = s3_client
        self._buffer = []

    def get_name(self) -> str:
        return f'file_export:{self.format}'

    def _get_partition_path(self, invoice: 'Invoice') -> str:
        """Generate partitioned path."""
        if self.partition_by == 'date':
            return invoice.invoice_date.strftime('%Y/%m/%d')
        elif self.partition_by == 'month':
            return invoice.invoice_date.strftime('%Y/%m')
        elif self.partition_by == 'vendor':
            vendor_key = invoice.vendor.name.lower().replace(' ', '_')[:50]
            return f'vendor={vendor_key}'
        return ''

    def deliver(self, invoice: 'Invoice', idempotency_key: str) -> DeliveryResult:
        """Buffer for batch export - actual write happens in flush()."""
        self._buffer.append(invoice)
        return DeliveryResult(
            target=self.get_name(),
            status='buffered',
            external_id=idempotency_key
        )

    def flush(self) -> List[DeliveryResult]:
        """Write buffered invoices to storage."""
        if not self._buffer:
            return []

        from datetime import datetime
        timestamp = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')
        partition = self._get_partition_path(self._buffer[0])
        filename = f"{self.prefix}/{partition}/invoices_{timestamp}.{self.format}"

        try:
            if self.format == 'jsonl':
                content = '\n'.join(json.dumps(inv.model_dump(mode='json')) for inv in self._buffer)
            elif self.format == 'csv':
                import csv
                import io
                output = io.StringIO()
                if self._buffer:
                    writer = csv.DictWriter(output, fieldnames=self._buffer[0].model_dump().keys())
                    writer.writeheader()
                    for inv in self._buffer:
                        writer.writerow(inv.model_dump(mode='json'))
                content = output.getvalue()
            else:
                raise ValueError(f"Unsupported format: {self.format}")

            if self.s3_client:
                self.s3_client.put_object(
                    Bucket=self.bucket,
                    Key=filename,
                    Body=content.encode('utf-8')
                )

            count = len(self._buffer)
            self._buffer.clear()

            return [DeliveryResult(
                target=self.get_name(),
                status='success',
                external_id=filename,
                response_data={'count': count}
            )]

        except Exception as e:
            logger.error(f"File export failed: {e}")
            return [DeliveryResult(
                target=self.get_name(),
                status='failed',
                error=str(e)
            )]


class DeliveryRouter:
    """Routes invoices to configured delivery targets."""

    def __init__(self, targets: List[DeliveryTarget]):
        self.targets = targets

    def deliver_all(self, invoice: 'Invoice') -> List[DeliveryResult]:
        """Deliver to all configured targets."""
        idempotency_key = self._generate_idempotency_key(invoice)
        results = []

        for target in self.targets:
            try:
                logger.info(f"Delivering to {target.get_name()}")
                result = target.deliver(invoice, idempotency_key)
                results.append(result)
                logger.info(f"Delivery to {target.get_name()}: {result.status}")
            except Exception as e:
                logger.error(f"Delivery to {target.get_name()} failed: {e}")
                results.append(DeliveryResult(
                    target=target.get_name(),
                    status='failed',
                    error=str(e)
                ))

        return results

    def _generate_idempotency_key(self, invoice: 'Invoice') -> str:
        """Generate deterministic idempotency key."""
        content = f"{invoice.vendor.name}:{invoice.invoice_number}:{invoice.total_amount}:{invoice.currency}"
        return hashlib.sha256(content.encode()).hexdigest()[:32]