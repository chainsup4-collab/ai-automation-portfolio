"""
Main pipeline orchestration for the Document Intelligent Processor.
Coordinates ingestion → preprocessing → extraction → validation → delivery.
"""

import logging
import uuid
from dataclasses import dataclass
from typing import Optional, List
from datetime import datetime, timezone

from code.extraction.schemas import Invoice, ValidationError, ReviewItem
from code.extraction.extractor import MultiModelExtractor, ExtractionConfig
from code.extraction.validators import ValidationPipeline
from code.ingestion.gmail_client import GmailClient, EmailDocument
from code.ingestion.drive_client import PDFExtractor, ExtractionResult as PDFExtractionResult
from code.preprocessing.ocr_client import OCRClient
from code.delivery.webhook_sender import DeliveryRouter, DeliveryResult

logger = logging.getLogger(__name__)


@dataclass
class ProcessingContext:
    """Context passed through pipeline stages."""
    document_id: str
    source: str
    filename: str
    mime_type: str
    raw_content: bytes
    metadata: dict


@dataclass
class PipelineResult:
    """Final result of pipeline processing."""
    document_id: str
    success: bool
    invoice: Optional[Invoice] = None
    validation_errors: List[ValidationError] = None
    review_item: Optional[ReviewItem] = None
    delivery_results: List[DeliveryResult] = None
    error: Optional[str] = None
    processing_time_ms: int = 0


