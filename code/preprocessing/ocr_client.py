"""
OCR client for scanned documents and images.
Supports Tesseract (local) and Azure Document Intelligence (cloud).
"""

import os
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import List, Optional
from pathlib import Path

import pytesseract
from PIL import Image
import pdf2image

logger = logging.getLogger(__name__)


@dataclass
class OCRResult:
    """Result of OCR processing."""
    text: str
    confidence: float
    language: str
    pages: int
    engine: str


class OCREngine(ABC):
    """Abstract base class for OCR engines."""

    @abstractmethod
    def extract(self, file_content: bytes, mime_type: str) -> OCRResult:
        """Extract text from image or PDF."""
        pass

    @abstractmethod
    def get_name(self) -> str:
        """Return engine name."""
        pass


class TesseractEngine(OCREngine):
    """Local Tesseract OCR engine (free, open-source)."""

    def __init__(self, lang: str = 'eng', config: str = '--psm 6'):
        self.lang = lang
        self.config = config

    def get_name(self) -> str:
        return 'tesseract'

    def extract(self, file_content: bytes, mime_type: str) -> OCRResult:
        """Extract text using Tesseract."""
        import tempfile

        text_parts = []
        confidences = []
        pages = 0

        with tempfile.NamedTemporaryFile(suffix='.pdf' if mime_type == 'application/pdf' else '.png', delete=False) as tmp:
            tmp.write(file_content)
            tmp_path = tmp.name

        try:
            if mime_type == 'application/pdf':
                # Convert PDF to images
                images = pdf2image.convert_from_path(tmp_path, dpi=300)
                pages = len(images)

                for img in images:
                    # Get text with confidence
                    data = pytesseract.image_to_data(
                        img,
                        lang=self.lang,
                        config=self.config,
                        output_type=pytesseract.Output.DICT
                    )

                    page_text = ' '.join([w for w in data['text'] if w.strip()])
                    text_parts.append(page_text)

                    # Average confidence
                    confs = [c for c in data['conf'] if c > 0]
                    if confs:
                        confidences.append(sum(confs) / len(confs))

            else:
                # Single image
                img = Image.open(tmp_path)
                pages = 1

                data = pytesseract.image_to_data(
                    img,
                    lang=self.lang,
                    config=self.config,
                    output_type=pytesseract.Output.DICT
                )

                text_parts.append(' '.join([w for w in data['text'] if w.strip()]))
                confs = [c for c in data['conf'] if c > 0]
                if confs:
                    confidences.append(sum(confs) / len(confs))

        finally:
            os.unlink(tmp_path)

        full_text = '\n\n'.join(text_parts)
        avg_confidence = sum(confidences) / len(confidences) / 100.0 if confidences else 0.0

        return OCRResult(
            text=full_text,
            confidence=avg_confidence,
            language=self.lang,
            pages=pages,
            engine=self.get_name()
        )


class AzureDocumentIntelligenceEngine(OCREngine):
    """Azure Document Intelligence (formerly Form Recognizer) for invoices."""

    def __init__(
        self,
        endpoint: str = None,
        api_key: str = None,
        model_id: str = 'prebuilt-invoice'
    ):
        self.endpoint = endpoint or os.getenv('AZURE_DOC_INTEL_ENDPOINT')
        self.api_key = api_key or os.getenv('AZURE_DOC_INTEL_KEY')
        self.model_id = model_id
        self._client = None

        if not self.endpoint or not self.api_key:
            raise ValueError("Azure Document Intelligence credentials required")

    def get_name(self) -> str:
        return f'azure-doc-intel-{self.model_id}'

    def _get_client(self):
        """Lazy initialize Azure client."""
        if self._client is None:
            from azure.core.credentials import AzureKeyCredential
            from azure.ai.documentintelligence import DocumentIntelligenceClient

            self._client = DocumentIntelligenceClient(
                endpoint=self.endpoint,
                credential=AzureKeyCredential(self.api_key)
            )
        return self._client

    def extract(self, file_content: bytes, mime_type: str) -> OCRResult:
        """Extract text and structured data using Azure Document Intelligence."""
        client = self._get_client()

        poller = client.begin_analyze_document(
            model_id=self.model_id,
            body=file_content,
            content_type=mime_type
        )

        result = poller.result()

        # Extract full text
        text_parts = []
        for page in result.pages:
            for line in page.lines:
                text_parts.append(line.content)

        # Also get structured invoice fields if available
        invoice_data = {}
        if result.documents:
            doc = result.documents[0]
            invoice_data = {k: v.value for k, v in doc.fields.items()} if doc.fields else {}

        full_text = '\n'.join(text_parts)

        # Calculate average confidence
        confidences = []
        for page in result.pages:
            for line in page.lines:
                if line.confidence:
                    confidences.append(line.confidence)

        avg_confidence = sum(confidences) / len(confidences) if confidences else 0.0

        return OCRResult(
            text=full_text,
            confidence=avg_confidence,
            language='auto',
            pages=len(result.pages) if result.pages else 1,
            engine=self.get_name()
        )


class OCRClient:
    """
    High-level OCR client with automatic engine selection.
    """

    def __init__(
        self,
        prefer_azure: bool = True,
        tesseract_lang: str = 'eng'
    ):
        self.engines: List[OCREngine] = []

        # Add Azure if configured
        if prefer_azure:
            try:
                self.engines.append(AzureDocumentIntelligenceEngine())
                logger.info("Azure Document Intelligence engine initialized")
            except ValueError as e:
                logger.warning(f"Azure DI not configured: {e}")

        # Always add Tesseract as fallback
        try:
            self.engines.append(TesseractEngine(lang=tesseract_lang))
            logger.info("Tesseract engine initialized")
        except Exception as e:
            logger.error(f"Failed to initialize Tesseract: {e}")

        if not self.engines:
            raise RuntimeError("No OCR engines available")

    def extract(self, file_content: bytes, mime_type: str) -> OCRResult:
        """
        Try engines in order until one succeeds.
        """
        last_error = None

        for engine in self.engines:
            try:
                logger.info(f"Attempting OCR with {engine.get_name()}")
                result = engine.extract(file_content, mime_type)

                if result.text.strip():
                    logger.info(f"OCR successful with {engine.get_name()}: {len(result.text)} chars, confidence {result.confidence:.2f}")
                    return result
                else:
                    logger.warning(f"Engine {engine.get_name()} returned empty text")

            except Exception as e:
                last_error = e
                logger.warning(f"Engine {engine.get_name()} failed: {e}")
                continue

        raise RuntimeError(f"All OCR engines failed. Last error: {last_error}")

    def extract_invoice_fields(self, file_content: bytes, mime_type: str) -> dict:
        """
        Extract structured invoice fields (Azure DI only).
        """
        for engine in self.engines:
            if isinstance(engine, AzureDocumentIntelligenceEngine):
                client = engine._get_client()
                poller = client.begin_analyze_document(
                    model_id=engine.model_id,
                    body=file_content,
                    content_type=mime_type
                )
                result = poller.result()

                if result.documents:
                    doc = result.documents[0]
                    return {k: v.value for k, v in doc.fields.items()} if doc.fields else {}

        return {}