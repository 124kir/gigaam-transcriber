"""Exercise editor and playback state against a temporary database."""
from pathlib import Path
import tempfile
import wave
from library import Library, cat, tk


def run():
    with tempfile.TemporaryDirectory(dir=".archive") as tmp:
        folder = Path(tmp).resolve()
        with wave.open(str(folder/"fixture.wav"),"wb") as stream:
            stream.setparams((1,2,16000,0,"NONE",""))
            stream.writeframes(bytes(32000*4))
        app = Library(folder/"demo.db")
        try:
            cat.scan(app.db,folder,probe=False)
            with app.db:
                cat.save(app.db,1,[(0,1,"A","Первый"),(1,3,"B","Второй")],"test",0)
            app.show(1)
            app.update()
            app.text.focus_force()
            app.rename()
            win = next(c for c in app.winfo_children() if isinstance(c,tk.Toplevel))
            next(c for c in win.winfo_children() if c.winfo_class()=="TCombobox").set("B")
            win.winfo_children()[-1].invoke()
            app.update()
            assert [x[2] for x in app.items]==["B","B"]
            app.revert(app.undo_stack,app.redo_stack)
            assert [x[2] for x in app.items]==["A","B"]
            app.player.seek(2)
        finally:
            app.close()
        app = Library(folder/"demo.db")
        try:
            assert app.fid==1 and app.player.position==2
            print("merge undo reopen OK")
        finally:
            app.close()


if __name__=="__main__":
    run()
