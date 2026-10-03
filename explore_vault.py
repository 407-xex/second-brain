"""Print a depth-limited inventory and diary-name analysis of an Obsidian vault."""

import os
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


MAX_DEPTH = 3
MAX_FILES_SHOWN = 5
DATE_PATTERNS = (
    ("연도-월-일", re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})"), True),
    ("연도_월_일", re.compile(r"(\d{4})_(\d{1,2})_(\d{1,2})"), True),
    ("연도.월.일", re.compile(r"(\d{4})\.(\d{1,2})\.(\d{1,2})"), True),
    ("연월일 8자리", re.compile(r"(\d{4})(\d{2})(\d{2})"), True),
    ("숫자_숫자", re.compile(r"(\d{1,2})_(\d{1,2})"), False),
    ("숫자-숫자", re.compile(r"(\d{1,2})-(\d{1,2})"), False),
    ("숫자.숫자", re.compile(r"(\d{1,2})\.(\d{1,2})"), False),
)


def filename_pattern(stem: str) -> tuple[str, bool] | None:
    for label, pattern, includes_year in DATE_PATTERNS:
        match = pattern.fullmatch(stem)
        if match is None:
            continue
        numbers = tuple(map(int, match.groups()))
        try:
            datetime(*(numbers if includes_year else (2000, *numbers)))
        except ValueError:
            continue
        return label, includes_year
    return None


@dataclass
class Folder:
    path: Path
    files: list[Path] = field(default_factory=list)
    children: list["Folder"] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    truncated: bool = False

    @property
    def is_diary(self) -> bool:
        dated_count = sum(filename_pattern(path.stem) is not None for path in self.files)
        return "일기" in self.path.name or (
            dated_count >= 3 and dated_count / len(self.files) >= 0.5
        )


def scan_folder(path: Path, depth: int = 0) -> Folder:
    folder = Folder(path)
    try:
        with os.scandir(path) as entries:
            for entry in entries:
                if entry.name.startswith(".") or entry.is_symlink():
                    continue
                try:
                    if entry.is_dir(follow_symlinks=False):
                        if depth < MAX_DEPTH:
                            folder.children.append(scan_folder(Path(entry.path), depth + 1))
                        else:
                            folder.truncated = True
                    elif entry.is_file(follow_symlinks=False) and Path(entry.name).suffix.lower() == ".md":
                        folder.files.append(Path(entry.path))
                except OSError as exc:
                    folder.errors.append(f"{entry.name}: {exc}")
    except OSError as exc:
        folder.errors.append(str(exc))
    folder.files.sort(key=lambda item: item.name.casefold())
    folder.children.sort(key=lambda item: item.path.name.casefold())
    return folder


def folder_label(folder: Folder) -> str:
    marker = "📝 일기 폴더로 추정됨 - " if folder.is_diary else ""
    return f"{folder.path.name}/  ({marker}.md 파일 {len(folder.files)}개)"


def print_tree(folder: Folder, prefix: str = "") -> None:
    entries = [(folder_label(child), child) for child in folder.children]
    entries.extend((path.name, None) for path in folder.files[:MAX_FILES_SHOWN])
    if len(folder.files) > MAX_FILES_SHOWN:
        entries.append((f"... (더보기 생략, 총 {len(folder.files)}개)", None))
    if folder.truncated:
        entries.append(("... (최대 깊이 3단계: 하위 폴더 탐색 생략)", None))
    entries.extend((f"탐색 오류: {error}", None) for error in folder.errors)
    for index, (label, child) in enumerate(entries):
        last = index == len(entries) - 1
        print(f"{prefix}{'└── ' if last else '├── '}{label}")
        if child is not None:
            print_tree(child, prefix + ("    " if last else "│   "))


def walk_folders(folder: Folder):
    yield folder
    for child in folder.children:
        yield from walk_folders(child)


def print_analysis(folder: Folder, root: Path) -> None:
    # Include scanned descendants so a diary parent with year folders is useful.
    folders = list(walk_folders(folder))
    files = [path for child in folders for path in child.files]
    patterns = defaultdict(list)
    years = set()
    for path in files:
        result = filename_pattern(path.stem)
        if result:
            label, includes_year = result
            patterns[label].append(path.stem)
            years.add(includes_year)

    relative = folder.path.relative_to(root)
    print(f"\n📝 일기로 추정되는 폴더: {relative if relative.parts else root.name}")
    for label, names in sorted(patterns.items()):
        examples = ", ".join(dict.fromkeys(names[:3]))
        print(f'- 발견된 패턴: "{label}" (예: {examples}, {len(names)}개)')
    if not patterns:
        print("- 발견된 패턴: 인식 가능한 날짜 형식 없음")
    year_info = "혼합 (있음/없음)" if len(years) == 2 else (
        "있음" if True in years else "없음" if years else "판단 불가"
    )
    print(f"- 연도 정보 포함 여부 (날짜형 파일명 기준): {year_info}")
    year_folders = any(
        re.fullmatch(r"(?:19|20)\d{2}년?", part)
        for child in folders
        for part in child.path.relative_to(root).parts
    )
    print(f"- 폴더가 연도별로 나뉘어 있는지: {'예' if year_folders else '아니오'}")
    print(f"- 파일 개수: {len(files)}개 (탐색된 하위 폴더 포함)")
    timestamps = []
    for path in files:
        try:
            timestamps.append((path.stat().st_mtime, path))
        except OSError as exc:
            print(f"- 수정일 확인 실패: {path.relative_to(root)}: {exc}")
    if timestamps:
        timestamps.sort()
        for label, (timestamp, path) in (
            ("가장 오래된 파일", timestamps[0]),
            ("가장 최근 파일", timestamps[-1]),
        ):
            modified = datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M:%S")
            print(f"- {label}: {path.relative_to(root)} (수정일: {modified})")
    else:
        print("- 수정일 분석: 확인 가능한 파일 없음")


def main() -> int:
    from config.settings import OBSIDIAN_VAULT_PATH

    root = Path(OBSIDIAN_VAULT_PATH).expanduser().resolve()
    if not root.is_dir():
        print(f"볼트 폴더를 찾을 수 없습니다: {root}")
        return 1
    tree = scan_folder(root)
    print("📁 볼트 전체 구조:")
    print("(루트 기준 하위 폴더 3단계까지, 숨김 항목·심볼릭 링크 제외)")
    print("(파일 수는 폴더 바로 아래 .md 기준, 파일 이름은 최대 5개 표시)")
    print(folder_label(tree))
    print_tree(tree)
    print("\n🔍 일기 파일 이름 패턴 분석:")
    print("추정 기준: 폴더명에 '일기' 포함 또는 날짜형 파일명 3개 이상·.md의 50% 이상")
    candidates = [folder for folder in walk_folders(tree) if folder.is_diary]
    if not candidates:
        print("일기로 추정되는 폴더를 찾지 못했습니다.")
        print("전체 폴더 목록을 참고해서 수동으로 지정해주세요")
    for folder in candidates:
        print_analysis(folder, root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
