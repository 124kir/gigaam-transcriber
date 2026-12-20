"""Only explicit recording dates. Never infer them from timestamps or speech."""
from datetime import date
from pathlib import Path
import re
import catalog


def day(value):
    return date.fromisoformat(value.strip()).isoformat() if value.strip() else ""


def sources(db,topic="",start="",end="",folder="",tag="",speaker="",morph=False):
    start,end = day(start),day(end)
    if start and end and start>end:
        raise ValueError("Начало периода позже окончания")
    ids = None
    if topic.strip():
        ids = {h["id"] for h in catalog.search(db,topic,-1,morph)}
    rows = db.execute("""select s.*,f.title,f.path,f.tags,coalesce(p.value,'') recorded
        from segments s join files f on f.id=s.file
        left join prefs p on p.key='recorded:'||s.file
        order by recorded='',recorded,s.file,s.a is null,s.a,s.id""")
    result = []
    for h in rows:
        if ids is not None and h["id"] not in ids:
            continue
        if (start or end) and (not h["recorded"] or h["recorded"]<start or end and h["recorded"]>end):
            continue
        if folder and Path(folder) not in Path(h["path"] or "").parents:
            continue
        if tag and tag.casefold() not in [t.strip().casefold() for t in re.split("[,;]",h["tags"] or "")]:
            continue
        if speaker and speaker.casefold()!=h["speaker"].casefold():
            continue
        result.append(h)
    return result


def label(h):
    return (h["recorded"] or "Дата неизвестна")+" · "+h["title"]
