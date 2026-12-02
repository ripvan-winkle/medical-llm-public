from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status, Query
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.db.models import User
from app.db.models.paper import PaperFragment, PaperMethodAnalysis
from app.core.config import settings
from app.schemas.paper import PaperFocusDirectionUpdate, PaperFollowUpCreate, PaperFollowUpRead, PaperFragmentDraftRead, PaperFragmentRead, PaperListResponse, PaperMethodAnalysisRead, PaperMethodProfileOverrideUpdate, PaperMethodTranslationRead, PaperMethodTranslationRequest, PaperNoteCreate, PaperNoteRead, PaperNoteUpdate, PaperPreReadRequest, PaperRead, PaperReadingMemoryRead, PaperReadingMemoryUpdate, PaperStatistics, PaperUserStatusUpdate
from app.services.paper_fragment_service import ensure_recommended_fragments, fragment_read_payload, generate_fragment_draft
from app.services.paper_method_service import method_analysis_payload, schedule_method_analysis, start_method_analysis
from app.services.paper_method_translation_service import list_method_translations, request_method_translation, schedule_method_translation
from app.services.paper_reading_memory_service import get_reading_memory, reading_memory_payload, update_reading_memory
from app.services.paper_follow_up_service import create_paper_follow_up
from app.services.paper_service import create_owned_paper_note, create_uploaded_paper, delete_owned_paper, delete_owned_paper_note, get_owned_paper, get_paper_statistics, list_owned_paper_notes, list_owned_papers, paper_read_payload, paper_list_payload, request_owned_paper_pre_read, retry_owned_paper_parse, schedule_parse, update_owned_paper_focus_direction, update_owned_paper_method_profile_override, update_owned_paper_note, update_owned_paper_user_status

router = APIRouter(prefix="/papers")


