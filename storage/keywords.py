"""Local keyword extraction used to compare whole source files."""

import re


TOKEN = re.compile(r"[#@]?[A-Za-z][A-Za-z0-9_-]{1,}|[가-힣]{2,}|\d{2,}")
PARTICLE = re.compile(r"(으로|에서|에게|한테|께서|까지|부터|처럼|보다|하고|이며|이고|은|는|이|가|을|를|에|의|와|과|도|만|랑|야|아)$")
STOPWORDS = frozenset({
    "대해서", "대해", "알려줘", "설명해줘", "알려주세요",
    "그것", "이것", "저것", "오늘", "어제", "내일", "이번", "지난", "다음", "정말", "너무",
    "그리고", "하지만", "그래서", "그런데", "대한", "관련", "있다", "했다", "한다", "하는",
    "나는", "내가", "우리는", "우리", "그는", "그녀", "이런", "그런", "저런",
})


def extract_keywords(text: str, limit: int = 40) -> list[str]:
    """Return grounded terms, retaining names while removing common Korean particles."""
    seen = set()
    result = []
    for raw in TOKEN.findall(text):
        token = raw.lstrip("#@").casefold()
        if re.fullmatch(r"[가-힣]+", token):
            # Keep the original form too: a name can itself end in a particle (가은).
            original = token
            token = PARTICLE.sub("", token)
            if original != token and original not in STOPWORDS and original not in seen:
                seen.add(original)
                result.append(original)
        if len(token) < 2 or token in STOPWORDS or token in seen:
            continue
        seen.add(token)
        result.append(token)
        if len(result) == limit:
            break
    return result


def keywords_for_chunks(chunks: list[dict]) -> list[str]:
    """Merge unique keywords from all chunks belonging to one source file."""
    return extract_keywords("\n".join(chunk.get("text", "") for chunk in chunks), limit=80)


def keyword_overlap(query: str, keywords: list[str]) -> bool:
    """Whether a meaningful query term appears in a source file's keyword set."""
    return bool(set(extract_keywords(query)).intersection(keywords))


def file_keywords(filename: str, chunks: list[dict]) -> list[str]:
    """Create persisted file metadata from its path and every text chunk."""
    filename_terms = re.sub(r"[\\/._-]+", " ", filename)
    return extract_keywords(filename_terms + "\n" + "\n".join(
        chunk.get("text", "") for chunk in chunks), limit=80)
