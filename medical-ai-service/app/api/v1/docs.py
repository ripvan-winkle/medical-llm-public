from fastapi import APIRouter, Depends, UploadFile, File, Form, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.api.protected_boundary import require_local_ingestion
from app.db.models import Document, User
from app.schemas.document import (
    AddDocumentRequest,
    BulkDeleteResponse,
    DocumentBulkDeleteRequest,
    DocumentCreateResponse,
    DocumentListItem,
    DocumentListResponse,
    DocumentRead,
    UpdateDocumentVisibilityRequest,
)
from app.services.document_service import (
    DocumentDeleteError,
    EvidenceInUseError,
    create_indexed_document_from_chunks,
    delete_document,
    delete_documents,
    get_visible_document,
    list_visible_documents_page,
    update_document_visibility,
)
from app.services.workspace_service import get_owned_workspace_for_upload, member_workspace_collection
from app.services.paper_structure_service import (
    PaperPage,
    split_paper_pages,
    split_structured_text,
    validate_pdf_text_layer,
)
import io
import hashlib
import logging
from pypdf import PdfReader

router = APIRouter()
logger = logging.getLogger(__name__)

PDF_CONTENT_TYPE = "application/pdf"


@router.get("/document-operations/{operation_id}")
def get_document_operation_status(operation_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.services.document_operation_service import document_operation_status
    return document_operation_status(db, current_user, operation_id)


def extract_pdf_pages(content: bytes) -> list[PaperPage]:
    """Extract text while preserving one-based PDF page boundaries."""
    pdf_reader = PdfReader(io.BytesIO(content))
    return [
        PaperPage(page_number, page.extract_text() or "")
        for page_number, page in enumerate(pdf_reader.pages, start=1)
    ]


@router.post("/add-text", response_model=DocumentCreateResponse, dependencies=[Depends(require_local_ingestion)])
def add_text_document(
    request: AddDocumentRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """添加文本文档"""
    indexing = False
    try:
        chunks = split_structured_text(request.content)
        collection = get_owned_workspace_for_upload(db, current_user, request.workspace_key).collection
        indexing = True
        if request.operation_id:
            from app.services.document_operation_service import ingest_document_once
            document, chunk_rows = ingest_document_once(db, current_user, operation_id=request.operation_id,
                collection=collection, chunks=chunks, source_type="text", filename=None, metadata=request.metadata,
                visibility=request.visibility, source_hash=hashlib.sha256(request.content.encode()).hexdigest())
        else:
            document, chunk_rows = create_indexed_document_from_chunks(
            db=db,
            user_id=current_user.id,
            team_value=current_user.team_value,
            chunks=chunks,
            source_type="text",
            filename=None,
            metadata=request.metadata,
            visibility=request.visibility,
                collection=collection,
            )
        return {"document": document, "chunks": chunk_rows, "message": "文档添加成功"}
    except HTTPException:
        raise
    except ValueError as e:
        if indexing:
            logger.error("document indexing failed (%s)", type(e).__name__)
            raise HTTPException(status_code=500, detail="文档处理失败，请稍后重试。") from e
        raise HTTPException(status_code=400, detail=str(e))
    except LookupError as e:
        if indexing:
            logger.error("document indexing failed (%s)", type(e).__name__)
            raise HTTPException(status_code=500, detail="文档处理失败，请稍后重试。") from e
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error("document indexing failed (%s)", type(e).__name__)
        raise HTTPException(status_code=500, detail="文档处理失败，请稍后重试。") from e


@router.post("/upload-pdf", response_model=DocumentCreateResponse, dependencies=[Depends(require_local_ingestion)])
async def upload_pdf_document(
    file: UploadFile = File(...),
    visibility: str = Form(default="private"),
    workspace_key: str | None = Form(default=None, max_length=128),
    operation_id: str | None = Form(default=None, min_length=1, max_length=64),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """上传PDF文档"""
    filename = file.filename or ""
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="只支持PDF文件")
    
    indexing = False
    try:
        content = await file.read()
        pages = extract_pdf_pages(content)
        if not any(page.text.strip() for page in pages):
            raise ValueError("PDF 没有可提取的文本层，当前不支持 OCR")
        validate_pdf_text_layer(pages, filename=filename)
        chunks = split_paper_pages(pages)
        collection = get_owned_workspace_for_upload(db, current_user, (workspace_key or "").strip()).collection
        indexing = True
        metadata = {"filename": filename, "content_type": file.content_type or PDF_CONTENT_TYPE, "size": len(content)}
        if operation_id:
            from app.services.document_operation_service import ingest_document_once
            document, chunk_rows = ingest_document_once(db, current_user, operation_id=operation_id,
                collection=collection, chunks=chunks, source_type="pdf", filename=filename, metadata=metadata,
                visibility=visibility, source_hash=hashlib.sha256(content).hexdigest())
        else:
            document, chunk_rows = create_indexed_document_from_chunks(
            db=db,
            user_id=current_user.id,
            team_value=current_user.team_value,
            chunks=chunks,
            source_type="pdf",
            filename=filename,
            metadata=metadata,
            visibility=visibility,
                collection=collection,
            )

        return {
            "document": document,
            "chunks": chunk_rows,
            "message": f"PDF上传成功，共分成{len(chunks)}个块",
        }
    
    except HTTPException:
        raise
    except ValueError as e:
        if indexing:
            logger.error("pdf indexing failed (%s)", type(e).__name__)
            raise HTTPException(status_code=500, detail="PDF 处理失败，请稍后重试。") from e
        raise HTTPException(status_code=400, detail=str(e))
    except LookupError as e:
        if indexing:
            logger.error("pdf indexing failed (%s)", type(e).__name__)
            raise HTTPException(status_code=500, detail="PDF 处理失败，请稍后重试。") from e
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error("pdf indexing failed (%s)", type(e).__name__)
        raise HTTPException(status_code=500, detail="PDF 处理失败，请稍后重试。") from e


@router.get("/documents", response_model=DocumentListResponse)
def get_documents(
    visibility: str | None = Query(default=None),
    scope: str | None = Query(default=None),
    collection: str | None = Query(default=None, max_length=128),
    workspace_key: str | None = Query(default=None, min_length=1, max_length=128),
    cursor: str | None = Query(default=None, max_length=256),
    limit: int = Query(default=25, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if workspace_key is not None:
        if collection is not None:
            raise HTTPException(status_code=422, detail="Choose either a workspace or a collection")
        try:
            collection = member_workspace_collection(db, current_user, workspace_key.strip())
        except (PermissionError, ValueError) as exc:
            raise HTTPException(status_code=404, detail="Workspace not found") from exc
    try:
        documents, next_cursor, has_more = list_visible_documents_page(
            db,
            current_user,
            visibility_filter=visibility,
            scope=scope,
            collection=(collection or "").strip() or None,
            cursor=cursor,
            limit=limit,
        )
        return {"items": [_document_list_item(document) for document in documents], "next_cursor": next_cursor, "has_more": has_more}
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


def _document_list_item(document: Document) -> DocumentListItem:
    return DocumentListItem(
        id=document.id,
        user_id=document.user_id,
        owner_user_id=document.owner_user_id,
        visibility=document.visibility,
        team_value=document.team_value,
        collection=document.collection,
        filename=document.filename,
        source_type=document.source_type,
        status="mutation_blocked" if document.evidence_mutating else document.status,
        chunk_count=document.chunk_count,
        created_at=document.created_at,
    )


@router.get("/documents/{document_id}", response_model=DocumentRead)
def get_document(
    document_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return get_visible_document(db, current_user, document_id)


@router.patch("/documents/{document_id}/visibility", response_model=DocumentRead)
def patch_document_visibility(
    document_id: int,
    request: UpdateDocumentVisibilityRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return update_document_visibility(db, current_user, document_id, request.visibility)
    except EvidenceInUseError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/documents/bulk-delete", response_model=BulkDeleteResponse)
def bulk_delete_documents_endpoint(
    request: DocumentBulkDeleteRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return delete_documents(
        db,
        current_user,
        request.document_ids,
    )


@router.delete("/documents/{document_id}", status_code=204)
def delete_document_endpoint(
    document_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        delete_document(db, current_user, document_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except EvidenceInUseError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except DocumentDeleteError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return Response(status_code=204)