@router.get("", response_model=PaperListResponse)
def list_papers(
    status_filter: str | None = Query(default=None, pattern="^(pre_read_done|worth_reading|pre_read)?$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=10),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    papers, total = list_owned_papers(db, current_user.id, status_filter=status_filter, page=page, page_size=page_size)
    return {"items": [paper_list_payload(paper) for paper in papers], "total": total}


@router.get("/statistics", response_model=PaperStatistics)
def paper_statistics(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return get_paper_statistics(db, current_user.id)


@router.get("/{paper_id}", response_model=PaperRead)
def get_paper(
    paper_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    paper = get_owned_paper(db, current_user.id, paper_id)
    if paper is None:
        raise HTTPException(status_code=404, detail="论文不存在")
    return paper_read_payload(paper)


@router.post("/upload", response_model=PaperRead, status_code=status.HTTP_201_CREATED)
async def upload_paper(
    file: UploadFile = File(...),
    focus_direction: str | None = Form(default=None, max_length=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    filename = file.filename or ""
    if not filename.lower().endswith(".pdf") or file.content_type not in {None, "application/pdf"}:
        raise HTTPException(status_code=400, detail="只支持 PDF 文件")
    content = await file.read()
    try:
        paper = create_uploaded_paper(db, current_user.id, filename, content, focus_direction)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    schedule_parse(paper.id)
    return paper


@router.post("/{paper_id}/retry-parse", response_model=PaperRead)
def retry_parse(
    paper_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        paper = retry_owned_paper_parse(db, current_user.id, paper_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if paper is None:
        raise HTTPException(status_code=404, detail="论文不存在")
    return paper


@router.post("/{paper_id}/pre-read", response_model=PaperRead)
def pre_read_paper(paper_id: int, request: PaperPreReadRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        paper = request_owned_paper_pre_read(db, current_user.id, paper_id, force=request.force)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if paper is None:
        raise HTTPException(status_code=404, detail="论文不存在")
    return paper


@router.patch("/{paper_id}/focus-direction", response_model=PaperRead)
def update_focus_direction(paper_id: int, request: PaperFocusDirectionUpdate, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    paper = update_owned_paper_focus_direction(db, current_user.id, paper_id, request.focus_direction)
    if paper is None:
        raise HTTPException(status_code=404, detail="论文不存在")
    return paper


@router.patch("/{paper_id}/method-profile-override", response_model=PaperRead)
def update_method_profile_override(paper_id: int, request: PaperMethodProfileOverrideUpdate, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    paper = update_owned_paper_method_profile_override(db, current_user.id, paper_id, request.profile_id, request.reason)
    if paper is None:
        raise HTTPException(status_code=404, detail="论文不存在")
    return paper_read_payload(paper)


@router.get("/{paper_id}/reading-memory", response_model=PaperReadingMemoryRead)
def get_paper_reading_memory(paper_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        return reading_memory_payload(get_reading_memory(db, current_user.id, paper_id))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put("/{paper_id}/reading-memory", response_model=PaperReadingMemoryRead)
def put_paper_reading_memory(paper_id: int, request: PaperReadingMemoryUpdate, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        return reading_memory_payload(update_reading_memory(db, current_user.id, paper_id, route=request.route, anchor=request.anchor, fragment_id=request.fragment_id))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{paper_id}/follow-ups", response_model=PaperFollowUpRead)
def create_follow_up(paper_id: int, request: PaperFollowUpCreate, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        return create_paper_follow_up(db, current_user.id, paper_id, question=request.question, fragment_id=request.evidence_ref.id if request.evidence_ref.kind == "fragment" else None, method_analysis_id=request.evidence_ref.id if request.evidence_ref.kind == "method_analysis" else None)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.patch("/{paper_id}/status", response_model=PaperRead)
def update_user_status(paper_id: int, request: PaperUserStatusUpdate, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    paper = update_owned_paper_user_status(db, current_user.id, paper_id, request.user_status)
    if paper is None:
        raise HTTPException(status_code=404, detail="论文不存在")
    return paper


@router.post("/{paper_id}/method-analyses", response_model=PaperMethodAnalysisRead)
def start_method_analysis_endpoint(paper_id: int, retry: bool = Query(default=False), current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    paper = get_owned_paper(db, current_user.id, paper_id)
    if paper is None:
        raise HTTPException(status_code=404, detail="论文不存在")
    if paper.parse_status != "parsed":
        raise HTTPException(status_code=409, detail="论文尚未解析完成")
    analysis, created = start_method_analysis(db, paper, retry=retry)
    if created:
        schedule_method_analysis(analysis.id)
    return method_analysis_payload(analysis)


@router.get("/{paper_id}/method-analyses/{analysis_id}", response_model=PaperMethodAnalysisRead)
def get_method_analysis(paper_id: int, analysis_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    analysis = db.scalar(select(PaperMethodAnalysis).join(PaperMethodAnalysis.paper).where(PaperMethodAnalysis.id == analysis_id, PaperMethodAnalysis.paper_id == paper_id, PaperMethodAnalysis.paper.has(user_id=current_user.id)))
    if analysis is None:
        raise HTTPException(status_code=404, detail="方法分析不存在")
    return method_analysis_payload(analysis)


@router.post("/{paper_id}/method-analyses/{analysis_id}/translations", response_model=PaperMethodTranslationRead)
def request_method_translation_endpoint(paper_id: int, analysis_id: int, request: PaperMethodTranslationRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        translation, created = request_method_translation(db, current_user.id, paper_id, analysis_id, request.source_kind, request.source_key, request.source_text)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if translation is None:
        raise HTTPException(status_code=409, detail="原文未找到，不能生成中文释义")
    if created:
        schedule_method_translation(translation.id)
    return translation


@router.get("/{paper_id}/method-analyses/{analysis_id}/translations", response_model=list[PaperMethodTranslationRead])
def list_method_translation_endpoint(paper_id: int, analysis_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    analysis = db.scalar(select(PaperMethodAnalysis).join(PaperMethodAnalysis.paper).where(PaperMethodAnalysis.id == analysis_id, PaperMethodAnalysis.paper_id == paper_id, PaperMethodAnalysis.paper.has(user_id=current_user.id)))
    if analysis is None:
        raise HTTPException(status_code=404, detail="方法分析不存在")
    return list_method_translations(db, current_user.id, paper_id, analysis_id)


@router.get("/{paper_id}/fragments/{fragment_id}", response_model=PaperFragmentRead)
def get_fragment(paper_id: int, fragment_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    fragment = db.scalar(select(PaperFragment).join(PaperFragment.paper).where(PaperFragment.id == fragment_id, PaperFragment.paper_id == paper_id, PaperFragment.paper.has(user_id=current_user.id)))
    if fragment is None:
        raise HTTPException(status_code=404, detail="片段不存在")
    return fragment_read_payload(fragment)


@router.get("/{paper_id}/fragments", response_model=list[PaperFragmentRead])
def list_fragments(paper_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    paper = get_owned_paper(db, current_user.id, paper_id)
    if paper is None:
        raise HTTPException(status_code=404, detail="论文不存在")
    ensure_recommended_fragments(db, paper)
    fragments = db.scalars(select(PaperFragment).where(PaperFragment.paper_id == paper_id).order_by(PaperFragment.id.asc())).all()
    return [fragment_read_payload(fragment) for fragment in fragments]


@router.post("/{paper_id}/fragments/{fragment_id}/draft", response_model=PaperFragmentDraftRead)
def generate_fragment_draft_endpoint(paper_id: int, fragment_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    fragment = db.scalar(select(PaperFragment).join(PaperFragment.paper).where(PaperFragment.id == fragment_id, PaperFragment.paper_id == paper_id, PaperFragment.paper.has(user_id=current_user.id)))
    if fragment is None:
        raise HTTPException(status_code=404, detail="片段不存在")
    try:
        return generate_fragment_draft(db, fragment)
    except ValueError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/{paper_id}/notes", response_model=list[PaperNoteRead])
def list_notes(paper_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    notes = list_owned_paper_notes(db, current_user.id, paper_id)
    if notes is None:
        raise HTTPException(status_code=404, detail="论文不存在")
    return notes


@router.post("/{paper_id}/notes", response_model=PaperNoteRead, status_code=status.HTTP_201_CREATED)
def create_note(paper_id: int, request: PaperNoteCreate, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        note = create_owned_paper_note(db, current_user.id, paper_id, content=request.content, fragment_id=request.fragment_id, method_analysis_id=request.method_analysis_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if note is None:
        raise HTTPException(status_code=404, detail="论文不存在")
    return note


@router.patch("/{paper_id}/notes/{note_id}", response_model=PaperNoteRead)
def update_note(paper_id: int, note_id: int, request: PaperNoteUpdate, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    note = update_owned_paper_note(db, current_user.id, paper_id, note_id, content=request.content)
    if note is None:
        raise HTTPException(status_code=404, detail="笔记不存在")
    return note


@router.delete("/{paper_id}/notes/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_note(paper_id: int, note_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not delete_owned_paper_note(db, current_user.id, paper_id, note_id):
        raise HTTPException(status_code=404, detail="笔记不存在")


@router.get("/{paper_id}/file")
def get_paper_file(paper_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    paper = get_owned_paper(db, current_user.id, paper_id)
    path = Path(settings.PAPER_STORAGE_ROOT) / paper.storage_path if paper else None
    if paper is None or path is None or not path.is_file():
        raise HTTPException(status_code=404, detail="论文不存在")
    return FileResponse(path, media_type="application/pdf", filename=paper.original_filename)


@router.delete("/{paper_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_paper(paper_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        deleted = delete_owned_paper(db, current_user.id, paper_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="论文不存在")
