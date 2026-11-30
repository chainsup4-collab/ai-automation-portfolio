"""
Core extraction logic for the Document Intelligent Processor.
Supports multiple LLM providers with fallback and caching.
"""

import os
import json
import time
import hashlib
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional, List, Dict, Any
from datetime import datetime, timezone

import anthropic
import openai
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from code.extraction.schemas import Invoice, ExtractionResult, INVOICE_JSON_SCHEMA
from code.extraction.prompts import (
    SYSTEM_PROMPT,
    EXTRACT_INVOICE_TOOL,
    build_extraction_prompt,
    get_few_shot_messages,
)
from code.pipeline.retry import LLMRateLimitError, LLMTimeoutError, LLMError

logger = logging.getLogger(__name__)


@dataclass
class ExtractionConfig:
    """Configuration for extraction behavior."""
    primary_model: str = "claude-3-5-sonnet-20241022"
    fallback_model: str = "gpt-4o"
    local_model: str = "llama-3.1-70b"
    temperature: float = 0.0
    max_tokens: int = 4000
    confidence_threshold: float = 0.85
    enable_caching: bool = True
    cache_ttl_seconds: int = 86400  # 24 hours


class BaseExtractor(ABC):
    """Abstract base class for LLM extractors."""

    def __init__(self, config: ExtractionConfig):
        self.config = config

    @abstractmethod
    def extract(self, document_text: str, tables: List = None) -> ExtractionResult:
        """Extract invoice from document text."""
        pass

    @abstractmethod
    def get_model_name(self) -> str:
        """Return model identifier."""
        pass

    def _build_cache_key(self, document_text: str, tables: List = None) -> str:
        """Generate cache key from input."""
        content = document_text + str(tables or [])
        return hashlib.sha256(content.encode()).hexdigest()[:32]

    def _calculate_confidence(self, field_confidences: Dict[str, float]) -> float:
        """Calculate weighted aggregate confidence."""
        if not field_confidences:
            return 0.0

        # Weight critical fields higher
        critical_fields = {
            'invoice_number': 1.5,
            'invoice_date': 1.5,
            'vendor.name': 1.5,
            'total_amount': 1.5,
            'currency': 1.5,
            'line_items': 1.5,
        }

        total_weight = 0
        weighted_sum = 0

        for field, conf in field_confidences.items():
            weight = critical_fields.get(field, 1.0)
            weighted_sum += conf * weight
            total_weight += weight

        return round(weighted_sum / total_weight, 3) if total_weight > 0 else 0.0


class AnthropicExtractor(BaseExtractor):
    """Anthropic Claude extractor with tool use for structured output."""

    def __init__(self, config: ExtractionConfig, api_key: str = None):
        super().__init__(config)
        self.client = anthropic.Anthropic(api_key=api_key or os.getenv("ANTHROPIC_API_KEY"))
        self._cache = {}

    def get_model_name(self) -> str:
        return self.config.primary_model

    @retry(
        wait=wait_exponential(multiplier=1, min=2, max=30),
        stop=stop_after_attempt(3),
        retry=retry_if_exception_type((LLMRateLimitError, LLMTimeoutError, anthropic.APIError)),
        reraise=True
    )
    def extract(self, document_text: str, tables: List = None) -> ExtractionResult:
        start_time = time.time()

        # Check cache
        cache_key = self._build_cache_key(document_text, tables)
        if self.config.enable_caching and cache_key in self._cache:
            logger.info(f"Cache hit for {cache_key[:8]}")
            cached = self._cache[cache_key]
            cached.processing_time_ms = int((time.time() - start_time) * 1000)
            return cached

        # Build messages with few-shot examples for prompt caching
        messages = get_few_shot_messages()
        messages.append({
            "role": "user",
            "content": build_extraction_prompt(document_text, tables)
        })

        try:
            response = self.client.messages.create(
                model=self.config.primary_model,
                system=SYSTEM_PROMPT,
                messages=messages,
                tools=[EXTRACT_INVOICE_TOOL],
                tool_choice={"type": "tool", "name": "extract_invoice"},
                max_tokens=self.config.max_tokens,
                temperature=self.config.temperature,
            )

            # Parse tool use result
            tool_use = next(
                (block for block in response.content if block.type == "tool_use"),
                None
            )

            if not tool_use:
                raise LLMError("No tool use in response")

            # Validate and create invoice
            invoice_data = tool_use.input
            invoice_data["model_used"] = self.config.primary_model
            invoice_data["extraction_timestamp"] = datetime.now(timezone.utc).isoformat()

            invoice = Invoice(**invoice_data)

            # Calculate processing time
            processing_time_ms = int((time.time() - start_time) * 1000)

            result = ExtractionResult(
                invoice=invoice,
                raw_response={"usage": response.usage.model_dump() if response.usage else {}},
                processing_time_ms=processing_time_ms
            )

            # Cache result
            if self.config.enable_caching:
                self._cache[cache_key] = result

            logger.info(
                f"Extraction successful: {invoice.invoice_number} "
                f"(confidence: {invoice.confidence_score}, time: {processing_time_ms}ms)"
            )

            return result

        except anthropic.RateLimitError as e:
            raise LLMRateLimitError(f"Anthropic rate limit: {e}") from e
        except anthropic.APITimeoutError as e:
            raise LLMTimeoutError(f"Anthropic timeout: {e}") from e
        except anthropic.APIError as e:
            raise LLMError(f"Anthropic API error: {e}") from e
        except Exception as e:
            logger.error(f"Extraction failed: {e}")
            raise LLMError(f"Extraction failed: {e}") from e


