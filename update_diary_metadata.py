"""본문과 벡터를 유지하며 이동한 원본 경로와 날짜만 갱신한다."""

import json
import shutil
from datetime import datetime
from pathlib import Path

from dotenv import dotenv_values

from diary_dates import extract_date
from load_diary import iter_markdown_files, read_markdown


def main() -> None:
    root = Path(__file__).resolve().parent
    vault = Path(dotenv_values(root / ".env")["OBSIDIAN_VAULT_PATH"]).expanduser()
    originals = {path.relative_to(vault).as_posix(): read_markdown(path)
                 for path in iter_markdown_files(vault)}
    pending = []
    for path in (root / "chunks.json", root / "embedded_chunks.json", root / "data/embedded_chunks.json"):
        if not path.exists():
            continue
        chunks = json.loads(path.read_text(encoding="utf-8"))
        for chunk in chunks:
            old = chunk["file"]
            candidates = [name for name, text in originals.items()
                          if (name == old or Path(name).name == Path(old).name)
                          and chunk["text"].strip() in text]
            if len(candidates) != 1:
                raise ValueError(f"원본 대응이 모호하거나 본문이 변경됨: {old}; 갱신 중단")
            chunk["file"] = candidates[0]
            chunk["date"] = extract_date(candidates[0])
        pending.append((path, chunks))
    stamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
    for path, chunks in pending:
        shutil.copy2(path, path.with_name(path.name + f".{stamp}.bak"))
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(chunks, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(path)
        print(f"{path.name}: {len(chunks)}개 갱신, 날짜 실패 {sum(c['date'] is None for c in chunks)}개")


if __name__ == "__main__":
    main()
