import json
import tkinter as tk
from tkinter import ttk, simpledialog, messagebox
from player import Player, active
import catalog as cat
from exports import format_vtt_time


def clock(t):
    return format_vtt_time(t).split(".")[0]


class Reading:
    def setup_reader(self,bar,button):
        self.player = None
        self.focused = None
        self.auto = tk.BooleanVar(value=True)
        self.text.tag_configure("now",background="#caebff",foreground="#103a54")
        self.text.tag_configure("speaker",foreground="#186b8d",font=("Segoe UI",10,"bold"))
        self.text.bind("<Button-1>",self.follow)
        self.text.bind("<Button-3>",self.menu)
        self.undo_stack,self.redo_stack = [],[]
        self.bind("<Control-z>",lambda e:self.revert(self.undo_stack,self.redo_stack))
        self.bind("<Control-y>",lambda e:self.revert(self.redo_stack,self.undo_stack))
        self.text.bind("<Double-Button-1>",lambda e:self.edit())
        actions = bar(self.lines)
        button(actions,"Исправить",self.edit)
        button(actions,"Спикер",self.rename)
        button(actions,"Версии",self.history)
        ttk.Checkbutton(actions,text="Автопрокрутка",variable=self.auto).pack(side="right")
        button(self.tools,"Закладки",self.bookmarks)
        timeline = bar(self.right)
        self.time_label = ttk.Label(timeline,text="00:00:00 / —")
        self.time_label.pack(side="left")
        self.slider = ttk.Scale(timeline,to=1,command=lambda v:self.jump(float(v)))
        self.slider.pack(side="left",expand=True,fill="x",padx=5)
        controls = bar(self.right)
        for label,action in (("▶","play"),("Ⅱ","pause"),("■","stop")):
            ttk.Button(controls,text=label,width=3,command=lambda name=action:self.control(name)).pack(side="left")
        self.step = tk.StringVar(value="10")
        ttk.Button(controls,text="−",width=3,command=lambda:self.skip(-1)).pack(side="left")
        ttk.Combobox(controls,textvariable=self.step,values=(5,10,30),width=3,state="readonly").pack(side="left")
        ttk.Button(controls,text="+",width=3,command=lambda:self.skip(1)).pack(side="left")
        self.speed = tk.StringVar(value="1")
        ttk.Label(controls,text=" × ").pack(side="left")
        ttk.Combobox(controls,textvariable=self.speed,values=(.5,.75,1,1.25,1.5,1.75,2,2.5),state="readonly",width=4).pack(side="left")
        self.volume = tk.DoubleVar(value=75)
        ttk.Label(controls,text=" Звук ").pack(side="left")
        ttk.Scale(controls,variable=self.volume,to=100,length=70).pack(side="left")
        for var in (self.speed,self.volume):
            var.trace_add("write",self.level)
        button(controls,"+ Метка",self.mark)
        self.bind("<F5>",lambda e:self.control("play"))
        self.bind("<F6>",lambda e:self.control("pause"))
        self.bind("<Control-Left>",lambda e:self.skip(-1))
        self.bind("<Control-Right>",lambda e:self.skip(1))
        self.after(150,self.tick)

    def level(self,*args):
        if self.player:
            self.player.rate = float(self.speed.get())
            self.player.volume = int(self.volume.get())
            self.player.settings()

    def remember(self):
        if self.player and self.fid:
            with self.db:
                self.db.execute("update files set pos=? where id=?",(self.player.position,self.fid))

    def open_media(self):
        self.undo_stack.clear()
        self.redo_stack.clear()
        try:
            if not self.player:
                self.player = Player()
            self.player.open(self.record["path"],self.record["pos"])
            self.level()
        except (OSError,ValueError,RuntimeError,AttributeError) as exc:
            self.status.set(f"Для звука нужен VLC 3 x64. {exc}")

    def control(self,name):
        if self.player and self.fid:
            getattr(self.player,name)()
        else:
            self.status.set("Выберите запись. Для звука установите VLC 3 x64")

    def jump(self,pos):
        if self.player and self.fid:
            self.player.seek(pos)
            self.highlight(active(self.items,pos))

    def skip(self,direction):
        if self.player:
            self.jump(self.player.position+direction*int(self.step.get()))

    def tick(self):
        self.after(150,self.tick)
        if self.player and self.fid:
            try:
                self.player.tick()
            except RuntimeError as exc:
                self.status.set(str(exc))
                self.player.stop()
                return
            pos = self.player.position
            self.time_label.configure(text=f"{clock(pos)} / {clock(self.player.duration)}")
            self.slider.configure(to=max(1,self.player.duration),value=pos)
            self.highlight(active(self.items,pos))

    def highlight(self,index):
        if index==self.focused:
            return
        self.focused = index
        self.text.tag_remove("now","1.0","end")
        if index is not None:
            start,end = self.text.tag_ranges(f"row{index}")
            self.text.tag_add("now",start,end)
            if self.auto.get():
                self.text.see(start)

    def render(self):
        self.focused = None
        self.text.configure(state="normal")
        self.text.delete("1.0","end")
        if not self.items:
            self.text.insert("end","Текст отсутствует. Можно слушать запись или добавить её в очередь.")
        for i,(a,b,s,t) in enumerate(self.items):
            start = self.text.index("end-1c")
            self.text.insert("end",(format_vtt_time(a) if a is not None else "Без метки")+"   "+s+"\n","speaker")
            self.text.insert("end",t+"\n\n")
            self.text.tag_add(f"row{i}",start,"end-1c")
        self.text.configure(state="disabled")

    def follow(self,event):
        at = f"@{event.x},{event.y}"
        for tag in self.text.tag_names(at):
            if tag.startswith("row"):
                self.selected_row = int(tag[3:])
                a = self.items[self.selected_row][0]
                if a is not None:
                    self.jump(a)
                break

    def menu(self,event):
        self.follow(event)
        if not self.fid or not self.items:
            return
        menu = tk.Menu(self,tearoff=False)
        menu.add_command(label="Спикер / объединить голоса",command=self.rename)
        menu.add_command(label="Изменить",command=self.edit)
        menu.add_command(label="Объединить со следующей",command=self.merge)
        menu.add_command(label="Разделить реплику",command=self.split)
        menu.add_command(label="Поиск и замена",command=self.replace)
        menu.add_command(label="Отмена • Ctrl+Z",command=lambda:self.revert(self.undo_stack,self.redo_stack))
        menu.add_command(label="Повтор • Ctrl+Y",command=lambda:self.revert(self.redo_stack,self.undo_stack))
        menu.tk_popup(event.x_root,event.y_root)

    def merge(self):
        i = self.selected_row
        if i+1>=len(self.items):
            return
        a,b,s,t = self.items[i]
        x,y,name,text = self.items[i+1]
        if s!=name and not messagebox.askyesno("Разные спикеры","Оставить имя первой реплики?"):
            return
        if a is None or x is None:
            a,b = None,None
        else:
            a,b = min(a,x),max(b,y)
        self.change(self.items[:i]+[(a,b,s,t+" "+text)]+self.items[i+2:])

    def split(self):
        i = self.selected_row
        a,b,s,t = self.items[i]
        text = simpledialog.askstring("Разделить","Вставьте | в месте разделения",initialvalue=t)
        if not text or text.count("|")!=1:
            return
        left,right = text.split("|")
        mid = None
        if a is not None:
            mid = simpledialog.askfloat("Метка","Введите точную границу в секундах",minvalue=a,maxvalue=b)
            if mid is None:
                return
        self.change(self.items[:i]+[(a,mid,s,left.strip()),(mid,b,s,right.strip())]+self.items[i+1:])

    def replace(self):
        old = simpledialog.askstring("Поиск","Найти в этой записи")
        if old:
            count = sum(t.count(old) for _,_,_,t in self.items)
            if not count:
                return messagebox.showinfo("Поиск","Совпадений нет")
            new = simpledialog.askstring("Замена",f"Заменить все совпадения ({count}) на")
            if new is not None:
                self.change([(a,b,s,t.replace(old,new)) for a,b,s,t in self.items])

    def revert(self,source,destination):
        if source and self.focus_get()==self.text:
            previous = self.items
            self.change(source[-1],False)
            source.pop()
            destination.append(previous)

    def change(self,items,track=True):
        with self.db:
            cat.save(self.db,self.fid,items,"Правка",self.record["rev"])
        if track:
            self.undo_stack.append(self.items)
            self.redo_stack.clear()
        self.show(self.fid)

    def edit(self):
        if not self.fid or not self.items:
            return
        i = self.selected_row
        a,b,s,t = self.items[i]
        win = tk.Toplevel(self)
        win.title("Редактор реплики")
        win.grab_set()
        fields = []
        for label,value in zip(("Начало, с","Конец, с","Спикер","Текст"),(a,b,s,t)):
            ttk.Label(win,text=label).pack(anchor="w")
            v = tk.StringVar(value="" if value is None else str(value))
            fields.append(v)
            ttk.Entry(win,textvariable=v,width=70).pack()
        def apply():
            start,end,speaker,text = [v.get().strip() for v in fields]
            row = (float(start) if start else None,float(end) if end else None,speaker,text)
            self.change(self.items[:i]+[row]+self.items[i+1:])
            win.destroy()
        ttk.Button(win,text="Сохранить версию",command=apply).pack()

    def rename(self):
        if self.fid and self.items:
            old = self.items[self.selected_row][2]
            win = tk.Toplevel(self)
            win.title("Исправить спикера")
            win.grab_set()
            ttk.Label(win,text=f"Сейчас — {old or 'без подписи'}. Выберите голос или введите имя").pack()
            names = sorted({s for _,_,s,_ in self.items if s})
            target = ttk.Combobox(win,values=names)
            target.set(old)
            target.pack(fill="x")
            index = self.selected_row
            def apply(all_rows):
                name = target.get().strip()
                if not name or name==old:
                    return
                self.change([(a,b,name if (s==old if all_rows else i==index) else s,t)
                             for i,(a,b,s,t) in enumerate(self.items)])
                win.destroy()
                self.text.focus_set()
            ttk.Button(win,text="Только эта реплика",command=lambda:apply(False)).pack()
            if old:
                count = sum(s==old for _,_,s,_ in self.items)
                ttk.Button(win,text=f"Заменить во всей записи ({count})",command=lambda:apply(True)).pack()

    def history(self):
        if not self.fid:
            return
        win = tk.Toplevel(self)
        win.title("Восстановить как новую версию")
        win.grab_set()
        for rev,source,created in self.db.execute("select rev,source,created from versions where file=? order by rev desc",(self.fid,)):
            def restore(n=rev):
                data = self.db.execute("select data from versions where file=? and rev=?",(self.fid,n)).fetchone()[0]
                self.change(json.loads(data))
                win.destroy()
            ttk.Button(win,text=f"{rev}  ·  {created}  ·  {source[-50:]}",command=restore).pack(fill="x")

    def mark(self):
        if self.player and self.fid:
            pos = self.player.position
            label = simpledialog.askstring("Закладка",f"{clock(pos)}   Категория и комментарий")
            if label:
                with self.db:
                    self.db.execute("insert into marks(file,pos,label) values(?,?,?)",(self.fid,pos,label))

    def bookmarks(self):
        win = tk.Toplevel(self)
        win.title("Закладки архива")
        for file,pos,label,title in self.db.execute("select file,marks.pos,label,title from marks join files on file=files.id order by marks.id desc"):
            ttk.Button(win,text=f"{title}   {clock(pos)}   {label}",command=lambda f=file,p=pos:self.go(f,p)).pack(fill="x")

    def go(self,file,pos):
        self.show(file)
        self.tabs.select(self.lines)
        if pos is not None:
            self.jump(pos)
            self.control("play")
