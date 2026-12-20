"""Manual GPU test with official example.wav and prepared GigaAM v4 CTC."""
import shutil
import tempfile
import time
from pathlib import Path
import ctypes
import os

from library import Library, cat, worker
from PIL import ImageGrab

root = Path(".archive").resolve()
assert (worker.ENGINE.parent/"weights/v4_ctc.ckpt").exists()
assert (worker.ENGINE.parent/"weights/vad.ckpt").exists()
with tempfile.TemporaryDirectory(dir=root) as tmp:
    path = Path(tmp)
    shutil.copyfile(root/"example.wav",path/"Проверка GigaAM.wav")
    start = time.monotonic()
    app = Library(path/"test.db")
    try:
        app.volume.set(0)
        app.model.set("v4_ctc")
        app.update()
        print("startup",time.monotonic()-start,flush=True)
        cat.scan(app.db,path)
        app.refresh()
        app.show(1)
        worker.enqueue(app.db,[1],"v4_ctc")
        last = time.monotonic()
        worst = 0
        while True:
            app.update()
            now = time.monotonic()
            worst = max(worst,now-last)
            last = now
            state,error = app.db.execute("select state,error from jobs").fetchone()
            if state not in ("queued","running"):
                break
            assert now-start<240
            time.sleep(.025)
        print(state,error,"elapsed",now-start,"max tick interval",worst,flush=True)
        assert state=="done"
        app.query.insert(0,"лукоморья")
        hit = cat.search(app.db,app.query.get())[0]
        app.refresh()
        app.go(hit["file"],hit["a"])
        for _ in range(250):
            app.update()
            if app.player.position>hit["a"]+.1 and app.focused==1:
                break
            time.sleep(.04)
        app.control("pause")
        print("VLC",app.player.position,app.player.duration,app.focused,flush=True)
        assert app.focused==1 and app.player.duration>11
        app.update()
        app.status.set("Проверка воспроизведения • локальная запись")
        app.update()
        ImageGrab.grab(window=app.winfo_id()).save(root/"real.png")
        import browse
        for dark,width,height in [(False,1366,768),(True,1920,1080)]:
            app.geometry(f"{width}x{height}+0+0")
            app.dark.set(dark)
            browse.theme(app)
            app.update()
            app.update_idletasks()
            shot = ImageGrab.grab(window=app.winfo_id())
            print("GUI",shot.size,"dark",dark)
            shot.save(root/f"library-{width}.png")
        app.ai_panel()
        app.update()
        for w in app.winfo_children():
            if w.winfo_class()=="Toplevel":
                ImageGrab.grab(window=w.winfo_id()).save(root/"analysis.png")
                w.destroy()
        app.change([(a,b,"Чтец",t) for a,b,s,t in app.items])
        assert len(cat.search(app.db,"чтец"))==2
    finally:
        app.close()
    db = cat.connect(path/"test.db")
    assert len(cat.current(db,1))==2
    assert db.execute("select pos from files").fetchone()[0]>=9
    db.close()
