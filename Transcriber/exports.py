"""Парсинг таймкодов и экспорт транскрипта в SRT/VTT/JSON/DOCX."""
import json
from typing import List, Tuple


def format_srt_time(seconds: float) -> str:
    """Форматирование времени для SRT (часы:минуты:секунды,миллисекунды)"""
    h, rem = divmod(round(seconds * 1000), 3600000)
    m, rem = divmod(rem, 60000)
    sec, ms = divmod(rem, 1000)
    return f"{h:02}:{m:02}:{sec:02},{ms:03}"


def format_vtt_time(seconds):
    return format_srt_time(seconds).replace(",", ".")


def rows(text):
    import re
    import math
    for line in text.splitlines():
        if not line.strip():
            continue
        match = re.fullmatch(r"(?:(SPEAKER_\S+)\s+)?\[(\d+\.?\d*)-(\d+\.?\d*)s?\]\s*(.+)", line.strip())
        if match:
            speaker, start, end, content = match.groups()
            if float(start) < float(end) and math.isfinite(float(end)) and content.strip():
                yield float(start), float(end), speaker or "", content.strip()
                continue
        yield None, None, "", line.strip()


def parse_transcript_timestamps(text: str) -> List[Tuple[float, float, str]]:
    """Парсит транскрипт с таймкодами [start-end] / [start-ends] / SPEAKER_XX [...]."""
    items = list(rows(text))
    if any(a is None or round(a*1000) >= round(b*1000) for a,b,_,_ in items):
        return []
    return [(a,b,f"{speaker} {line}".strip()) for a,b,speaker,line in items]


def export_srt(transcript: str, output_path: str) -> bool:
    """Экспорт транскрипта в формат SRT"""
    try:
        segments = parse_transcript_timestamps(transcript)
        if not segments:
            return False
        with open(output_path, 'w', encoding='utf-8') as f:
            for i, (start, end, text) in enumerate(segments, 1):
                f.write(f"{i}\n")
                f.write(f"{format_srt_time(start)} --> {format_srt_time(end)}\n")
                f.write(f"{text}\n\n")
        return True
    except Exception as e:
        print(f"Ошибка экспорта SRT: {e}")
        return False

def export_vtt(transcript: str, output_path: str) -> bool:
    """Экспорт транскрипта в формат WebVTT"""
    try:
        segments = parse_transcript_timestamps(transcript)
        if not segments:
            return False
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write("WEBVTT\n\n")
            for start, end, text in segments:
                f.write(f"{format_vtt_time(start)} --> {format_vtt_time(end)}\n")
                f.write(f"{text}\n\n")
        return True
    except Exception as e:
        print(f"Ошибка экспорта VTT: {e}")
        return False

def export_json(transcript: str, output_path: str) -> bool:
    """Экспорт транскрипта в формат JSON"""
    try:
        segments = [(a,b,f"{speaker} {line}".strip()) for a,b,speaker,line in rows(transcript)]
        data = {
            "transcript": [
                {"start": start, "end": end, "text": text}
                for start, end, text in segments
            ],
            "metadata": {
                "total_segments": len(segments),
                "duration": max((b for _,b,_ in segments if b is not None), default=None)
            }
        }
        
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return True
    except Exception as e:
        print(f"Ошибка экспорта JSON: {e}")
        return False

def export_docx(transcript: str, output_path: str, summary: str = "") -> bool:
    """Экспорт транскрипта в формат DOCX"""
    try:
        from docx import Document
        from docx.shared import Inches, Pt
        from docx.enum.text import WD_ALIGN_PARAGRAPH
    except ImportError:
        print("python-docx не установлен. Установите: pip install python-docx")
        return False
    
    try:
        doc = Document()
        
        # Заголовок
        title = doc.add_heading('Транскрипт аудио', 0)
        title.alignment = WD_ALIGN_PARAGRAPH.CENTER
        
        # Транскрипт
        doc.add_heading('Текст транскрипта', level=1)
        
        segments = parse_transcript_timestamps(transcript)
        if not segments:
            # Простой текст без таймкодов
            for line in transcript.splitlines():
                if line.strip():
                    doc.add_paragraph(line)
        else:
            # С таймкодами
            for start, end, text in segments:
                time_str = f"[{format_srt_time(start)} --> {format_srt_time(end)}]"
                p = doc.add_paragraph()
                p.add_run(time_str).bold = True
                p.add_run(f" {text}")
        
        # Суммаризация, если есть
        if summary:
            doc.add_page_break()
            doc.add_heading('Краткая сводка', level=1)
            doc.add_paragraph(summary)
        
        doc.save(output_path)
        return True
    except Exception as e:
        print(f"Ошибка экспорта DOCX: {e}")
        return False
