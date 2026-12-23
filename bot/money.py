"""Понимает траты, написанные обычными словами. Здесь нет ни Telegram, ни базы.

    read("такси 2 500", today)            →  2 500, «Такси», категория «Транспорт»
    read("вчера обед 3к", today)          →  3 000 вчерашним днём
    read("+350000 зарплата", today)       →  доход 350 000
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from bot.words import upper_first

CATEGORIES = {
    "food": ("🛒", "Продукты"), "cafe": ("☕️", "Кафе"), "transport": ("🚕", "Транспорт"), "home": ("🏠", "Дом"), "phone": ("📱", "Связь"),
    "health": ("💊", "Здоровье"), "clothes": ("👕", "Одежда"), "fun": ("🎬", "Развлечения"), "beauty": ("💈", "Красота"), "sport": ("🏋️", "Спорт"),
    "kids": ("🧸", "Дети"), "pets": ("🐾", "Питомцы"), "study": ("📚", "Учёба"), "tech": ("💻", "Техника"), "travel": ("✈️", "Поездки"),
    "gifts": ("🎁", "Подарки"), "debts": ("🏦", "Кредиты"), "other": ("📦", "Другое"),
}
INCOME = {"salary": ("💰", "Зарплата"), "side": ("🧑‍💻", "Подработка"), "back": ("↩️", "Возврат"), "income": ("➕", "Другой доход")}
ALL = CATEGORIES | INCOME
# начало слова → категория (\\b в конце — слово целиком); чем ниже строка, тем слабее признак
WORDS = (
    ("back", r"возврат|вернул|кэшбек|кешбек|кэшбэк|кешбэк"), ("salary", r"зарплат|зп\b|аванс|преми[яию]|стипенд|пенси"),
    ("side", r"фриланс|подработ|халтур|заказчик|гонорар"),
    ("debts", r"кредит|ипотек|рассрочк|долг[аи]?\b|займ|заем"), ("gifts", r"подар|цветы|букет|открытк|пожертв|благотвор"),
    ("pets", r"корм\b|корма\b|ветеринар|ветклин|наполнител|кошк|кот[ауы]?\b|собак"),
    ("kids", r"подгузник|памперс|игрушк|садик|детск|нян|коляск"),
    ("beauty", r"стриж|парикмах|барбер|маникюр|педикюр|космет|салон|брови|шампун|крем\b|духи\b"),
    ("sport", r"спортзал|фитнес|абонемент|бассейн|трениров|зал\b|йога\b|протеин"),
    ("health", r"аптек|лекарств|врач|клиник|стоматолог|зубн|анализ|таблет|витамин|больниц|узи\b|массаж"),
    ("travel", r"билет[ыа]?\s+(?:на\s+)?(?:самолет|поезд)|авиа|отел|гостиниц|хостел|виз[аыу]\b|чемодан|тур\b|путевк|экскурс|airbnb|booking"),
    ("transport", r"такси|метро\b|автобус|проезд|бензин|заправк|парковк|маршрутк|трамва|троллейбус|онай|солярк|мойк|шиномонтаж|самокат|каршеринг|электричк"),
    ("phone", r"связь|телефон|интернет|мобильн|тариф|сим(?:ка|ку)?\b|роуминг|beeline|билайн|kcell|tele2|теле2|activ\b|мтс\b|мегафон"),
    ("home", r"аренд|квартир|коммунал|комуслуг|свет\b|электричеств|отоплен|домофон|мебел|ремонт|посуд|порошок|уборк|икеа|лампочк|светильник|жкх\b|газ\b"),
    ("study", r"курс|книг|учеб|универ|репетитор|школ|тетрад|канцеляр|английск|экзамен"),
    ("tech", r"ноутбук|наушник|зарядк|кабель|мышк|клавиатур|монитор|айфон|iphone|чехол|флешк|приложени|icloud|chatgpt|claude|хостинг|домен"),
    ("fun", r"кино|театр|концерт|игр[аыу]\b|steam|стим\b|клуб\b|бар[ае]?\b|боулинг|бильярд|подписк|netflix|spotify|кальян|музе[йя]|караоке|квест|вечеринк"),
    ("clothes", r"одежд|обув|кроссовк|ботинк|куртк|джинс|футболк|плать[ея]|носк|рубашк|шапк|пальто|штан|брюк|wildberries|вайлдберриз|lamoda|вб\b"),
    ("cafe", r"кофе|латте|капучино|обед|ужин|завтрак|ланч|кафе|ресторан|столов|пицц|бургер|шаурм|донер|суши|роллы|kfc|макдон|чай\b|десерт|доставка\s+еды|glovo|wolt"
     r"|булочн|перекус|пончик"),
    ("food", r"продукт|магазин|супермаркет|молок|хлеб|мяс|овощ|фрукт|сыр|яйц|куриц|рыб|рынок|базар|magnum|магнум|small|пятерочк|магнит|перекресток|лента\b"
     r"|вод[аыу]\b|еда\b|сахар|масло|картош|картоф|конфет|печень|сок[аи]?\b|снек|пиво|вино\b|крупа|макарон|котлет|баранин|говядин|овсянк|мандарин|яблок|банан"),
)
SIGNS = {"₸": "₸", "тенге": "₸", "тг": "₸", "₽": "₽", "руб": "₽", "рублей": "₽", "рубля": "₽", "р": "₽", "$": "$", "€": "€"}
CURRENCIES = {"₸": "тенге", "₽": "рубли", "$": "доллары", "€": "евро", "сум": "сумы", "сом": "сомы", "Br": "белорусские рубли", "₴": "гривны"}
MONTH = {"янв": 1, "фев": 2, "мар": 3, "апр": 4, "мая": 5, "июн": 6, "июл": 7, "авг": 8, "сен": 9, "окт": 10, "ноя": 11, "дек": 12}
DAYS = ("понедельник", "вторник", "среду", "четверг", "пятницу", "субботу", "воскресенье")

NUMBER = r"\d{1,3}(?:[ \u00a0\u202f'’]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d+)?"
AMOUNT = re.compile(
    rf"(?P<plus>\+\s*)?(?P<before>[₸₽$€])?\s*(?<![\d.,:/])(?P<number>{NUMBER})(?!\d)\s*(?P<scale>тыс(?:яч[аиу]?)?\.?|млн\.?|миллион\w*|[кkм](?![а-яa-z]))?"
    r"\s*(?P<sign>₸|₽|\$|€|(?:тенге|тг|руб(?:л[ейя]+)?|р|сум|сом|usd|eur|kzt|rub)\b\.?)?", re.IGNORECASE,
)
UNITS = re.compile(r"\s*(?:шт|штук\w*|кг|гр?|грамм\w*|мл|л|литр\w*|км|м|см|пачк\w*|раз\w*|человек\w*|дн\w*|час\w*|мин\w*|%|х|x)\b\.?", re.IGNORECASE)


@dataclass
class Entry:
    amount: int  # в сотых долях: копейки, тиыны, центы
    note: str
    category: str
    day: date
    income: bool = False


def plain(text: str) -> str:
    return text.lower().replace("ё", "е")


def guess(note: str, learned: dict[str, str] | None = None, income: bool = False) -> str:
    """Категория по словам. Сначала то, чему научил человек, потом общий словарь."""
    low = plain(note)
    words = re.findall(r"[a-zа-я0-9]+", low)
    for key in [low, *words]:
        if learned and (found := learned.get(key)) and (found in INCOME) == income:
            return found
    for code, stems in WORDS:
        if (code in INCOME) == income and re.search(rf"\b(?:{stems})", low):
            return code
    return "income" if income else "other"


def pull_day(text: str, today: date) -> tuple[date, str]:
    """Достаёт из текста день: «вчера», «в пятницу», «12.12», «5 декабря»"""
    patterns = (
        (r"\b(позавчера|вчера|сегодня)\b", lambda m: today - timedelta(days=("сегодня", "вчера", "позавчера").index(m[1].lower()))),
        (rf"\bв[о]?\s+({'|'.join(DAYS)})\b", lambda m: today - timedelta(days=(today.weekday() - DAYS.index(m[1].lower())) % 7 or 7)),
        (r"(?<![\d.,])(\d{1,2})\.(\d{2})(?:\.(\d{4}|\d{2}))?(?![\d.,])", lambda m: past(int(m[1]), int(m[2]), m[3], today)),
        (rf"\b(\d{{1,2}})\s+({'|'.join(MONTH)})[а-я]*\b", lambda m: past(int(m[1]), MONTH[m[2].lower()], None, today)),
    )
    for pattern, turn in patterns:
        for m in re.finditer(pattern, text, re.IGNORECASE):
            if day := turn(m):
                return day, f"{text[: m.start()]} {text[m.end() :]}"
    return today, text


def past(day: int, month: int, year: str | None, today: date) -> date | None:
    try:
        found = date(int(year) + (2000 if int(year) < 100 else 0) if year else today.year, month, day)
        if not year and found > today:
            found = found.replace(year=today.year - 1)
    except ValueError:
        return None
    return found if found <= today else None


def read(line: str, today: date, learned: dict[str, str] | None = None) -> Entry | None:
    """Одна трата из одной строки. None — суммы в строке нет."""
    only_amount = AMOUNT.fullmatch(line.strip())
    day, rest = (today, line) if only_amount else pull_day(line, today)
    options = [m for m in AMOUNT.finditer(rest) if m["scale"] or m["sign"] or m["before"] or not UNITS.match(rest, m.end())]
    if not options:
        return None
    # «кофе 2 шт 1800», «билеты 2 по 1500»: сумма — та, что с валютой или знаком, иначе последняя
    m = max(options, key=lambda o: (bool(o["sign"] or o["before"] or o["plus"] or o["scale"]), o.start()))
    value = float(re.sub(r"[ \u00a0\u202f'’]", "", m["number"]).replace(",", "."))
    scale = plain(m["scale"] or "")
    value *= 1_000_000 if scale.startswith(("млн", "мил", "м")) else 1000 if scale else 1
    amount = round(value * 100)
    if not 0 < amount <= 10**14:
        return None
    note = re.sub(r"\s+", " ", f"{rest[: m.start()]} {rest[m.end() :]}").strip(" ,.;:-–—=+")
    note = upper_first(re.sub(r"^(?:(?:на|за|потратил\w*|купил\w*|заплатил\w*)\s+)+", "", note, flags=re.IGNORECASE))[:200]
    income = bool(m["plus"]) or guess(note, None, True) in ("salary", "side", "back")
    return Entry(amount, note, guess(note, learned, income), day, income)


def split_line(line: str, today: date) -> list[str]:
    """«такси 2500 и обед 3000» — это две траты. А «кофе и булочка 1500» — одна: сумма у них общая."""
    parts = re.split(r"\s*[,;]\s+|\s+(?:и|плюс)\s+", line.strip())
    entries = [read(part, today) for part in parts]
    return parts if all(e and e.note for e in entries) else [line.strip()]


def read_all(text: str, today: date, learned: dict[str, str] | None = None) -> tuple[list[Entry], list[str]]:
    """Несколько трат сразу: понятые записи и строки, где не нашлось суммы."""
    entries, failed = [], []
    for line in filter(str.strip, text.splitlines()):
        day = None
        for part in split_line(line, today):
            entry = read(part, today, learned)
            if not entry:
                failed.append(part)
                continue
            if pull_day(part, today)[1] != part:
                day = entry.day
            elif day:  # «вчера такси 1200 и обед 3000»: день общий
                entry.day = day
            entries.append(entry)
    return entries, failed


def show_money(amount: int, sign: str = "₸") -> str:
    """1 234 567 ₸ или 12,50 $"""
    whole, cents = divmod(abs(amount), 100)
    text = f"{whole:,}".replace(",", "\u00a0") + (f",{cents:02d}" if cents else "")
    return f"{'−' if amount < 0 else ''}{text}\u00a0{sign}"


def month_start(day: date, shift: int = 0) -> date:
    index = day.year * 12 + day.month - 1 + shift
    return date(index // 12, index % 12 + 1, 1)
