"""Muted playback with concurrent real queue jobs, private copies only."""
import json
from pathlib import Path
import tempfile
import time
import threading
import shutil
import worker
import catalog
from player import Player


def run(seconds):
    root = Path(json.loads((worker.HOME/"gigaam_config.json").read_text("utf8"))["files"][0]).parent
    with tempfile.TemporaryDirectory(dir=worker.HOME/".archive") as tmp:
        folder = Path(tmp)
        files = sorted(root.glob("*.mp3"),key=lambda p:p.stat().st_size)
        paths = []
        for i,k in enumerate([-1,-2,60,85,110,135]):
            dest = folder/f"{i}.mp3"
            shutil.copyfile(files[k],dest)
            paths.append(dest)
        db = catalog.connect(folder/"test.db")
        catalog.scan(db,folder,probe=False)
        worker.enqueue(db,[r[0] for r in db.execute("select id from files order by size limit 4")],"v4_ctc")
        db.close()
        def process():
            db = catalog.connect(folder/"test.db")
            while worker.process(db,threading.Event()):
                print([tuple(r) for r in db.execute("select state,elapsed,case when error is null then null when error='Нет текста' then 'empty' else 'failure' end from jobs")],flush=True)
            db.close()
        thread = threading.Thread(target=process)
        thread.start()
        player = Player()
        try:
            player.volume = 0
            for path in paths[:2]:
                player.open(str(path),0)
                player.settings()
                player.play()
                for i in range(seconds):
                    if i==10:
                        player.seek(90)
                    if i==30:
                        player.rate = 1.5
                        player.settings()
                    for _ in range(10):
                        time.sleep(.1)
                        player.tick()
                    if i in (0,10,11,30,40,seconds-1):
                        print(i,player.position,thread.is_alive(),flush=True)
        finally:
            player.close()
            thread.join()


if __name__=="__main__":
    run(120)
