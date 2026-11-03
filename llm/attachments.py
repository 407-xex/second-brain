"""Convert chat uploads into provider-safe request content."""

import base64
import mimetypes
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree


MAX_ATTACHMENTS = 8
MAX_TOTAL_BYTES = 12 * 1024 * 1024
MAX_DOCUMENT_CHARS = 80_000
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
DOCUMENT_EXTENSIONS = {".txt", ".md", ".csv", ".json", ".py", ".js", ".ts", ".html", ".css", ".pdf", ".docx"}


def image_data_url(name: str, data: bytes) -> str:
    """Return an image as a data URL accepted by the chat-completions API."""
    mime, _ = mimetypes.guess_type(name)
    if mime not in {"image/png", "image/jpeg", "image/gif", "image/webp"}:
        raise ValueError(f"지원하지 않는 이미지 형식입니다: {name}")
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def _docx_text(data: bytes) -> str:
    try:
        with zipfile.ZipFile(__import__("io").BytesIO(data)) as archive:
            xml = archive.read("word/document.xml")
        root = ElementTree.fromstring(xml)
    except (KeyError, OSError, ValueError, zipfile.BadZipFile, ElementTree.ParseError) as exc:
        raise ValueError("DOCX 문서를 읽을 수 없습니다.") from exc
    paragraphs = []
    for paragraph in root.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"):
        text = "".join(node.text or "" for node in paragraph.iter(
            "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"))
        if text:
            paragraphs.append(text)
    return "\n".join(paragraphs)


def document_text(name: str, data: bytes) -> str:
    """Extract textual document content while keeping request size bounded."""
    suffix = Path(name).suffix.casefold()
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
            reader = PdfReader(__import__("io").BytesIO(data))
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
        except Exception as exc:
            raise ValueError(f"PDF 문서를 읽을 수 없습니다: {name}") from exc
    elif suffix == ".docx":
        text = _docx_text(data)
    elif suffix in DOCUMENT_EXTENSIONS:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError(f"UTF-8 텍스트 문서만 첨부할 수 있습니다: {name}") from exc
    else:
        raise ValueError(f"지원하지 않는 문서 형식입니다: {name}")
    text = re.sub(r"\x00", "", text).strip()
    if not text:
        raise ValueError(f"추출할 텍스트가 없습니다: {name}")
    if len(text) > MAX_DOCUMENT_CHARS:
        raise ValueError(f"문서가 {MAX_DOCUMENT_CHARS:,}자를 넘습니다. 나누어 첨부해주세요: {name}")
    return text


def prepare_uploads(files) -> tuple[list[str], list[dict], list[str]]:
    """Separate uploaded files into image URLs, document context, and display names."""
    if len(files) > MAX_ATTACHMENTS:
        raise ValueError(f"첨부 파일은 최대 {MAX_ATTACHMENTS}개까지 가능합니다.")
    total = 0
    images, documents, names = [], [], []
    for upload in files:
        name = Path(upload.name).name
        data = upload.getvalue()
        total += len(data)
        if total > MAX_TOTAL_BYTES:
            raise ValueError("첨부 파일의 총 크기는 12MB 이하여야 합니다.")
        suffix = Path(name).suffix.casefold()
        if suffix in IMAGE_EXTENSIONS:
            images.append(image_data_url(name, data))
        else:
            documents.append({"name": name, "text": document_text(name, data)})
        names.append(name)
    return images, documents, names
