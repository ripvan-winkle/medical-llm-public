"""Expose the least-privilege Vision knowledge query and receipt routes."""

from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import FastAPI, Path as PathParam, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.services.vision_knowledge_security import authorize, digest
from app.services.vision_pilot_receipt import failure

PREFIX = "/api/v1/vision-knowledge"
MAX_BODY_BYTES = 4096
Label = Literal["E1", "E2", "E3", "E4", "E5"]


class Submit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation_id: UUID
    question: str = Field(strict=True, min_length=2, max_length=600)
    parent_operation_id: UUID | None = None
    labels: list[Label] = Field(default_factory=list, max_length=5)

    @field_validator("labels")
    @classmethod
    def unique_labels(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("duplicate label")
        return value


async def signed_body(request: Request, limit: int) -> bytes:
    body = bytearray()
    async for part in request.stream():
        if len(body) + len(part) > limit:
            raise failure(413, "REQUEST_TOO_LARGE")
        body.extend(part)
    return bytes(body)


def create_vision_knowledge_app(service, keyring: Path, *, trust_invites: bool = False) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)

    @app.post(PREFIX + "/queries")
    async def query(request: Request):
        raw = await signed_body(request, MAX_BODY_BYTES)
        identity = authorize(request, keyring, raw, trust_invites=trust_invites)
        try:
            payload = Submit.model_validate_json(raw)
        except ValidationError:
            raise failure(422, "INVALID_QUERY") from None

        def reauthorize():
            return authorize(request, keyring, raw, trust_invites=trust_invites)

        return await service.submit(str(payload.operation_id), identity, digest(raw),
                                    payload.model_dump(mode="json"), reauthorize)

    @app.get(PREFIX + "/operations/{operation_id}")
    async def read_operation(operation_id: UUID, request: Request):
        identity = authorize(request, keyring, await signed_body(request, 0), trust_invites=trust_invites)
        return service.read(str(operation_id), identity)

    @app.get(PREFIX + "/operations/{operation_id}/citations/{citation_id}")
    async def read_citation(operation_id: UUID, citation_id: Annotated[str, PathParam(pattern=r"^[0-9a-f]{64}$")],
                            request: Request):
        identity = authorize(request, keyring, await signed_body(request, 0), trust_invites=trust_invites)
        return service.read(str(operation_id), identity, citation=citation_id)

    return app
