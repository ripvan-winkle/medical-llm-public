from langchain_text_splitters import RecursiveCharacterTextSplitter


DEFAULT_CHUNK_SIZE = 500
DEFAULT_CHUNK_OVERLAP = 50
MEDICAL_ZH_CHUNK_SIZE = 800
MEDICAL_ZH_CHUNK_OVERLAP = 100
MEDICAL_EN_CHUNK_SIZE = 1000
MEDICAL_EN_CHUNK_OVERLAP = 120


def split_text(
    text: str,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[str]:
    clean_text = text.strip()
    if not clean_text:
        return []

    text_splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=["\n\n", "\n", "。", "！", "？", "；", ";", ".", " ", ""],
    )
    return [chunk.strip() for chunk in text_splitter.split_text(clean_text) if chunk.strip()]


def split_medical_knowledge(
    text: str,
    language: str = "zh",
    force_single_chunk: bool = False,
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
) -> list[str]:
    """Split curated medical knowledge with optional reproducible overrides."""
    clean_text = text.strip()
    if not clean_text:
        return []

    if force_single_chunk:
        return [clean_text]

    default_size = MEDICAL_EN_CHUNK_SIZE if language.lower().startswith("en") else MEDICAL_ZH_CHUNK_SIZE
    default_overlap = MEDICAL_EN_CHUNK_OVERLAP if language.lower().startswith("en") else MEDICAL_ZH_CHUNK_OVERLAP
    resolved_size = chunk_size if chunk_size is not None else default_size
    resolved_overlap = chunk_overlap if chunk_overlap is not None else default_overlap
    if resolved_size <= 0 or resolved_overlap < 0 or resolved_overlap >= resolved_size:
        raise ValueError("chunk_size must be positive and chunk_overlap must be in [0, chunk_size)")
    return split_text(clean_text, chunk_size=resolved_size, chunk_overlap=resolved_overlap)
