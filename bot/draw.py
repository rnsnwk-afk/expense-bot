"""Картинка «Месяц»: сколько ушло, на что и по каким дням."""
from __future__ import annotations

from datetime import date, timedelta

from bot.canvas import Canvas
from bot.clock import MONTH_NAMES
from bot.money import CATEGORIES, month_start, show_money

BLUE, INK, SOFT, BAR, TRACK = "#4338ca", "#17153a", "#6c6a88", "#5b4ff0", "#eceafd"
ROWS = 8


def month_picture(month: date, today: date, totals: list[tuple[str, int]], days: dict[int, int], sign: str, limit: int | None, before: int | None) -> bytes:
    """totals: категории по убыванию; days: число месяца → сумма; before: сколько ушло за те же дни прошлого месяца."""
    whole = sum(a for _, a in totals)
    if len(totals) > ROWS:  # мелочь складываем вместе, иначе строк слишком много
        totals = totals[: ROWS - 1] + [("", sum(a for _, a in totals[ROWS - 1 :]))]
    margin, inner, pad, row = 36, 1080 - 72, 40, 92
    notes = _notes(whole, limit, before, sign)
    head, chart = 286 + 46 * len(notes), 260
    c = Canvas(1080, head + chart + 40 + row * len(totals) + 34 + margin, BLUE)
    c.text(margin + 8, 96, f"{MONTH_NAMES[month.month - 1].capitalize()} {month.year}", 40, "#cdc8ff", "Onest-Bold")
    c.text(margin + 6, 186, show_money(whole, sign), 78, "white", "Unbounded-Bold", limit=inner - 20)
    for i, note in enumerate(notes):
        c.text(margin + 8, 244 + 46 * i, note, 34, "#e4e1ff", limit=inner - 20)

    # по дням
    c.rect(margin, head - 34, inner, chart + 34 + 40 + row * len(totals) + 70 - 36, "white", 44)
    last = (month_start(month, 1) - timedelta(days=1)).day
    top, base = head + 26, head + chart - 46
    step = (inner - 2 * pad + 8) / last
    ranked = sorted(days.values(), reverse=True) or [1]
    # одна аренда не должна прижать остальные дни к полу: такой столбик рисуем с разрывом, а сумму подписываем
    cut = len(ranked) > 2 and ranked[0] > 3 * ranked[1]
    peak = ranked[1] * 1.7 if cut else ranked[0]
    for d in range(1, last + 1):
        x, value = margin + pad + (d - 1) * step, days.get(d, 0)
        future = date(month.year, month.month, d) > today
        height = max(6, (base - top) * min(1, value / peak)) if value else 6
        c.rect(x, base - height, step - 8, height, BAR if value else TRACK if not future else "#f6f5fe", 6)
        if value > peak:
            y = base - height + 34
            c.polygon([(x - 2, y + 8), (x + step - 6, y - 4), (x + step - 6, y + 5), (x - 2, y + 17)], "white")
        if d in (1, 5, 10, 15, 20, 25, last) and not (d == 25 and last - d < 3):
            c.text(x + (step - 8) / 2, base + 36, str(d), 24, SOFT, anchor="ms")
    if days:
        best = max(days, key=lambda k: days[k])
        x = margin + pad + (best - 1) * step + (step - 8) / 2
        label = show_money(days[best], sign)
        half = c.measure(label, 26, "Onest-Bold") / 2
        c.text(min(max(x, margin + pad + half), margin + inner - pad - half), top - 12, label, 26, INK, "Onest-Bold", "ms")

    # по категориям
    y, biggest = head + chart + 40, max((a for _, a in totals), default=1)
    for code, amount in totals:
        name = CATEGORIES[code][1] if code in CATEGORIES else code or "Остальное"
        money = f"{show_money(amount, sign)}  {round(100 * amount / whole)}%"
        used = c.text(margin + inner - pad, y + 30, money, 32, INK, "Onest-Bold", "rs")
        c.text(margin + pad, y + 30, name, 32, INK, limit=inner - 2 * pad - used - 24)
        c.rect(margin + pad, y + 46, inner - 2 * pad, 16, TRACK, 8)
        c.rect(margin + pad, y + 46, max(16, (inner - 2 * pad) * amount / biggest), 16, BAR, 8)
        y += row
    return c.png()


def _notes(whole: int, limit: int | None, before: int | None, sign: str) -> list[str]:
    notes = []
    if limit:
        notes.append(f"Лимит {show_money(limit, sign)}, " + (f"осталось {show_money(limit - whole, sign)}" if whole <= limit else f"превышен на {show_money(whole - limit, sign)}"))
    if before:
        change = round(100 * (whole - before) / before)
        if abs(change) > 300:
            notes.append(f"За те же дни прошлого месяца {show_money(before, sign)}")
        else:
            notes.append("Столько же, сколько месяц назад" if not change else f"На {abs(change)}% {'больше' if change > 0 else 'меньше'}, чем месяц назад к этому дню")
    return notes or ["Всего расходов за месяц"]
