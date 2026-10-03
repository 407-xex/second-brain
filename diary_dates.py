"""폴더와 파일명의 명시적 정보만으로 일기 날짜를 결정한다."""

import re
from datetime import date
from pathlib import Path


def extract_date(filename: str) -> str | None:
    path = Path(filename)
    years = {int(m[1]) for part in path.parts[:-1]
             if (m := re.fullmatch(r"(\d{4})년?", part))}
    months = {int(m[1]) for part in path.parts[:-1]
              if (m := re.fullmatch(r"(\d{1,2})월?", part))}
    stem = path.stem
    full = re.fullmatch(r"(\d{4})[-_.](\d{1,2})[-_.](\d{1,2})", stem)
    compact = re.fullmatch(r"(\d{4})(\d{2})(\d{2})", stem)
    partial = re.fullmatch(r"(\d{1,2})[-_.](\d{1,2})", stem)
    day_only = re.fullmatch(r"(\d{1,2})일?", stem)
    if full or compact:
        year, month, day = map(int, (full or compact).groups())
        years.add(year)
        months.add(month)
    elif partial:
        month, day = map(int, partial.groups())
        months.add(month)
    elif day_only:
        day = int(day_only[1])
    else:
        return None
    if len(years) != 1 or len(months) != 1:
        return None
    try:
        return date(next(iter(years)), next(iter(months)), day).isoformat()
    except ValueError:
        return None
