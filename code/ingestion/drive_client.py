"""
PDF text and table extraction using pdfplumber and PyMuPDF.
Handles both digital and scanned PDFs.
"""

import io
import logging
from typing import List
from dataclasses import dataclass

import pdfplumber
import fitz  # PyMuPDF

logger = logging.getLogger(__name__)


@dataclass
class ExtractionResult:
    """Result of PDF extraction."""
    text: str
    tables: List[List[List[str]]]
    page_count: int
    extraction_method: str
    is_scanned: bool
    metadata: dict


class PDFExtractor:
    """
    Extract text and tables from PDFs.
    Tries pdfplumber first (better for tables), falls back to PyMuPDF.
    """

    def __init__(
        self,
        min_chars_per_page: int = 100,
        dpi: int = 300
    ):
        self.min_chars_per_page = min_chars_per_page
        self.dpi = dpi

    def extract(self, pdf_content: bytes) -> ExtractionResult:
        """Extract text and tables from PDF bytes."""
        try:
            return self._pdfplumber_extract(pdf_content)
        except Exception as e:
            logger.warning(f"pdfplumber failed, trying PyMuPDF: {e}")
            return self._pymupdf_extract(pdf_content)

    def _pdfplumber_extract(self, pdf_content: bytes) -> ExtractionResult:
        """Extract using pdfplumber."""
        tables = []
        all_text = []
        is_scanned = False

        with pdfplumber.open(io.BytesIO(pdf_content)) as pdf:
            page_count = len(pdf.pages)

            for page in pdf.pages:
                # Extract text
                text = page.extract_text()
                if text:
                    all_text.append(text)

                # Check if page has very little text (might be scanned)
                if text and len(text.strip()) < self.min_chars_per_page:
                    is_scanned = True

                # Extract tables
                page_tables = page.extract_tables()
                if page_tables:
                    for table in page_tables:
                        # Clean table - replace None with empty string
                        cleaned = [[cell or '' for cell in row] for row in table]
                        tables.append(cleaned)

        return ExtractionResult(
            return ExtractionResult(
            text='\n\n'.join(all_text),
            tables=tables,
            page_count=page_count,
            extraction_method='pdfplumber',
            is_scanned=is_scanned,
            metadata={}
        )

    def _pymupdf_extract(self, pdf_content: bytes) -> ExtractionResult:
        """Extract using PyMuPDF (fitz)."""
        text_parts = []
        tables = []
        is_scanned = False

        doc = fitz.open(stream=pdf_content, filetype='pdf')
        page_count = len(doc)

        for page_num in range(page_count):
            page = doc[page_num]

            # Extract text
            text = page.get_text()
            if text:
                text_parts.append(text)

            # Check if scanned
            if len(text.strip()) < self.min_chars_per_page:
                is_scanned = True

            # Extract tables
            tabs = page.find_tables()
            for table in tabs:
                tables.append(table.extract())

        doc.close()

        return ExtractionResult(
            text='\n\n'.join(text_parts),
            tables=tables,
            page_count=page_count,
            extraction_method='pymupdf',
            is_scanned=is_scanned,
            metadata={}
        )