class DocumentProcessor:
    """
    Main pipeline orchestrator.
    """

    def __init__(
        self,
        extractor: MultiModelExtractor = None,
        validator: ValidationPipeline = None,
        delivery_router: DeliveryRouter = None,
        pdf_extractor: PDFExtractor = None,
        ocr_client: OCRClient = None,
        confidence_threshold: float = 0.85,
        auto_review_threshold: float = 0.70
    ):
        self.extractor = extractor or MultiModelExtractor()
        self.validator = validator or ValidationPipeline()
        self.delivery_router = delivery_router or DeliveryRouter([])
        self.pdf_extractor = pdf_extractor or PDFExtractor()
        self.ocr_client = ocr_client or OCRClient()
        self.confidence_threshold = confidence_threshold
        self.auto_review_threshold = auto_review_threshold

    def process(self, context: ProcessingContext) -> PipelineResult:
        """Process a document through the full pipeline."""
        start_time = datetime.now()
        document_id = context.document_id

        logger.info(f"Starting processing for {document_id} ({context.filename})")

        try:
            # Stage 1: Preprocessing
            preprocessed = self._preprocess(context)
            logger.info(f"Preprocessing complete: {preprocessed.extraction_method}, scanned={preprocessed.is_scanned}")

            # Stage 2: OCR if scanned
            if preprocessed.is_scanned:
                logger.info("Document appears scanned, running OCR")
                ocr_result = self.ocr_client.extract(context.raw_content, context.mime_type)
                document_text = ocr_result.text
                tables = []  # OCR doesn't return tables in this implementation
            else:
                document_text = preprocessed.text
                tables = preprocessed.tables

            # Stage 3: LLM Extraction
            extraction_result = self.extractor.extract(document_text, tables)
            invoice = extraction_result.invoice

            logger.info(f"Extraction complete: {invoice.invoice_number}, confidence={invoice.confidence_score}")

            # Stage 4: Validation
            validation_result = self.validator.validate(invoice)

            if validation_result.is_valid and invoice.confidence_score >= self.confidence_threshold:
                # High confidence + valid → deliver directly
                logger.info("Validation passed, delivering")
                delivery_results = self.delivery_router.deliver_all(invoice)

                return PipelineResult(
                    document_id=document_id,
                    success=True,
                    invoice=invoice,
                    delivery_results=delivery_results,
                    processing_time_ms=int((datetime.now() - start_time).total_seconds() * 1000)
                )

            elif invoice.confidence_score >= self.auto_review_threshold:
                # Medium confidence or validation warnings → human review
                logger.info("Routing to human review")
                review_item = self._create_review_item(context, invoice, validation_result)

                return PipelineResult(
                    document_id=document_id,
                    success=False,  # Not fully automated
                    invoice=invoice,
                    validation_errors=validation_result.errors,
                    review_item=review_item,
                    processing_time_ms=int((datetime.now() - start_time).total_seconds() * 1000)
                )

            else:
                # Low confidence → human review required
                logger.warning(f"Low confidence ({invoice.confidence_score}), requiring human review")
                review_item = self._create_review_item(context, invoice, validation_result)

                return PipelineResult(
                    document_id=document_id,
                    success=False,
                    invoice=invoice,
                    validation_errors=validation_result.errors,
                    review_item=review_item,
                    error=f"Confidence {invoice.confidence_score:.2f} below threshold {self.auto_review_threshold}",
                    processing_time_ms=int((datetime.now() - start_time).total_seconds() * 1000)
                )

        except Exception as e:
            logger.error(f"Pipeline failed for {document_id}: {e}", exc_info=True)
            return PipelineResult(
                document_id=document_id,
                success=False,
                error=str(e),
                processing_time_ms=int((datetime.now() - start_time).total_seconds() * 1000)
            )

    def _preprocess(self, context: ProcessingContext) -> PDFExtractionResult:
        """Extract text and tables from document."""
        if context.mime_type == 'application/pdf':
            return self.pdf_extractor.extract(context.raw_content)
        elif context.mime_type.startswith('image/'):
            # For images, we'll use OCR directly
            return PDFExtractionResult(
                text='',
                tables=[],
                page_count=1,
                extraction_method='image_direct',
                is_scanned=True,
                metadata={}
            )
        elif context.mime_type == 'text/plain':
            return PDFExtractionResult(
                text=context.raw_content.decode('utf-8', errors='ignore'),
                tables=[],
                page_count=1,
                extraction_method='text_direct',
                is_scanned=False,
                metadata={}
            )
        else:
            raise ValueError(f"Unsupported MIME type: {context.mime_type}")

    def _create_review_item(
        self,
        context: ProcessingContext,
        invoice: Invoice,
        validation_result
    ) -> ReviewItem:
        """Create a review queue item."""
        from code.extraction.schemas import ReviewItem
        import json

        # Determine priority
        priority = 'medium'
        if invoice.total_amount and float(invoice.total_amount) > 10000:
            priority = 'high'
        if invoice.confidence_score < 0.7:
            priority = 'critical'

        return ReviewItem(
            review_id=f"rev_{uuid.uuid4().hex[:12]}",
            document_id=context.document_id,
            invoice=invoice,
            errors=validation_result.errors,
            priority=priority,
            created_at=datetime.now(timezone.utc).isoformat(),
            status='pending'
        )

    def process_batch(self, contexts: List[ProcessingContext]) -> List[PipelineResult]:
        """Process multiple documents."""
        results = []
        for context in contexts:
            result = self.process(context)
            results.append(result)

        # Summary
        successful = sum(1 for r in results if r.success)
        review = sum(1 for r in results if r.review_item)
        failed = sum(1 for r in results if not r.success and not r.review_item)

        logger.info(f"Batch complete: {successful} delivered, {review} review, {failed} failed")

        return results


def create_processor_from_config(config: dict) -> DocumentProcessor:
    """Factory function to create processor from config dict."""
    extraction_config = ExtractionConfig(
        primary_model=config.get('primary_model', 'claude-3-5-sonnet-20241022'),
        fallback_model=config.get('fallback_model', 'gpt-4o'),
        confidence_threshold=config.get('confidence_threshold', 0.85)
    )

    extractor = MultiModelExtractor(extraction_config)
    validator = ValidationPipeline()
    delivery_router = DeliveryRouter([])  # Configure targets separately

    return DocumentProcessor(
        extractor=extractor,
        validator=validator,
        delivery_router=delivery_router,
        confidence_threshold=config.get('confidence_threshold', 0.85),
        auto_review_threshold=config.get('auto_review_threshold', 0.70)
    )