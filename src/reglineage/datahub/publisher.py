"""Narrow DataHub publication boundary for approved Context Documents."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable
from uuid import uuid4

from reglineage.canonical import sha256_text
from reglineage.models.workflow import PublicationReceipt, PublicationRequest


@dataclass(frozen=True, slots=True)
class PublishedDocument:
    document_urn: str
    title: str
    text: str
    content_hash: str
    related_asset_urns: tuple[str, ...]
    custom_properties: dict[str, str]
    status: str


class IdempotencyConflictError(RuntimeError):
    """Raised when an idempotency key is reused with a different payload."""


@runtime_checkable
class DataHubPublisher(Protocol):
    def publish_context_document(
        self,
        request: PublicationRequest,
        *,
        title: str,
        text: str,
        custom_properties: dict[str, str],
    ) -> PublicationReceipt:
        ...

    def get_context_document(self, document_urn: str) -> PublishedDocument:
        ...


class InMemoryDataHubPublisher:
    """Unit-test publisher with idempotency-key conflict detection."""

    def __init__(self) -> None:
        self._documents: dict[str, PublishedDocument] = {}
        self._idempotency: dict[str, tuple[str, PublicationReceipt]] = {}

    def publish_context_document(
        self,
        request: PublicationRequest,
        *,
        title: str,
        text: str,
        custom_properties: dict[str, str],
    ) -> PublicationReceipt:
        content_hash = sha256_text(text)
        if content_hash != request.content_hash:
            raise ValueError("Publication request content hash does not match text")

        existing = self._idempotency.get(request.idempotency_key)
        if existing is not None:
            prior_hash, prior_receipt = existing
            if prior_hash != content_hash:
                raise IdempotencyConflictError(
                    "Idempotency key reused with a changed publication payload"
                )
            return PublicationReceipt(
                receipt_id=prior_receipt.receipt_id,
                request_id=request.request_id,
                analysis_id=request.analysis_id,
                analysis_version=request.analysis_version,
                document_urn=prior_receipt.document_urn,
                content_hash=prior_receipt.content_hash,
                related_asset_urns=prior_receipt.related_asset_urns,
                idempotency_key=request.idempotency_key,
                published_at=prior_receipt.published_at,
                was_duplicate=True,
                read_back_verified=True,
            )

        document = PublishedDocument(
            document_urn=request.document_urn,
            title=title,
            text=text,
            content_hash=content_hash,
            related_asset_urns=request.related_asset_urns,
            custom_properties=dict(custom_properties),
            status="PUBLISHED",
        )
        self._documents[request.document_urn] = document
        receipt = PublicationReceipt(
            receipt_id=f"receipt_{uuid4().hex[:12]}",
            request_id=request.request_id,
            analysis_id=request.analysis_id,
            analysis_version=request.analysis_version,
            document_urn=request.document_urn,
            content_hash=content_hash,
            related_asset_urns=request.related_asset_urns,
            idempotency_key=request.idempotency_key,
            published_at=request.requested_at,
            was_duplicate=False,
            read_back_verified=True,
        )
        self._idempotency[request.idempotency_key] = (content_hash, receipt)
        return receipt

    def get_context_document(self, document_urn: str) -> PublishedDocument:
        try:
            return self._documents[document_urn]
        except KeyError as exc:
            raise KeyError(f"Published document not found: {document_urn}") from exc
