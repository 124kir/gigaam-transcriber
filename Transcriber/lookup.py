from functools import lru_cache
import sys
from pathlib import Path
import re


@lru_cache(maxsize=1)
def analyzer():
    local = str(Path(__file__).parent/".engines"/"morph")
    if local not in sys.path:
        sys.path.append(local)
    try:
        import pymorphy3
    except ImportError:
        raise ValueError("Установите pymorphy3 или отключите словоформы")
    return pymorphy3.MorphAnalyzer()


@lru_cache(maxsize=4096)
def forms(word):
    if not re.fullmatch("[а-я]{3,}",word):
        return [word]
    return sorted({word}|{p.word.replace("ё","е") for p in analyzer().parse(word)[0].lexeme})


def expression(tokens,morph,any_word=False):
    mode = " OR " if any_word else " AND "
    return mode.join("("+" OR ".join('"'+v+'"' for v in (forms(t) if morph else [t]))+")"
                     for t in tokens[:16])


def lookup(db,query,morph,embedding="",limit=200):
    import catalog
    lexical = catalog.search(db,query,limit,morph=morph,any_word=bool(embedding))
    if embedding and not query.startswith('"'):
        import semantic
        lexical = semantic.hybrid(db,query,lexical,embedding,limit)
    hits = [(h["file"],h["a"],h["title"],h["speaker"],h["body"]) for h in lexical]
    key = query.casefold().replace("ё","е").strip('"')
    for fid,title,notes,tags,summary in db.execute("select id,title,notes,tags,summary from files"):
        for kind,text in (("Запись",title),("Заметка",notes),("Теги",tags),("Сводка",summary)):
            if key in text.casefold().replace("ё","е"):
                hits.append((fid,None,title,kind,text))
    for fid,pos,title,label in db.execute("select file,marks.pos,title,label from marks join files on file=files.id"):
        if key in label.casefold().replace("ё","е"):
            hits.append((fid,pos,title,"Закладка",label))
    return hits
