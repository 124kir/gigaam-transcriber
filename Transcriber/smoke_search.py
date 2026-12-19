"""Offline test of ONNX, incremental updates and GUI search."""
import time
import tempfile
from pathlib import Path
import tkinter as tk
from PIL import ImageGrab
from library import Library
import catalog, semantic
from local_vectors import DEFAULT
from bench_search import PAIRS


with tempfile.TemporaryDirectory(dir=".archive") as tmp:
    app = Library(Path(tmp)/"test.db")
    try:
        db = app.db
        with db:
            db.execute("insert into files(id,title,path) values(1,'Обсуждение','a.wav')")
            catalog.save(db,1,[(i,i+1,"",s) for i,(_,s) in enumerate(PAIRS)],"fixture",0)
        app.use_vectors.set(True)
        app.query.insert(0,"Кто согласует бюджет?")
        app.search()
        started = time.monotonic()
        while app.busy and time.monotonic()-started<40:
            app.update()
            time.sleep(.025)
        app.update()
        win = next(w for w in app.winfo_children() if isinstance(w,tk.Toplevel))
        table = next(w for f in win.winfo_children() for w in f.winfo_children() if w.winfo_class()=="Treeview")
        assert "директор" in table.item("0","values")[-1]
        print(table.item("0","values"))
        ImageGrab.grab(window=win.winfo_id()).save(".archive/search.png")
        with db:
            catalog.save(db,1,[(2,3,"","Обед в кафе")],"edit",1)
        assert not db.execute("select 1 from vectors").fetchone()
        semantic.build(db,DEFAULT)
        semantic.build(db,DEFAULT)
        assert db.execute("select count(*) from vectors").fetchone()[0]==1
    finally:
        app.close()
