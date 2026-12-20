"""Interrupt a real queued job and resume it against a disposable catalog."""
from pathlib import Path
import shutil
import tempfile
import threading
import catalog
import worker


def run():
    with tempfile.TemporaryDirectory(dir=worker.HOME/".archive") as tmp:
        folder = Path(tmp)
        shutil.copyfile(worker.HOME/".archive"/"example.wav",folder/"test.wav")
        db = catalog.connect(folder/"test.db")
        try:
            catalog.scan(db,folder,probe=False)
            worker.enqueue(db,[1],"v4_ctc")
            stop = threading.Event()
            threading.Timer(1,stop.set).start()
            worker.process(db,stop)
            assert db.execute("select state from jobs").fetchone()[0]=="interrupted"
            assert not catalog.current(db,1)
        finally:
            db.close()
        db = catalog.connect(folder/"test.db")
        try:
            worker.recover(db)
            worker.resume(db,[1])
            worker.process(db,threading.Event())
            row = db.execute("select state,error,elapsed from jobs").fetchone()
            print(tuple(row),flush=True)
            assert row["state"]=="done" and catalog.search(db,"лукоморья")
            assert not worker.process(db,threading.Event())
            assert db.execute("select count(*) from versions").fetchone()[0]==1
        finally:
            db.close()


if __name__=="__main__":
    run()
