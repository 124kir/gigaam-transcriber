"""Opt-in import test with disposable copies of configured media and legacy results."""
import collections
import json
from pathlib import Path
import shutil
import tempfile
import argparse

import catalog
from migration import digest, preview, relocate


def check(root):
    with tempfile.TemporaryDirectory(dir=".archive") as tmp:
        target = Path(tmp)/"media"
        target.mkdir()
        sources = {}
        for file in root.glob("*.mp3"):
            folders = [p for p in root.iterdir() if p.is_dir() and
                       p.name.startswith("gigaam_"+file.stem.strip(" ._")+"_")]
            if not folders and not args.full:
                continue
            for src in [file]+[p for f in folders for p in f.iterdir()
                               if p.suffix.lower() in {".txt",".json",".srt",".vtt",".docx"} and
                               ("transcript" in p.name or "summary" in p.name)]:
                dest = target/src.relative_to(root)
                dest.parent.mkdir(exist_ok=True)
                sources[src] = digest(src)
                shutil.copyfile(src,dest)
                assert digest(dest)==sources[src]
        assert sources, "Не найдены пары запись/результаты"
        db = catalog.connect(Path(tmp)/"trial.db")
        try:
            rows = preview(db,target)
            print("preview",len(rows),collections.Counter(r[1] for r in rows),flush=True)
            assert not db.execute("select 1 from files").fetchone()
            with db:
                db.execute("insert into roots values(?,1,'')",(str(target),))
            catalog.scan(db,target)
            def counts():
                return tuple(db.execute("select count(*) from "+table).fetchone()[0]
                             for table in ["files","versions","segments"])
            before = counts()
            catalog.scan(db,target)
            assert before==counts() and before[2]
            moved = Path(tmp)/"moved"
            target.rename(moved)
            assert relocate(db,target,moved,True)==before[0]
            catalog.scan(db,moved)
            assert counts()==before
            assert all(digest(src)==sha for src,sha in sources.items())
            print("files versions segments",before,"verified sources",len(sources),flush=True)
            print("duration errors unique",db.execute("select sum(duration),sum(probe_error is not null),count(distinct digest) from files").fetchone()[:],flush=True)
            if args.diar:
                import worker, threading, diarization
                media = db.execute("select id from files where rev>0 order by duration desc limit 1").fetchone()[0]
                original = [row[:2]+row[3:] for row in catalog.current(db,media)]
                worker.enqueue(db,[media],diarization.LOCAL)
                worker.process(db,threading.Event())
                state,error,elapsed = db.execute("select state,error,elapsed from jobs").fetchone()
                print(state,error,elapsed,db.execute("select count(*),count(distinct speaker) from turns").fetchone()[:])
                assert state=="done"
                assert original==[row[:2]+row[3:] for row in catalog.current(db,media)]
        finally:
            db.close()


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--configured-recordings",action="store_true",required=True)
    parser.add_argument("--full",action="store_true")
    parser.add_argument("--diar",action="store_true")
    args = parser.parse_args()
    check(Path(json.loads(Path("gigaam_config.json").read_text(encoding="utf8"))["files"][0]).parent)