class OpenAIExtractor(BaseExtractor):
    """OpenAI GPT extractor with JSON mode / structured output."""

    def __init__(self, config: ExtractionConfig, api_key: str = None):
        super().__init__(config)
        self.client = openai.OpenAI(api_key=api_key or os.getenv("OPENAI_API_KEY"))
        self._cache = {}

    def get_model_name(self) -> str:
        return self.config.fallback_model

    @retry(
        wait=wait_exponential(multiplier=1, min=2, max=30),
        stop=stop_after_attempt(3),
        retry=retry_if_exception_type((LLMRateLimitError, LLMTimeoutError, openai.APIError)),
        reraise=True
    )
    def extract(self, document_text: str, tables: List = None) -> ExtractionResult:
        start_time = time.time()

        cache_key = self._build_cache_key(document_text, tables)
        if self.config.enable_caching and cache_key in self._cache:
            logger.info(f"OpenAI cache hit for {cache_key[:8]}")
            cached = self._cache[cache_key]
            cached.processing_time_ms = int((time.time() - start_time) * 1000)
            return cached

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            *get_few_shot_messages(),
            {"role": "user", "content": build_extraction_prompt(document_text, tables)}
        ]

        try:
            # Use JSON Schema for structured output
            response = self.client.beta.chat.completions.parse(
                model=self.config.fallback_model,
                messages=messages,
                response_format=Invoice,
                max_tokens=self.config.max_tokens,
                temperature=self.config.temperature,
            )

            invoice = response.choices[0].message.parsed
            invoice.model_used = self.config.fallback_model
            invoice.extraction_timestamp = datetime.now(timezone.utc).isoformat()

            processing_time_ms = int((time.time() - start_time) * 1000)

            result = ExtractionResult(
                invoice=invoice,
                raw_response={"usage": response.usage.model_dump() if response.usage else {}},
                processing_time_ms=processing_time_ms
            )

            if self.config.enable_caching:
                self._cache[cache_key] = result

            return result

        except openai.RateLimitError as e:
            raise LLMRateLimitError(f"OpenAI rate limit: {e}") from e
        except openai.APITimeoutError as e:
            raise LLMTimeoutError(f"OpenAI timeout: {e}") from e
        except openai.APIError as e:
            raise LLMError(f"OpenAI API error: {e}") from e


class MultiModelExtractor:
    """
    Orchestrates multiple extractors with automatic fallback.
    Primary → Fallback → Local
    """

    def __init__(self, config: ExtractionConfig = None):
        self.config = config or ExtractionConfig()
        self.extractors = [
            AnthropicExtractor(self.config),
            OpenAIExtractor(self.config),
            # LocalExtractor(self.config),  # Would be implemented for self-hosted
        ]

    def extract(self, document_text: str, tables: List = None) -> ExtractionResult:
        """
        Try extractors in order until one succeeds with sufficient confidence.
        """
        last_error = None

        for i, extractor in enumerate(self.extractors):
            try:
                logger.info(f"Attempting extraction with {extractor.get_model_name()} (attempt {i+1})")
                result = extractor.extract(document_text, tables)

                # Check confidence threshold
                if result.invoice.confidence_score >= self.config.confidence_threshold:
                    return result

                logger.warning(
                    f"Low confidence ({result.invoice.confidence_score}) from {extractor.get_model_name()}, "
                    f"trying next extractor"
                )

                # If this is the last extractor, return anyway
                if i == len(self.extractors) - 1:
                    return result

            except (LLMRateLimitError, LLMTimeoutError, LLMError) as e:
                last_error = e
                logger.warning(f"{extractor.get_model_name()} failed: {e}")
                continue

        # All extractors failed
        raise LLMError(f"All extractors failed. Last error: {last_error}")

    def extract_with_fallback(self, document_text: str, tables: List = None) -> ExtractionResult:
        """
        Alias for extract() - explicit fallback behavior.
        """
        return self.extract(document_text, tables)