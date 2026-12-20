"""Tk scaling proxy. No OS settings or user data touched."""
from pathlib import Path
import tempfile
from library import Library


def run():
    with tempfile.TemporaryDirectory(dir=".archive") as tmp:
        app = Library(Path(tmp)/"scale.db")
        try:
            app.geometry("1366x768")
            import tkinter.font as font
            fonts = [font.nametofont(n,root=app) for n in font.names(app)]
            sizes = [f.cget("size") for f in fonts]
            for factor in (1,1.25,1.5,2):
                app.tk.call("tk","scaling",factor*96/72)
                for f,size in zip(fonts,sizes):
                    f.configure(size=size)
                app.update()
                for row in (app.find,app.tools):
                    print(factor,row.winfo_width(),row.winfo_reqwidth(),
                          [w.cget("text") for w in row.winfo_children()
                           if w.winfo_class()=="TButton" and not w.winfo_ismapped()])
        finally:
            app.close()


if __name__=="__main__":
    run()
