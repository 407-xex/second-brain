"""Read Markdown files in the configured vault and print a short inventory."""

import os
from datetime import datetime
from pathlib import Path


def read_markdown(path: Path) -> str:
    """Read UTF-8 Markdown without changing its line endings."""
    with path.open("r", encoding="utf-8", newline="") as source:
        return source.read()


def iter_markdown_files(root: Path):
    def report_walk_error(error: OSError) -> None:
        print(f"폴더 탐색 실패: {error.filename}: {error}")

    for directory, subdirectories, filenames in os.walk(
        root, onerror=report_walk_error, followlinks=False
    ):
        subdirectories.sort()
        for filename in sorted(filenames):
            if Path(filename).suffix.lower() == ".md":
                yield Path(directory) / filename


def main() -> int:
    from config.settings import OBSIDIAN_VAULT_PATH

    root = Path(OBSIDIAN_VAULT_PATH).expanduser().resolve()
    if not root.is_dir():
        print(f"볼트 폴더를 찾을 수 없습니다: {root}")
        return 1

    total_files = 0
    total_characters = 0
    failed_files = 0

    for path in iter_markdown_files(root):
        total_files += 1
        relative_path = path.relative_to(root)
        try:
            text = read_markdown(path)
            modified = datetime.fromtimestamp(path.stat().st_mtime)
        except (OSError, UnicodeError, ValueError, OverflowError) as error:
            failed_files += 1
            print(f"\n파일 처리 실패: {relative_path}: {error}")
            continue

        total_characters += len(text)
        print(f"\n파일명: {relative_path}")
        print(f"수정일: {modified:%Y-%m-%d %H:%M:%S}")
        print(f"텍스트 길이: {len(text)}자")
        print(f"내용 미리보기 (앞 100자):\n{text[:100]}")

    print("\n전체 요약")
    print(f"전체 .md 파일 수: {total_files}개")
    print(f"처리 성공: {total_files - failed_files}개 / 실패: {failed_files}개")
    print(f"전체 글자 수 합계 (처리 성공 파일 기준): {total_characters}자")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
