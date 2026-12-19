"""Offline catalog maintenance. Restore only to a new file."""
import argparse
from pathlib import Path
import sqlite3

from catalog import backup


def check(db):
    if db.execute("pragma user_version").fetchone()[0] not in (1,2):
        raise ValueError("Неподдерживаемая версия каталога")
    if db.execute("pragma integrity_check").fetchone()[0]!="ok" or db.execute("pragma foreign_key_check").fetchone():
        raise ValueError("Нарушена целостность базы")
    db.execute("select path,rev from files limit 1")
    db.execute("select speaker,body from segments limit 1")


def restore(source,destination):
    target = Path(destination)
    if any(Path(str(target)+suffix).exists() for suffix in ("","-wal","-shm","-journal")):
        raise FileExistsError("Для восстановления нужен новый путь")
    db = sqlite3.connect(Path(source).resolve().as_uri()+"?mode=ro",uri=True)
    try:
        check(db)
        backup(db,target)
    finally:
        db.close()


def rebuild(db):
    with db:
        db.execute("delete from words")
        db.execute("""insert into words(rowid,content)
            select id,replace(replace(speaker||' '||body,'ё','е'),'Ё','Е') from segments""")
        db.execute("insert into words(words) values('integrity-check')")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database",type=Path)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--restore-to",type=Path)
    actions.add_argument("--rebuild",action="store_true")
    args = parser.parse_args()
    if args.restore_to:
        restore(args.database,args.restore_to)
    else:
        db = sqlite3.connect(args.database.resolve().as_uri()+"?mode=rw",uri=True)
        try:
            check(db)
            if args.rebuild:
                rebuild(db)
        finally:
            db.close()
    print("OK")
