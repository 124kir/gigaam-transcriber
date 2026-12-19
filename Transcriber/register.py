"""Manual review of tasks and spreadsheet-safe export."""
import csv
from datetime import datetime
import json
from pathlib import Path
import sys
import tkinter as tk
from tkinter import ttk, filedialog
from exports import format_vtt_time

HEADER = ["Задача","Ответственный","Срок","Статус","Комментарий","Запись","Дата файла","Метка"]


def safe(value):
    text = str(value)
    if text.lstrip().startswith(("=","+","-","@")) or text.startswith(("\t","\r","\n")):
        return "'"+text
    return text


def export_table(path,header,rows):
    data = [header]+[[safe(value) for value in row] for row in rows]
    if Path(path).suffix.lower()==".xlsx":
        sys.path.append(str(Path(__file__).parent/".engines"/"sheets"))
        from openpyxl import Workbook
        wb = Workbook()
        sheet = wb.active
        for line in data:
            sheet.append(line)
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        wb.save(path)
    else:
        with open(path,"w",newline="",encoding="utf-8-sig") as file:
            csv.writer(file,delimiter=";").writerows(data)


def records(db):
    seen = set()
    for fid,rev,payload,title,stamp,current in db.execute("""select file,h.rev,payload,title,stamp,f.rev
        from analyses h join files f on h.file=f.id order by h.id desc"""):
        data = json.loads(payload)
        for n,item in enumerate(data["items"]):
            if item["kind"]!="Поручение":
                continue
            sid,quote = item["id"],item["quote"]
            key = f"review:{fid}:{sid}:{quote}"
            old_key = f"task:{sid}:{n}:{quote}"
            row = db.execute("select a,body from segments where file=? and id=?",(fid,sid)).fetchone()
            saved = db.execute("select value from prefs where key in (?,?) order by key limit 1",(key,old_key)).fetchone()
            if key in seen or (not row and not saved):
                continue
            seen.add(key)
            values = json.loads(saved[0]) if saved else [quote,item["owner"],item["due"],"Проверить",""]
            pos = row[0] if row and quote in row[1] else None
            if not row:
                title_label = f"{title} (архивная версия {rev})"
            else:
                title_label = title
            yield key,fid,pos,values,title_label,stamp


def register(app,tree,button,bar):
    db = app.db
    win = tk.Toplevel(app)
    win.title("Поручения • проверьте источник перед подтверждением")
    tools = bar(win)
    table = tree(win,dict(zip(HEADER,(220,135,90,120,155,130,100,100))))
    sources = {}
    def refresh():
        table.delete(*table.get_children())
        for key,fid,pos,values,title,stamp in records(db):
            date = datetime.fromtimestamp(stamp/1e9).date().isoformat() if stamp else "—"
            iid = table.insert("","end",values=(*values,title,date,format_vtt_time(pos) if pos is not None else "—"))
            sources[iid] = (key,fid,pos,values)
    def edit():
        if not table.selection():
            return
        key,_,_,values = sources[table.selection()[0]]
        form = tk.Toplevel(win)
        form.title("Проверка поручения")
        form.grab_set()
        fields = []
        for i,value in enumerate(values):
            ttk.Label(form,text=HEADER[i]).pack(anchor="w")
            v = tk.StringVar(value=value)
            fields.append(v)
            if i==3:
                ttk.Combobox(form,textvariable=v,values=["Проверить","Подтверждено","В работе","Готово","Отклонено"]).pack(fill="x")
            else:
                ttk.Entry(form,textvariable=v,width=70).pack()
        def save():
            with db:
                db.execute("insert or replace into prefs values(?,?)",(key,json.dumps([v.get() for v in fields],ensure_ascii=False)))
            form.destroy()
            refresh()
        ttk.Button(form,text="Сохранить",command=save).pack()
    def source(event=None):
        if table.selection():
            app.go(*sources[table.selection()[0]][1:3])
    def export():
        path = filedialog.asksaveasfilename(defaultextension=".csv",filetypes=[("CSV","*.csv"),("Excel","*.xlsx")])
        if path:
            export_table(path,HEADER,[table.item(i,"values") for i in table.get_children()])
    button(tools,"Редактировать",edit)
    button(tools,"К записи",source)
    button(tools,"Экспорт",export)
    table.bind("<Double-Button-1>",source)
    refresh()
