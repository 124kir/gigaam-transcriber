"""Local audio archive. No model imports on startup."""
import json
import os
import diarization as diar
import queue
import subprocess
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path

import catalog as cat
import timeline
import worker

import browse
from browse import STATES
from exports import format_vtt_time, export_json, export_srt, export_vtt, export_docx


def button(parent, text, action):
    widget = ttk.Button(parent,text=text,command=action)
    widget.pack(side="left",padx=3,pady=4)
    return widget


def bar(parent):
    frame = ttk.Frame(parent)
    frame.pack(fill="x")
    return frame


def tree(parent, headers):
    frame = ttk.Frame(parent)
    frame.pack(fill="both",expand=True)
    view = ttk.Treeview(frame,columns=list(headers),show="headings")
    scroll = ttk.Scrollbar(frame,command=view.yview)
    view.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right",fill="y")
    view.pack(fill="both",expand=True)
    for name,width in headers.items():
        view.heading(name,text=name)
        view.column(name,width=width,minwidth=40)
    return view


def stamp(value):
    return "без метки" if value is None else format_vtt_time(value)


from reading import Reading

class Library(Reading,tk.Tk):
    def __init__(self, path):
        if os.name=="nt":
            import ctypes
            ctypes.windll.user32.SetProcessDPIAware()
        super().__init__()
        self.title("Аудиоархив   /   GigaAM")
        self.path = path
        path.parent.mkdir(parents=True,exist_ok=True)
        if __import__("os").name=="nt":
            import msvcrt
            self.guard = open(str(path)+".lock","a+b")
            self.guard.seek(0)
            try:
                msvcrt.locking(self.guard.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:
                self.guard.close()
                messagebox.showwarning("Аудиоархив","Эта библиотека уже открыта")
                self.destroy()
                raise SystemExit(1)
        self.db = cat.connect(path)
        worker.recover(self.db)
        self.events = queue.Queue()
        self.stop = threading.Event()
        self.paused = threading.Event()
        self.busy = False
        self.fid = None
        self.geometry(self.pref("geometry","1190x680"))
        self.minsize(990,570)
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Treeview",rowheight=29,font=("Segoe UI",10))
        style.configure("Treeview.Heading",font=("Segoe UI",10,"bold"))
        style.map("Treeview",background=[("selected","#175c91")])
        style.configure(".",background="#eff3f9",foreground="#193854",font=("Segoe UI",10))
        style.configure("TButton",background="#ffffff",borderwidth=0,padding=(6,5))
        style.map("TButton",background=[("active","#cee6ff")])
        style.configure("Treeview",fieldbackground="#ffffff",background="#ffffff",borderwidth=0)
        style.map("Treeview",foreground=[("selected","white")],background=[("selected","#175c91")])
        style.configure("TNotebook.Tab",padding=(12,5))
        style.map("TNotebook.Tab",background=[("selected","#ffffff")])
        self.configure(padx=10,pady=8,bg="#eff3f9")
        self.dark = tk.BooleanVar(value=self.pref("dark","0")=="1")
        self.page = 0
        self.filters = json.loads(self.pref("advanced","{}"))
        nav = bar(self)
        ttk.Label(nav,text="Аудиоархив",font=("Segoe UI",16,"bold")).pack(side="left",padx=8)
        button(nav,"+ Папка",self.add)
        button(nav,"Сканировать",self.scan)
        button(nav,"Папки",self.roots)
        button(nav,"Очередь",self.jobs)
        button(nav,"Копия базы",self.backup)
        ttk.Checkbutton(nav,text="Тёмная тема",variable=self.dark,command=lambda:browse.theme(self)).pack(side="right")
        nav = bar(self)
        self.model = tk.StringVar(value=self.pref("model","v4_ctc" if (worker.ENGINE.parent/"weights/v4_ctc.ckpt").exists() else "v2_rnnt"))
        ttk.Combobox(nav,textvariable=self.model,values=worker.MODELS,state="readonly",width=15).pack(side="left",padx=6)
        button(nav,"Обновить GigaAM",self.update_engine)
        self.cpu = tk.BooleanVar(value=self.pref("cpu","0")=="1")
        ttk.Checkbutton(nav,text="CPU",variable=self.cpu).pack(side="left")
        self.health = ttk.Label(nav)
        self.health.pack(side="left",padx=8)
        self.model.trace_add("write",self.health_check)
        self.health_check()
        find = bar(self)
        ttk.Label(find,text="Поиск по архиву",padding=(8,0)).pack(side="left")
        self.query = ttk.Entry(find)
        self.query.pack(side="left",expand=True,fill="x",padx=5)
        self.query.bind("<Return>",lambda e:self.search())
        self.bind("<Control-f>",lambda e:self.query.focus_set())
        self.morph = tk.BooleanVar(value=(worker.HOME/".engines"/"morph").is_dir())
        ttk.Checkbutton(find,text="Словоформы",variable=self.morph).pack(side="left")
        from local_vectors import DEFAULT
        self.embedding = tk.StringVar(value=self.pref("embedding","") or DEFAULT)
        self.use_vectors = tk.BooleanVar(value=self.pref("hybrid","0")=="1")
        ttk.Checkbutton(find,text="По смыслу",variable=self.use_vectors).pack(side="left")
        button(find,"Найти",self.search)
        button(find,"Хронология",self.chronology)
        button(find,"ИИ и поручения",self.ai_panel)
        self.find = find
        self.status = tk.StringVar(value="Добавьте папку с записями")
        ttk.Label(self,textvariable=self.status).pack(side="bottom",fill="x",pady=6)
        pane = ttk.Panedwindow(self,orient="horizontal")
        pane.pack(fill="both",expand=True)
        left = ttk.Frame(pane)
        self.right = ttk.Frame(pane)
        pane.add(left,weight=2)
        pane.add(self.right,weight=3)
        filters = bar(left)
        ttk.Label(filters,text="Фильтр ").pack(side="left")
        self.filter = tk.StringVar(value=self.pref("filter",""))
        ttk.Entry(filters,textvariable=self.filter,width=19).pack(side="left",fill="x",expand=True)
        self.filter.trace_add("write",self.filter_change)
        button(filters,"Выбранные",self.selected)
        button(filters,"Все новые",self.new)
        self.stats = ttk.Label(left)
        self.stats.pack(fill="x",pady=5)
        paging = bar(left)
        button(paging,"Фильтры",self.more_filters)
        button(paging,"‹",lambda:self.turn_page(-1))
        self.pages = ttk.Label(paging)
        self.pages.pack(side="left",padx=5)
        button(paging,"›",lambda:self.turn_page(1))
        self.files = tree(left,{"Запись":135,"Состояние":100,"Длина":78,"МБ":44,"Дата":78})
        self.files.bind("<<TreeviewSelect>>",self.choose)
        self.sort = "title"
        for label,key in zip(("Запись","Состояние","Длина","МБ","Дата"),("title","state","duration","size","stamp")):
            self.files.heading(label,command=lambda k=key:self.order(k))
        self.title_label = ttk.Label(self.right,text="Выберите запись",font=("Segoe UI",13,"bold"),width=32)
        self.title_label.pack(fill="x",padx=6,pady=5)
        self.tools = bar(self.right)
        button(self.tools,"Свойства",self.metadata)
        button(self.tools,"В проводнике",self.locate)
        button(self.tools,"Экспорт",self.export)
        self.tabs = ttk.Notebook(self.right)
        self.tabs.pack(expand=True,fill="both")
        self.lines = ttk.Frame(self.tabs)
        self.tabs.add(self.lines,text="Расшифровка")
        self.text = tk.Text(self.lines,wrap="word",width=45,height=10,font=("Segoe UI",11),padx=12,pady=8)
        scroll = ttk.Scrollbar(self.lines,command=self.text.yview)
        scroll.pack(side="right",fill="y")
        self.text.configure(yscrollcommand=scroll.set)
        self.text.pack(fill="both",expand=True)
        self.summary = tk.Text(self.tabs,width=40,height=8,wrap="word",state="disabled")
        self.tabs.add(self.summary,text="Сводка")
        speakers = ttk.Frame(self.tabs)
        self.tabs.add(speakers,text="Спикеры")
        options = bar(speakers)
        self.diar_model = tk.StringVar(value=diar.LOCAL)
        ttk.Combobox(options,textvariable=self.diar_model,values=[diar.LOCAL,diar.PYANNOTE],width=32,state="readonly").pack(side="left")
        self.count = tk.IntVar(value=0)
        ttk.Label(options,text=" Голосов (0 = авто) ").pack(side="left")
        ttk.Spinbox(options,from_=0,to=50,width=3,textvariable=self.count).pack(side="left")
        button(options,"Разделить",self.diarize)
        self.diar_state = ttk.Label(speakers,wraplength=505,padding=6)
        self.diar_state.pack(fill="x")
        self.turns = tree(speakers,{"Начало":110,"Конец":110,"Голос":150})
        self.turns.bind("<Double-Button-1>",lambda e:self.go(self.fid,self.spans[int(self.turns.selection()[0])][0]) if self.turns.selection() else None)
        self.setup_reader(bar,button)
        browse.theme(self)
        self.bind("<F3>",lambda e:self.next_text())
        button(self.tools,"Найти в тексте",self.next_text)
        self.refresh()
        last = self.pref("last_file","")
        if last.isdigit() and self.db.execute("select 1 from files where id=?",(last,)).fetchone():
            self.show(int(last))
        self.protocol("WM_DELETE_WINDOW",self.close)
        self.queue_worker = threading.Thread(target=worker.run,args=(path,self.stop,self.paused,self.events),daemon=True)
        self.queue_worker.start()
        self.after(250,self.poll)
        self.snapshot = {}
        self.watch = tk.BooleanVar(value=self.pref("watch","0")=="1")
        self.autorun = tk.BooleanVar(value=self.pref("autorun","0")=="1")
        self.after(2000,self.monitor)

    def diarize(self):
        if not self.fid:
            return messagebox.showinfo("Спикеры","Выберите запись")
        model = self.diar_model.get()
        if model==diar.PYANNOTE and not os.getenv("HF_TOKEN"):
            return messagebox.showinfo("Доступ к pyannote",diar.ACCESS)
        if model==diar.LOCAL and not diar.WEIGHTS.exists():
            if messagebox.askyesno("WeSpeaker","Скачать проверяемую модель с Hugging Face (27 МБ)?"):
                self.task(lambda db:diar.install())
            return
        if self.db.execute("select 1 from jobs where file=? and state in ('queued','running')",(self.fid,)).fetchone():
            raise ValueError("Для этой записи уже есть задание")
        worker.enqueue(self.db,[self.fid],model,"cpu" if self.cpu.get() else "auto",self.count.get())
        self.refresh_turns()

    def refresh_turns(self):
        self.turns.delete(*self.turns.get_children())
        self.spans = self.db.execute("""select start,end,speaker from turns t join files f
            on t.file=f.id and t.digest=f.digest where f.id=? order by start""",(self.fid,)).fetchall()
        for i,(a,b,label) in enumerate(self.spans):
            self.turns.insert("","end",iid=str(i),values=(stamp(a),stamp(b),label))
        job = self.db.execute("""select state,model,error from jobs where file=? and stage='diar'
            order by id desc limit 1""",(self.fid,)).fetchone()
        status = "Нет диаризации" if not job else f"{job[1]} · {STATES.get(job[0],job[0])} · {job[2] or ''}"
        self.diar_state.configure(text=f"{status}  Интервалов: {len(self.spans)}. WeSpeaker группирует готовые реплики. Метки голосов требуют проверки.")

    def monitor(self):
        self.after(60000,self.monitor)
        if self.watch.get() and not self.busy:
            self.scan()

    def report_callback_exception(self,kind,value,tb):
        messagebox.showerror("Аудиоархив",str(value),parent=self)

    def pref(self,key,default):
        row = self.db.execute("select value from prefs where key=?",(key,)).fetchone()
        return row[0] if row else default

    def close(self):
        if self.busy and not messagebox.askyesno("Фоновая операция","Завершить работу до окончания операции?"):
            return
        self.stop.set()
        self.queue_worker.join(timeout=2)
        self.remember()
        if self.player:
            self.player.close()
        with self.db:
            self.db.executemany("insert or replace into prefs values(?,?)",
                                [("last_file",str(self.fid or "")),("dark",str(int(self.dark.get()))),("advanced",json.dumps(self.filters)),("geometry",self.geometry()),("filter",self.filter.get()),("model",self.model.get()),("cpu",str(int(self.cpu.get()))),("hybrid",str(int(self.use_vectors.get()))),("embedding",self.embedding.get())])
        self.db.close()
        if hasattr(self,"guard"):
            self.guard.close()
        self.destroy()

    def task(self,action):
        if self.busy:
            self.status.set("Дождитесь окончания операции")
            return
        self.busy = True
        self.status.set("Выполняется…")
        def background():
            db = None
            try:
                db = cat.connect(self.path)
                self.events.put(("result",action(db)))
            except Exception as exc:
                self.events.put(("error",str(exc)))
            finally:
                if db:
                    db.close()
        threading.Thread(target=background,daemon=True).start()

    def progress(self,message):
        self.events.put(("progress",message))

    def poll(self):
        self.after(250,self.poll)
        while not self.events.empty():
            kind,data = self.events.get()
            if kind=="progress":
                self.status.set(data)
                continue
            if kind=="started":
                self.refresh()
                if self.fid:
                    self.refresh_turns()
                continue
            if kind!="changed":
                self.busy = False
            if kind=="error":
                self.status.set(data)
            elif callable(data):
                self.status.set("Готово")
                data()
            else:
                self.status.set(data or "Готово")
                self.refresh()
                if self.fid:
                    self.show(self.fid)

    def add(self):
        path = filedialog.askdirectory()
        if path:
            from migration import preview
            root = str(Path(path))
            def review(db):
                rows = preview(db,root)
                return lambda:self.preview(root,rows)
            self.task(review)

    def preview(self,root,rows):
        win = tk.Toplevel(self)
        win.title("Предпросмотр импорта")
        ttk.Label(win,text=f"{root}   •   {len(rows)} записей",padding=8).pack()
        actions = bar(win)
        table = tree(win,{"Файл":320,"Состояние":150,"Копии":110,"Действие":180})
        for row in rows:
            table.insert("","end",values=row)
        def confirm():
            if self.busy:
                return
            with self.db:
                self.db.execute("insert or ignore into roots values(?,1,'')",(root,))
            win.destroy()
            self.scan()
        button(actions,"Добавить и импортировать",confirm)
        button(actions,"Отмена",win.destroy)

    def move_root(self,old):
        from migration import relocate
        target = filedialog.askdirectory()
        if target:
            def confirm(count):
                if messagebox.askyesno("Смена пути",f"Совпали SHA-256 для {count} файлов. Изменить только пути в базе?"):
                    def apply(db):
                        relocate(db,old,target,True)
                        return "Пути обновлены"
                    self.task(apply)
            def review(db):
                count = relocate(db,old,target)
                return lambda:confirm(count)
            self.task(review)

    def roots(self):
        win = tk.Toplevel(self)
        win.title("Наблюдаемые папки")
        def configure_watch():
            if self.autorun.get() and not messagebox.askyesno("Автообработка","Автоматически обрабатывать все новые записи выбранной моделью? При первом запуске возможна загрузка весов.",parent=win):
                self.autorun.set(False)
            if self.autorun.get():
                self.watch.set(True)
            with self.db:
                self.db.executemany("insert or replace into prefs values(?,?)",
                    [("watch",str(int(self.watch.get()))),("autorun",str(int(self.autorun.get())))])
        ttk.Checkbutton(win,text="Сканировать раз в минуту",variable=self.watch,command=configure_watch).pack()
        ttk.Checkbutton(win,text="Автообработка новых файлов после двух проверок",variable=self.autorun,command=configure_watch).pack()
        for path,deep,exclude in self.db.execute("select * from roots"):
            line = bar(win)
            ttk.Label(line,text=path).pack(side="left")
            recursive = tk.IntVar(value=deep)
            ttk.Checkbutton(line,text="Вложенные",variable=recursive).pack(side="left")
            omit = tk.StringVar(value=exclude)
            ttk.Entry(line,textvariable=omit).pack(side="left")
            def apply(p=path,r=recursive,e=omit,remove=False):
                with self.db:
                    if remove:
                        self.db.execute("delete from roots where path=?",(p,))
                    else:
                        self.db.execute("update roots set deep=?,exclude=? where path=?",(r.get(),e.get(),p))
                win.destroy()
            button(line,"Сохранить",apply)
            button(line,"Сменить путь",lambda p=path:(win.destroy(),self.move_root(p)))
            button(line,"Не наблюдать",lambda fn=apply:fn(remove=True))
        ttk.Label(win,text="Исключения вводите через ;  •  Удаление из наблюдения сохраняет записи").pack()

    def scan(self):
        automatic = self.autorun.get()
        device = "cpu" if self.cpu.get() else "auto"
        model = self.model.get()
        def work(db):
            errors = []
            for root in db.execute("select * from roots").fetchall():
                try:
                    cat.scan(db,*root,progress=self.progress,stop=self.stop)
                except OSError as exc:
                    errors.append(str(exc))
            if automatic:
                self.snapshot,eligible = worker.stable_files(db,self.snapshot)
                valid = {row[0] for row in db.execute("select id from files where probe_error is null")}
                worker.enqueue(db,[fid for fid in eligible if fid in valid],model,device)
            return " • ".join(errors) or "Сканирование завершено"
        self.task(work)

    def ai_panel(self):
        import assistant as ai
        win = tk.Toplevel(self)
        win.title("Локальная Ollama • проверяйте классификацию по цитатам")
        model = tk.StringVar(value=self.pref("ollama","qwen2.5:14b"))
        template = tk.StringVar(value="Совещание")
        question = tk.StringVar(value=self.query.get())
        ttk.Label(win,text="Модель Ollama").pack(anchor="w")
        choice = ttk.Combobox(win,textvariable=model,width=55)
        choice.pack(fill="x")
        def fetch(db):
            names = ai.models()
            return lambda:choice.configure(values=names) if win.winfo_exists() else None
        ttk.Button(win,text="Обновить список",command=lambda:self.task(fetch)).pack()
        ttk.Label(win,text="Шаблон или собственный запрос к открытой записи").pack(anchor="w")
        ttk.Combobox(win,textvariable=template,values=ai.TEMPLATES).pack(fill="x")
        from embedding_models import MODELS
        embedding = self.embedding
        ttk.Label(win,text="Модель поиска • ONNX или имя локальной модели Ollama").pack()
        ttk.Combobox(win,textvariable=embedding,values=list(MODELS)).pack(fill="x")
        ttk.Checkbutton(win,text="По смыслу + FTS5",variable=self.use_vectors).pack()
        def index():
            from semantic import build
            selected = embedding.get().strip()
            def compute(db):
                with worker.RESOURCE:
                    return build(db,selected,self.stop,self.progress)
            if selected:
                self.task(compute)
        ttk.Button(win,text="Дополнить смысловой индекс",command=index).pack()
        def ask(file,scope=None):
            task = template.get() if file else question.get()
            if not task.strip():
                return messagebox.showinfo("Обзор","Введите вопрос для анализа",parent=win)
            name = model.get()
            emb = embedding.get().strip() if self.use_vectors.get() else ""
            morph = self.morph.get()
            with self.db:
                self.db.executemany("insert or replace into prefs values(?,?)",[("embedding",emb),("ollama",name)])
            def work(db):
                report = []
                with worker.RESOURCE:
                    result = ai.analyze(db,name,task,file,morph,emb,scope=scope,report=report,
                                        stop=self.stop,progress=self.progress)
                def present():
                    if file and self.fid==file:
                        self.show(file)
                    self.results(result,report[0])
                return present
            if self.busy:
                return messagebox.showinfo("Операция","Дождитесь окончания операции")
            win.destroy()
            self.task(work)
        ttk.Button(win,text="Сводка с цитатами",command=lambda:ask(self.fid),
                   state="normal" if self.fid else "disabled").pack()
        ttk.Label(win,text="Вопрос по архиву • поиск по словам вопроса").pack(anchor="w")
        ttk.Combobox(win,textvariable=question,values=[
            "Какие поручения были даны за месяц?",
            "Какие решения изменились? Найди исходные и новые решения.",
            "Что обсуждалось по договору?",
            "Какие вопросы повторяются на совещаниях?",
            "Какие обязательства остались невыполненными? Ищи также свидетельства исполнения."
        ]).pack(fill="x")
        ttk.Button(win,text="Найти факт · до 20 реплик",command=lambda:ask(None)).pack()
        ttk.Button(win,text="Обзор по группам · выбрать период и источники",
                   command=lambda:self.chronology(lambda scope:ask(None,scope),win)).pack()
        ttk.Button(win,text="Поручения архива",command=self.tasks).pack()
        ttk.Button(win,text="История анализов",command=self.analysis_history).pack()

    def analysis_history(self):
        win = tk.Toplevel(self)
        win.title("История анализов • UTC")
        table = tree(win,{"Дата":160,"Запись":180,"Версия":65,"Модель":140,"Запрос":300})
        for row in self.db.execute("""select h.id,h.created,coalesce(title,'Архив'),h.rev,
                json_extract(payload,'$.model'),json_extract(payload,'$.task')
                from analyses h left join files f on h.file=f.id order by h.id desc"""):
            table.insert("","end",iid=str(row[0]),values=tuple(v or "—" for v in row[1:]))
        detail = tk.Text(win,height=10,wrap="word")
        detail.pack(fill="both",expand=True)
        def select(event):
            if not table.selection():
                return
            data = json.loads(self.db.execute("select payload from analyses where id=?",table.selection()).fetchone()[0])
            detail.configure(state="normal")
            detail.delete("1.0","end")
            detail.insert("end",data.get("summary",""))
            for r in data["items"]:
                detail.insert("end",f"{stamp(r.get('a'))}   {r['kind']}   {r['quote']}\n")
            detail.configure(state="disabled")
        table.bind("<<TreeviewSelect>>",select)

    def tasks(self):
        from register import register
        register(self,tree,button,bar)

    def search(self):
        from lookup import lookup
        query = self.query.get().strip()
        morph = self.morph.get()
        emb = self.embedding.get().strip() if self.use_vectors.get() else ""
        if query:
            def work(db):
                if emb and not query.startswith('"'):
                    from semantic import build
                    try:
                        build(db,emb,self.stop,self.progress)
                        results = lookup(db,query,morph,emb,30)
                    except (ValueError,RuntimeError,OSError,ImportError) as exc:
                        reason = str(exc)
                        results = lookup(db,query,morph)
                        def fallback():
                            self.status.set("Поиск по словам • "+reason)
                            self.results(results)
                        return fallback
                else:
                    results = lookup(db,query,morph)
                return lambda:self.results(results)
            self.task(work)

    def chronology(self,callback=None,parent=None):
        win = tk.Toplevel(parent or self)
        win.title("Обзор · два прохода Ollama" if callback else "Хронология по словам")
        win.grab_set()
        fields = {}
        for key,label in (("topic","Слова темы"),("start","С даты записи (ГГГГ-ММ-ДД)"),
                          ("end","По дату включительно"),("folder","Папка с подпапками"),
                          ("tag","Тег"),("speaker","Спикер")):
            ttk.Label(win,text=label).pack(anchor="w")
            fields[key] = tk.StringVar(value=self.query.get() if key=="topic" and not callback else "")
            ttk.Entry(win,textvariable=fields[key],width=55).pack(fill="x")
        def folder():
            path = filedialog.askdirectory(parent=win)
            if path:
                fields["folder"].set(path)
        ttk.Button(win,text="Выбрать папку",command=folder).pack()
        ttk.Label(win,text="Пустые поля включают все тексты. Период исключает записи без даты.").pack()
        def apply():
            scope = {k:v.get().strip() for k,v in fields.items()}
            scope["morph"] = self.morph.get()
            try:
                start,end = timeline.day(scope["start"]),timeline.day(scope["end"])
                if start and end and start>end:
                    raise ValueError()
            except ValueError:
                return messagebox.showerror("Период","Проверьте даты ГГГГ-ММ-ДД и порядок границ",parent=win)
            win.destroy()
            if callback:
                return callback(scope)
            def work(db):
                rows = timeline.sources(db,**scope)
                hits = [(h["file"],h["a"],timeline.label(h),h["speaker"],h["body"]) for h in rows]
                return lambda:self.results(hits,"Хронология · текущие тексты · событий "+str(len(hits)))
            self.task(work)
        ttk.Button(win,text="Начать обзор" if callback else "Показать события",command=apply).pack()

    def results(self,hits,summary=""):
        if not hits:
            return messagebox.showinfo("Поиск",summary+"\nСовпадений нет")
        win = tk.Toplevel(self)
        win.title("Источники • двойной щелчок для перехода")
        if summary:
            ttk.Label(win,text=summary,wraplength=850).pack(fill="x")
        table = tree(win,{"Запись":300,"Время":120,"Источник":120,"Фрагмент":480})
        for i,(fid,pos,title,speaker,body) in enumerate(hits):
            table.insert("","end",iid=str(i),values=(title,stamp(pos),speaker,body))
        def export_hits():
            from register import export_table
            path = filedialog.asksaveasfilename(defaultextension=".csv",filetypes=[("CSV","*.csv"),("Excel","*.xlsx")])
            if path:
                export_table(path,["Запись","Метка","Источник","Текст"],[(title,stamp(pos),speaker,body) for _,pos,title,speaker,body in hits])
        ttk.Button(win,text="Экспорт результатов",command=export_hits).pack()
        detail = ttk.Label(win,wraplength=850,padding=10)
        detail.pack(fill="x")
        def select(event):
            if table.selection():
                row = hits[int(table.selection()[0])]
                detail.configure(text=row[2]+" · "+row[3]+"\n"+row[4][:1500])
        def open_hit(event):
            if table.selection():
                self.go(*hits[int(table.selection()[0])][:2])
                win.destroy()
        table.bind("<<TreeviewSelect>>",select)
        ttk.Button(win,text="Открыть источник",command=lambda:open_hit(None)).pack()
        table.bind("<Double-Button-1>",open_hit)
        table.bind("<Return>",open_hit)

    def backup(self):
        name = filedialog.asksaveasfilename(defaultextension=".db")
        if name:
            self.task(lambda db: cat.backup(db,name))

    def update_engine(self):
        if worker.ENGINE.is_dir():
            messagebox.showinfo("GigaAM","Движок v3/v4 установлен. Выберите модель в списке.")
        elif messagebox.askyesno("GigaAM","Загрузить код GigaAM и ONNX из GitHub и PyPI в отдельную папку?"):
            def install(db):
                subprocess.run(["powershell.exe","-NoProfile","-File",str(worker.HOME/"update_gigaam.ps1")],
                               creationflags=subprocess.CREATE_NO_WINDOW,check=True)
                return "Движок v3/v4 установлен"
            self.task(install)

    def order(self,key):
        self.sort = key+" desc" if self.sort==key else key
        self.refresh()

    def health_check(self,*args):
        model = self.model.get()
        ready = worker.ENGINE.is_dir() and all((worker.ENGINE.parent/"weights"/(m+".ckpt")).exists() for m in (model,"vad"))
        weights = "Веса на диске" if ready else "Проверьте доступ к весам"
        self.health.configure(text=weights+"   •   "+("HF_TOKEN задан" if os.getenv("HF_TOKEN") else "pyannote без доступа"))

    def filter_change(self,*args):
        self.page = 0
        self.refresh()

    def turn_page(self,step):
        self.page = max(0,min(self.page+step,self.page_count-1))
        self.refresh()

    def more_filters(self):
        win = tk.Toplevel(self)
        win.title("Фильтры • даты ГГГГ-ММ-ДД")
        fields = {}
        for label in browse.FILTERS:
            row = bar(win)
            ttk.Label(row,text=label,width=13).pack(side="left",padx=6)
            value = tk.StringVar(value=self.filters.get(label,""))
            ttk.Entry(row,textvariable=value,width=42).pack(side="left",pady=3)
            fields[label] = value
        star = tk.BooleanVar(value=self.filters.get("star",False))
        ttk.Checkbutton(win,text="Только избранное",variable=star).pack()
        def apply(reset=False):
            new = {} if reset else dict({k:v.get() for k,v in fields.items()},star=star.get())
            try:
                browse.page(self.db,new,"",self.sort,0)
            except ValueError:
                return messagebox.showwarning("Фильтры","Проверьте даты и длительность",parent=win)
            self.filters = new
            self.filter_change()
            win.destroy()
        button(win,"Применить",apply)
        button(win,"Сбросить",lambda:apply(True))

    def next_text(self):
        if not self.fid:
            return
        from tkinter.simpledialog import askstring
        word = askstring("Навигация","Фрагмент текста или имя",initialvalue=getattr(self,"last_word",""))
        if not word:
            return
        start = (self.selected_row+1) if word==getattr(self,"last_word",None) else 0
        self.last_word = word
        for offset in range(len(self.items)):
            i = (start+offset)%len(self.items)
            a,b,s,t = self.items[i]
            if word.casefold() in (s+" "+t).casefold():
                self.tabs.select(self.lines)
                self.selected_row = i
                self.text.see(self.text.tag_ranges(f"row{i}")[0])
                if a is not None:
                    self.jump(a)
                return
        self.status.set("Совпадений нет")

    def refresh(self):
        from datetime import datetime
        data,self.page = browse.page(self.db,self.filters,self.filter.get(),self.sort,self.page)
        selected = self.files.selection()
        self.files.delete(*self.files.get_children())
        matches = data[0]["matches"] if data else 0
        self.page_count = max(1,(matches+browse.PAGE-1)//browse.PAGE)
        self.pages.configure(text=f"{self.page+1} / {self.page_count}   •   Найдено {matches}")
        self.stats.configure(text=browse.statistics(self.db))
        for r in data:
            title = ("★ " if r["star"] else "")+r["title"]+(" · дубль" if r["copies"]>1 else "")
            date = datetime.fromtimestamp(r["stamp"]/1e9).strftime("%d.%m.%y") if r["stamp"] else "—"
            duration = browse.clock(r["duration"]) if r["duration"] else "—"
            self.files.insert("","end",iid=str(r["id"]),values=(title,r["status"],duration,round((r["size"] or 0)/1048576,1),date))

        visible = [i for i in selected if self.files.exists(i)]
        if visible:
            self.files.selection_set(visible)

    def selected(self):
        ids = list(self.files.selection())
        if ids:
            self.queue_files(ids)

    def new(self):
        self.queue_files([r[0] for r in self.db.execute("select id from files where rev=0 and state='Новая' and probe_error is null")])

    def queue_files(self,ids):
        model = self.model.get()
        if model.startswith(("v3","v4")) and not worker.ENGINE.exists():
            return self.update_engine()
        if ids and messagebox.askyesno("Обработка",f"{model} · записей {len(ids)}. При первом запуске могут загружаться крупные веса. Предыдущий текст останется в истории. Продолжить?"):
            worker.enqueue(self.db,ids,model,"cpu" if self.cpu.get() else "auto")
            self.refresh()

    def jobs(self):
        win = tk.Toplevel(self)
        win.title("Очередь и история")
        line = bar(win)
        table = tree(win,{"Запись":190,"Модель":195,"Статус":105,"Приоритет":90,"Ошибка":360})
        def reload():
            if win.winfo_exists():
                sel = table.selection()
                table.delete(*table.get_children())
                for r in self.db.execute("select j.id,title,model||coalesce(' · '||(select value from prefs where key='engine:'||j.id and j.stage='asr'),''),j.state,priority,error from jobs j join files on file=files.id order by j.priority desc,j.id desc"):
                    table.insert("","end",iid=str(r[0]),values=(r[1],r[2],STATES.get(r[3],r[3]),r[4],r[5] or ""))
                table.selection_set(sel)
                win.after(1200,reload)
        def cancel():
            with self.db:
                self.db.executemany("update jobs set state='cancelled' where id=? and state in ('queued','running')",[(i,) for i in table.selection()])
            self.refresh()
        button(line,"Пауза после текущей",self.paused.set)
        button(line,"Продолжить",self.paused.clear)
        button(line,"Отменить",cancel)
        def priority(delta):
            with self.db:
                self.db.executemany("update jobs set priority=priority+? where id=? and state='queued'",[(delta,i) for i in table.selection()])
        button(line,"Приоритет +",lambda:priority(1))
        button(line,"Приоритет −",lambda:priority(-1))
        button(line,"Повторить этап",lambda:worker.resume(self.db,table.selection()))
        reload()

    def choose(self,event):
        if self.files.selection() and int(self.files.selection()[0])!=self.fid:
            self.show(int(self.files.selection()[0]))

    def show(self,fid):
        switched = self.fid != fid
        if switched:
            self.remember()
        self.fid = fid
        old_path = self.record["path"] if not switched else None
        self.record = self.db.execute("select * from files where id=?",(fid,)).fetchone()
        switched = switched or self.record["path"]!=old_path
        self.title_label.configure(text=self.record["title"])
        if not self.busy:
            self.status.set(self.record["probe_error"] or self.record["path"])
        self.items = cat.current(self.db,fid)
        self.selected_row = 0 if switched else min(self.selected_row,max(0,len(self.items)-1))
        self.summary.configure(state="normal")
        self.summary.delete("1.0","end")
        self.summary.insert("end",self.record["summary"] or "Сводка отсутствует")
        self.summary.configure(state="disabled")
        self.render()
        self.refresh_turns()
        if switched:
            self.open_media()

    def locate(self):
        if self.fid:
            subprocess.Popen(["explorer.exe","/select,",self.record["path"]])

    def metadata(self):
        if not self.fid:
            return
        win = tk.Toplevel(self)
        win.title("Свойства")
        win.grab_set()
        ttk.Label(win,text=self.record["path"],wraplength=550).pack()
        ttk.Label(win,text=f"Версия {self.record['rev']}   •   {self.record['state']}   •   {stamp(self.record['duration'])}").pack()
        if self.record["probe_error"]:
            ttk.Label(win,text=self.record["probe_error"]).pack()
        if self.record["digest"]:
            ttk.Label(win,text="SHA-256 "+self.record["digest"],wraplength=550).pack()
        fields = {}
        for key,label in (("title","Название"),("tags","Теги"),("notes","Заметки")):
            ttk.Label(win,text=label).pack()
            fields[key] = tk.StringVar(value=self.record[key])
            ttk.Entry(win,textvariable=fields[key],width=65).pack()
        key = f"recorded:{self.fid}"
        recorded = tk.StringVar(value=self.pref(key,""))
        ttk.Label(win,text="Дата записи ГГГГ-ММ-ДД · пусто, если неизвестна").pack()
        ttk.Entry(win,textvariable=recorded).pack()
        star = tk.IntVar(value=self.record["star"])
        ttk.Checkbutton(win,text="Избранное",variable=star).pack()
        def apply():
            try:
                value = timeline.day(recorded.get())
            except ValueError:
                return messagebox.showerror("Дата","Укажите дату ГГГГ-ММ-ДД или очистите поле",parent=win)
            with self.db:
                self.db.execute("insert or replace into prefs values(?,?)",(key,value))
                self.db.execute("update files set title=?,tags=?,notes=?,star=? where id=?",
                                (*[v.get() for v in fields.values()],star.get(),self.fid))
            win.destroy()
            self.refresh()
            self.show(self.fid)
        button(win,"Сохранить",apply)

    def export(self):
        if not self.fid or not self.items:
            return
        name = filedialog.asksaveasfilename(defaultextension=".txt",filetypes=[(x,"*."+x) for x in ("txt","md","json","srt","vtt","docx")])
        if not name:
            return
        text = "\n".join(((f"[{a}-{b}s] " if a is not None else "")+(s+" " if s else "")+t) for a,b,s,t in self.items)
        ext = Path(name).suffix.lower()
        fn = {".json":export_json,".srt":export_srt,".vtt":export_vtt,".docx":export_docx}.get(ext)
        if ext==".json":
            data = {"transcript":[dict(start=a,end=b,speaker=s,text=t) for a,b,s,t in self.items]}
            Path(name).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf8")
        elif fn:
            if not fn(text,name):
                raise ValueError("Экспорт не выполнен. Для субтитров нужны метки каждой реплики.")
        else:
            Path(name).write_text(text,encoding="utf8")


if __name__=="__main__":
    Library(worker.HOME/".archive"/"library.db").mainloop()
