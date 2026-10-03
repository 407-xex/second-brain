"""Split diary Markdown into section chunks and export UTF-8 JSON."""

import json
import re
from collections import Counter
from pathlib import Path

from load_diary import iter_markdown_files, read_markdown
from diary_dates import extract_date


REFLECTION_MIN_CHARS = 80
HEADER = re.compile(
    r"^\s*(?:#{1,6}\s+)?(?:\*\*)?"
    r"(오늘 한 것|오늘 하지 못한\s*것|오늘 감사한 점)\s*[:：]"
    r"(?:\*\*)?[ \t]*(.*)$"
)
LIST_ITEM = re.compile(r"^\s*(?:[-+*]|\d+[.)])\s+")


def split_reflections(text: str) -> list[tuple[str, str]]:
    """Keep list continuations together; classify standalone prose paragraphs."""
    blocks = []
    current = []
    in_list = False
    for line in text.splitlines():
        starts_list = bool(LIST_ITEM.match(line))
        ends_list = in_list and not starts_list and line.strip() and not line[0].isspace()
        if not line.strip() or (starts_list and current and not in_list) or ends_list:
            if current:
                blocks.append((in_list, "\n".join(current).strip()))
            current = []
            in_list = False
        if line.strip():
            in_list = in_list or starts_list
            current.append(line)
    if current:
        blocks.append((in_list, "\n".join(current).strip()))

    result = []
    for is_list, block in blocks:
        # Markdown headings, quotes, tables and indented code are not prose.
        is_prose = not is_list and not any(
            line.startswith(("#", ">", "|", "    ", "\t"))
            for line in block.splitlines()
        )
        kind = "reflection" if is_prose and len(block) >= REFLECTION_MIN_CHARS else "section"
        if result and result[-1][0] == kind:
            result[-1] = (kind, result[-1][1] + "\n\n" + block)
        else:
            result.append((kind, block))
    return result


def chunk_diary(filename: str, text: str) -> list[dict]:
    file_date = extract_date(filename)

    def make_chunk(section: str, content: str) -> dict:
        return {"file": filename, "date": file_date, "section": section,
                "text": content, "char_count": len(content)}

    def raw(reason: str) -> list[dict]:
        print(f"경고: {filename}: {reason}; raw 청크로 처리합니다.")
        return [make_chunk("raw", text)]

    sections = []
    preamble = []
    for line in text.splitlines():
        match = HEADER.match(line)
        if match:
            name = match.group(1)
            if name.startswith("오늘 하지 못한"):
                name = "오늘 하지 못한 것"
            sections.append((name, [match.group(2)]))
        elif sections:
            sections[-1][1].append(line)
        else:
            preamble.append(line)

    if not sections:
        return raw("고정 헤더가 없습니다")
    if any(line.strip() for line in preamble):
        return raw("첫 헤더 앞에 내용이 있어 섹션 구분이 모호합니다")
    if "```" in text or "~~~" in text:
        return raw("코드 블록이 있어 섹션 구분이 모호합니다")
    names = [name for name, _ in sections]
    if len(names) != len(set(names)):
        return raw("동일한 헤더가 반복됩니다")

    chunks = []
    for name, lines in sections:
        for kind, content in split_reflections("\n".join(lines)):
            chunks.append(make_chunk("reflection" if kind == "reflection" else name, content))
    return chunks if chunks else raw("헤더 뒤에 본문이 없습니다")


def main() -> int:
    from config.settings import OBSIDIAN_VAULT_PATH

    root = Path(OBSIDIAN_VAULT_PATH).expanduser().resolve()
    if not root.is_dir():
        print(f"볼트 폴더를 찾을 수 없습니다: {root}")
        return 1

    chunks = []
    failures = 0
    for path in iter_markdown_files(root):
        filename = path.relative_to(root).as_posix()
        try:
            text = read_markdown(path)
        except (OSError, UnicodeError) as error:
            failures += 1
            print(f"파일 읽기 실패: {filename}: {error}")
            continue
        chunks.extend(chunk_diary(filename, text))

    output = Path(__file__).resolve().parent / "chunks.json"
    try:
        with output.open("w", encoding="utf-8") as destination:
            json.dump(chunks, destination, ensure_ascii=False, indent=2)
            destination.write("\n")
    except OSError as error:
        print(f"결과 저장 실패: {output}: {error}")
        return 1

    print(f"\n전체 청크 수: {len(chunks)}개")
    print(f"날짜 추출 실패: {sum(chunk['date'] is None for chunk in chunks)}개 청크")
    for section, count in sorted(Counter(chunk["section"] for chunk in chunks).items()):
        print(f"- {section}: {count}개")
    reflections = [chunk["char_count"] for chunk in chunks if chunk["section"] == "reflection"]
    average = sum(reflections) / len(reflections) if reflections else 0
    print(f"reflection 청크 평균 글자 수: {average:.1f}자")
    print(f"읽기 실패 파일 수: {failures}개")
    print(f"저장 위치: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
