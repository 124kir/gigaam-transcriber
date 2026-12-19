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


def register(app,tree,button,bar):
    db = app.db
    win = tk.Toplevel(app)
    win.title("Поручения • проверьте источник перед подтверждением")
    tools = bar(win)
    table = tree(win,dict(zip(HEADER,(220,135,90,120,155,130,100,100))))
    sources = {}
    def refresh():
        table.delete(*table.get_children())
        for data, in db.execute("select value from prefs where key like 'analysis:%'"):
            for n,item in enumerate(json.loads(data)["items"]):
                if item["kind"]!="Поручение":
                    continue
                row = db.execute("select file,a,title,stamp from segments join files f on file=f.id where segments.id=?",(item["id"],)).fetchone()
                if not row:
                    continue
                key = f"task:{item['id']}:{n}:{item['quote']}"
                defaults = [item["quote"],item["owner"],item["due"],"Проверить",""]
                values = json.loads(app.pref(key,json.dumps(defaults)))
                iid = table.insert("","end",values=(*values,row[2],
                    datetime.fromtimestamp(row[3]/1e9).date().isoformat(),
                    format_vtt_time(row[1]) if row[1] is not None else "—"))
                sources[iid] = (key,row[0],row[1],values)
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
