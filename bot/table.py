"""Выгрузка в Excel: настоящие даты и числа, чтобы их можно было складывать и фильтровать."""
from __future__ import annotations

import io
from collections.abc import Iterable

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


def make_table(rows: Iterable[tuple]) -> bytes:
    """rows: (день, сумма, доход ли, категория, описание)"""
    book = Workbook()
    sheet = book.active
    sheet.title = "Операции"
    sheet.append(["Дата", "Расход", "Доход", "Категория", "Описание"])
    for day, amount, income, category, note in rows:
        sheet.append([day, None if income else amount / 100, amount / 100 if income else None, category, note])
        for cell in sheet[sheet.max_row][3:]:
            cell.data_type = "s"  # текст вида «=2+2» не должен стать формулой
    for cell in sheet[1]:
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="4338CA")
        cell.alignment = Alignment(vertical="center")
    last = max(sheet.max_row, 2)
    for i, width in enumerate((13, 16, 16, 20, 44), 1):
        sheet.column_dimensions[get_column_letter(i)].width = width
    for row in sheet.iter_rows(min_row=2, max_row=last):
        row[0].number_format = "DD.MM.YYYY"
        row[1].number_format = row[2].number_format = "#,##0.00"
    sheet.append([])
    sheet.append(["Итого", f"=SUBTOTAL(9,B2:B{last})", f"=SUBTOTAL(9,C2:C{last})"])
    for cell in sheet[sheet.max_row]:
        cell.font = Font(bold=True)
        cell.number_format = "#,##0.00"
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:E{last}"
    out = io.BytesIO()
    book.save(out)
    book.close()
    return out.getvalue()
