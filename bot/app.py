"""Учёт расходов: «кофе 900» и «такси 2 500» в чат, остальное бот посчитает сам."""
from __future__ import annotations

import asyncio
import re
from calendar import monthrange
from datetime import date, timedelta
from sqlite3 import Row

from aiogram import F
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, InlineKeyboardMarkup, Message

from bot import draw
from bot.clock import MONTH_NAMES, say_day, zone, zone_by_clock, zone_rows, zone_title
from bot.kit import About, App, Tap, keys, show
from bot.money import ALL, CATEGORIES, CURRENCIES, INCOME, Entry, month_start, plain, read, read_all, show_money
from bot.table import make_table
from bot.words import count, esc, short, upper_first

ABOUT = About(
    description="Записываю расходы.\n\nПишите как в заметках: «кофе 900», «такси 2 500», «вчера обед 3к». Категорию подберу сам, покажу итоги месяца и предупрежу, если лимит близко.",
    short="Расходы обычным текстом: «кофе 900», «такси 2 500»",
    commands={"month": "Итоги месяца", "last": "Последние записи", "limit": "Лимит на месяц", "table": "Таблица для Excel", "settings": "Валюта и часовой пояс"},
)
STEPS = [
    """
    CREATE TABLE users(id INTEGER PRIMARY KEY, zone TEXT, sign TEXT NOT NULL DEFAULT '₸', month_limit INTEGER, warned TEXT);
    -- суммы хранятся целыми числами в сотых долях, чтобы копейки не терялись
    CREATE TABLE entries(
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users(id), day TEXT NOT NULL, amount INTEGER NOT NULL CHECK(amount > 0),
        income INTEGER NOT NULL, category TEXT NOT NULL, note TEXT NOT NULL, source INTEGER, line INTEGER, card INTEGER, gone INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX entries_of ON entries(user_id, day) WHERE NOT gone;
    CREATE TABLE own_categories(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users(id), name TEXT NOT NULL, income INTEGER NOT NULL);
    -- чему человек научил бота, поправив категорию
    CREATE TABLE learned(user_id INTEGER NOT NULL REFERENCES users(id), word TEXT NOT NULL, category TEXT NOT NULL, PRIMARY KEY(user_id, word)) WITHOUT ROWID;
    """
]
EXAMPLES = "<blockquote>кофе 900\nтакси 2 500\nвчера обед 3к\n+350 000 зарплата</blockquote>"


class Ask(StatesGroup):
    limit = State()
    category = State()
    clock = State()


class User:
    def __init__(self, row: Row, app: App) -> None:
        self.id, self.sign, self.limit, self.warned = row["id"], row["sign"], row["month_limit"], row["warned"]
        self.zone_name = row["zone"]
        self.now = app.now().astimezone(zone(self.zone_name))
        self.today = self.now.date()

    def money(self, amount: int) -> str:
        return show_money(amount, self.sign)


def to_cents(text: str) -> int | None:
    entry = read(text, date(2000, 1, 1))
    return entry.amount if entry else None


def build(app: App) -> None:
    r, db = app.router, app.db
    r.message.filter(F.chat.type == "private")

    async def get_user(number: int) -> User:
        row = await db.one("SELECT * FROM users WHERE id = ?", number)
        if not row:
            await db.run("INSERT OR IGNORE INTO users(id, zone, sign) VALUES(?, ?, ?)", number, app.env.get("TIMEZONE") or None, app.env.get("CURRENCY") or "₸")
            row = await db.one("SELECT * FROM users WHERE id = ?", number)
        return User(row, app)

    async def learned(owner: int) -> dict[str, str]:
        return {x["word"]: x["category"] for x in await db.all("SELECT word, category FROM learned WHERE user_id = ?", owner)}

    async def titles(owner: int) -> dict[str, tuple[str, str]]:
        own = await db.all("SELECT * FROM own_categories WHERE user_id = ? ORDER BY id", owner)
        return ALL | {f"own{x['id']}": ("🏷", x["name"]) for x in own}

    async def spent(owner: int, start: date, end: date, income: bool = False) -> int:
        """Сумма за дни с start по end, не включая end."""
        return await db.value(
            "SELECT coalesce(sum(amount), 0) FROM entries WHERE user_id = ? AND NOT gone AND income = ? AND day >= ? AND day < ?",
            owner, income, start.isoformat(), end.isoformat(),
        )

    # --- запись
    async def entry_card(row: Row, user: User) -> tuple[str, InlineKeyboardMarkup]:
        names, day = await titles(user.id), date.fromisoformat(row["day"])
        emoji, name = names.get(row["category"], ALL["other"])
        sign = "+" if row["income"] else ""
        note = "" if not row["note"] or plain(row["note"]) == plain(name) else f"\n{esc(row['note'])}"
        when = "" if day == user.today else f"\n<i>{upper_first(say_day(day, user.today))}</i>"
        month = month_start(user.today)
        total = await spent(user.id, month, month_start(month, 1), bool(row["income"]))
        if row["income"]:
            tail = f"Доходов за {MONTH_NAMES[month.month - 1]}: {user.money(total)}"
        else:
            now = await spent(user.id, user.today, user.today + timedelta(days=1))
            tail = f"Сегодня {user.money(now)}, за {MONTH_NAMES[month.month - 1]} {user.money(total)}"
            if user.limit:
                left = user.limit - total
                days = monthrange(month.year, month.month)[1] - user.today.day + 1
                tail += f"\nДо лимита {user.money(left)}, это по {user.money(left // days // 100 * 100)} в день" if left > 0 else f"\nЛимит превышен на {user.money(-left)}"
        kb = keys([("Другая категория", f"cats:{row['id']}"), ("Удалить", f"del:{row['id']}")])
        return f"{emoji} <b>{esc(name)}: {sign}{user.money(row['amount'])}</b>{note}{when}\n\n{tail}", kb

    async def add(user: User, e: Entry, source: int, line: int) -> int:
        return await db.add(
            "INSERT INTO entries(user_id, day, amount, income, category, note, source, line) VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
            user.id, e.day.isoformat(), e.amount, e.income, e.category, e.note, source, line,
        )

    async def mine(owner: int, number: str | int) -> Row | None:
        return await db.one("SELECT * FROM entries WHERE id = ? AND user_id = ? AND NOT gone", int(number), owner)

    async def warn(message: Message, user: User) -> None:
        """Предупреждение о лимите: один раз на 80% и один раз на 100% за месяц."""
        if not user.limit:
            return
        month = month_start(user.today)
        total = await spent(user.id, month, month_start(month, 1))
        level = 100 if total >= user.limit else 80 if total >= user.limit * 0.8 else 0
        mark = f"{month:%Y-%m}:{level:03d}"
        if not level or not await db.run("UPDATE users SET warned = ? WHERE id = ? AND coalesce(warned, '') < ?", mark, user.id, mark):
            return
        left = monthrange(month.year, month.month)[1] - user.today.day
        rest = f"до конца месяца {count(left, 'день', 'дня', 'дней')}" if left else "сегодня последний день месяца"
        if level == 100:
            await message.answer(f"⛔️ <b>Лимит на месяц кончился</b>\nПотрачено {user.money(total)} из {user.money(user.limit)}, {rest}.")
        else:
            await message.answer(f"⚠️ <b>Потрачено {total * 100 // user.limit}% лимита</b>\nОсталось {user.money(user.limit - total)}, {rest}.")

    @r.message(CommandStart())
    async def start(message: Message, state: FSMContext) -> None:
        await state.clear()
        user = await get_user(message.from_user.id)
        await message.answer(
            f"Привет! Пишите расходы как в заметках:\n{EXAMPLES}\nКатегорию подберу сам. Если ошибусь, поправьте один раз, и я запомню.\n\n"
            f"<i>Валюта: {CURRENCIES.get(user.sign, user.sign)}. Изменить: /settings</i>"
        )

    # --- итоги месяца
    async def report(user: User, shift: int) -> tuple[bytes | None, str, InlineKeyboardMarkup]:
        month = month_start(user.today, shift)
        end = month_start(month, 1)
        rows = await db.all(
            "SELECT category, sum(amount) AS total FROM entries WHERE user_id = ? AND NOT gone AND NOT income AND day >= ? AND day < ? GROUP BY category ORDER BY total DESC",
            user.id, month.isoformat(), end.isoformat(),
        )
        earned = await spent(user.id, month, end, income=True)
        turn = [(f"‹ {MONTH_NAMES[month_start(month, -1).month - 1].capitalize()}", f"month:{shift - 1}")]
        if shift < 0:
            turn.append((f"{MONTH_NAMES[end.month - 1].capitalize()} ›", f"month:{shift + 1}"))
        kb = keys(turn, [("Таблица за месяц", f"table:{shift}")] if rows or earned else None)
        name = f"{MONTH_NAMES[month.month - 1].capitalize()} {month.year}"
        if not rows:
            return None, f"<b>{name}</b>\nРасходов нет." + (f" Доходы: {user.money(earned)}" if earned else ""), kb
        whole = sum(x["total"] for x in rows)
        # сравниваем с теми же днями прошлого месяца, а не с целым месяцем
        past = month_start(month, -1)
        same = min(past + timedelta(days=user.today.day), month) if not shift else month
        before = await spent(user.id, past, same)
        names = await titles(user.id)
        days = {int(x["day"][8:]): x["total"] for x in await db.all(
            "SELECT day, sum(amount) AS total FROM entries WHERE user_id = ? AND NOT gone AND NOT income AND day >= ? AND day < ? GROUP BY day",
            user.id, month.isoformat(), end.isoformat(),
        )}
        totals = [(x["category"] if x["category"] in CATEGORIES else names.get(x["category"], ALL["other"])[1], x["total"]) for x in rows]
        limit = user.limit if not shift else None
        picture = await asyncio.to_thread(draw.month_picture, month, user.today, totals, days, user.sign, limit, before or None)
        passed = user.today.day if not shift else monthrange(month.year, month.month)[1]
        caption = f"<b>{name}: {user.money(whole)}</b>\nВ среднем {user.money(whole // passed // 100 * 100)} в день"
        if earned:
            caption += f"\nДоходы {user.money(earned)}, {'осталось' if earned >= whole else 'не хватило'} {user.money(abs(earned - whole))}"
        return picture, caption, kb

    async def send_report(user: User, shift: int) -> None:
        picture, text, kb = await report(user, shift)
        if picture:
            await app.bot.send_photo(user.id, BufferedInputFile(picture, "month.png"), caption=text, reply_markup=kb)
        else:
            await app.bot.send_message(user.id, text, reply_markup=kb)

    @r.message(Command("month"))
    async def month_command(message: Message, state: FSMContext) -> None:
        await state.clear()
        await send_report(await get_user(message.from_user.id), 0)

    @r.callback_query(Tap("month"))
    async def month_button(call: CallbackQuery, args: list[str]) -> None:
        shift = min(0, max(-240, int(args[0])))
        await send_report(await get_user(call.from_user.id), shift)
        if call.message:
            try:
                await call.message.delete()
            except TelegramAPIError:
                pass  # старше двух суток удалить нельзя

    # --- таблица
    async def send_table(user: User, start: date | None = None, end: date | None = None) -> str | None:
        rows = await db.all(
            "SELECT * FROM entries WHERE user_id = ? AND NOT gone AND day >= ? AND day < ? ORDER BY day, id",
            user.id, (start or date(1, 1, 1)).isoformat(), (end or date(9999, 1, 1)).isoformat(),
        )
        if not rows:
            return "Записей пока нет"
        names = await titles(user.id)
        data = [(date.fromisoformat(x["day"]), x["amount"], x["income"], names.get(x["category"], ALL["other"])[1], x["note"]) for x in rows]
        file = await asyncio.to_thread(make_table, data)
        name = f"Расходы {start:%Y-%m}.xlsx" if start else f"Расходы по {user.today:%Y-%m-%d}.xlsx"
        await app.bot.send_document(user.id, BufferedInputFile(file, name), caption=count(len(rows), "запись", "записи", "записей"))
        return None

    @r.message(Command("table"))
    async def table_command(message: Message, state: FSMContext) -> None:
        await state.clear()
        if text := await send_table(await get_user(message.from_user.id)):
            await message.answer(f"{text}. Напишите первую: «кофе 900»")

    @r.callback_query(Tap("table"))
    async def table_button(call: CallbackQuery, args: list[str]) -> str | None:
        user = await get_user(call.from_user.id)
        start = month_start(user.today, int(args[0]))
        return await send_table(user, start, month_start(start, 1))

    # --- последние записи
    async def last_page(user: User) -> tuple[str, InlineKeyboardMarkup]:
        rows = await db.all("SELECT * FROM entries WHERE user_id = ? AND NOT gone ORDER BY day DESC, id DESC LIMIT 10", user.id)
        if not rows:
            return f"Записей пока нет. Напишите первую:\n{EXAMPLES}", keys()
        names, lines, day = await titles(user.id), [], None
        for n, x in enumerate(rows, 1):
            if x["day"] != day:
                day = x["day"]
                lines.append(f"\n<b>{upper_first(say_day(date.fromisoformat(day), user.today))}</b>")
            emoji, name = names.get(x["category"], ALL["other"])
            lines.append(f"{n}. {emoji} {esc(short(x['note'] or name, 40))}: {'+' if x['income'] else ''}{user.money(x['amount'])}")
        buttons = [(str(n), f"open:{x['id']}") for n, x in enumerate(rows, 1)]
        return "\n".join(lines).strip() + "\n\nНажмите номер, чтобы изменить или удалить.", keys(buttons[:5], buttons[5:])

    @r.message(Command("last"))
    async def last(message: Message, state: FSMContext) -> None:
        await state.clear()
        await show(message, *await last_page(await get_user(message.from_user.id)))

    @r.callback_query(Tap("open"))
    async def open_entry(call: CallbackQuery, args: list[str]) -> str | None:
        user, row = await get_user(call.from_user.id), await mine(call.from_user.id, args[0])
        if not row:
            await show(call, *await last_page(user))
            return "Эта запись уже удалена"
        await show(call, *await entry_card(row, user))

    @r.callback_query(Tap("del"))
    async def delete(call: CallbackQuery, args: list[str]) -> str | None:
        user, row = await get_user(call.from_user.id), await mine(call.from_user.id, args[0])
        if not row:
            return "Уже удалено"
        await db.run("UPDATE entries SET gone = 1 WHERE id = ?", row["id"])
        await show(call, f"Удалено: <s>{esc(row['note'] or 'запись')}, {user.money(row['amount'])}</s>", keys([("Вернуть", f"back:{row['id']}")]))

    @r.callback_query(Tap("back"))
    async def restore(call: CallbackQuery, args: list[str]) -> str | None:
        user = await get_user(call.from_user.id)
        await db.run("UPDATE entries SET gone = 0 WHERE id = ? AND user_id = ?", int(args[0]), user.id)
        if not (row := await mine(user.id, args[0])):
            return "Этой записи уже нет"
        await show(call, *await entry_card(row, user))

    # --- категории
    @r.callback_query(Tap("cats"))
    async def choose_category(call: CallbackQuery, args: list[str], state: FSMContext) -> str | None:
        user, row = await get_user(call.from_user.id), await mine(call.from_user.id, args[0])
        if not row:
            return "Эта запись уже удалена"
        await state.clear()
        own = {f"own{x['id']}" for x in await db.all("SELECT id FROM own_categories WHERE user_id = ? AND income = ?", user.id, row["income"])}
        names, base = await titles(user.id), INCOME if row["income"] else CATEGORIES
        buttons = [(f"{names[c][0]} {short(names[c][1], 20)}", f"cat:{row['id']}:{c}", *(("primary",) if c == row["category"] else ())) for c in [*base, *sorted(own)]]
        rows = [buttons[i : i + 2] for i in range(0, len(buttons), 2)]
        await show(call, f"Куда отнести «{esc(row['note'] or 'запись')}», {user.money(row['amount'])}?", keys(*rows, [("＋ Своя категория", f"own:{row['id']}"), ("‹ Назад", f"open:{row['id']}")]))

    async def put_in(user: User, row: Row, category: str) -> None:
        """Меняет категорию и запоминает слово, чтобы в следующий раз не ошибиться."""
        await db.run("UPDATE entries SET category = ? WHERE id = ?", category, row["id"])
        words = re.findall(r"[a-zа-я0-9]+", plain(row["note"]))
        for word in {plain(row["note"]), *(w for w in words[:1] if len(w) > 2 and not w.isdigit())} - {""}:
            await db.run("INSERT OR REPLACE INTO learned VALUES(?, ?, ?)", user.id, word, category)

    @r.callback_query(Tap("cat"))
    async def set_category(call: CallbackQuery, args: list[str]) -> str | None:
        user, row = await get_user(call.from_user.id), await mine(call.from_user.id, args[0])
        if not row or args[1] not in await titles(user.id):
            return "Эта запись уже удалена"
        await put_in(user, row, args[1])
        await show(call, *await entry_card(await mine(user.id, row["id"]), user))
        return f"Запомнил: {row['note']}" if row["note"] else None

    @r.callback_query(Tap("own"))
    async def ask_category(call: CallbackQuery, args: list[str], state: FSMContext) -> str | None:
        if not await mine(call.from_user.id, args[0]):
            return "Эта запись уже удалена"
        if await db.value("SELECT count(*) FROM own_categories WHERE user_id = ?", call.from_user.id) >= 20:
            return "Своих категорий уже 20, это предел"
        await state.set_state(Ask.category)
        await state.set_data({"id": int(args[0])})
        await show(call, "Как назвать категорию? Например «Дача».", keys([("Отмена", f"cats:{args[0]}")]))

    @r.message(Ask.category, F.text, ~F.text.startswith("/"))
    async def new_category(message: Message, state: FSMContext) -> None:
        user, name = await get_user(message.from_user.id), upper_first(" ".join(message.text.split()))
        if len(name) > 24 or any(ch.isdigit() for ch in name):
            await message.answer("Название до 24 знаков и без цифр, например «Дача».")
            return
        row = await mine(user.id, (await state.get_data())["id"])
        await state.clear()
        if not row:
            await message.answer("Эта запись уже удалена.")
            return
        names = {plain(v[1]): k for k, v in (await titles(user.id)).items()}
        code = names.get(plain(name))
        if not code or (code in INCOME) != bool(row["income"]):
            code = f"own{await db.add('INSERT INTO own_categories(user_id, name, income) VALUES(?, ?, ?)', user.id, name, row['income'])}"
        await put_in(user, row, code)
        await show(message, *await entry_card(await mine(user.id, row["id"]), user))

    # --- лимит и настройки
    async def set_limit(message: Message, text: str) -> bool:
        amount = to_cents(text)
        if not amount:
            return False
        await db.run("UPDATE users SET month_limit = ?, warned = NULL WHERE id = ?", amount, message.from_user.id)
        user = await get_user(message.from_user.id)
        month = month_start(user.today)
        total = await spent(user.id, month, month_start(month, 1))
        rest = f"осталось {user.money(amount - total)}" if total <= amount else f"уже больше на {user.money(total - amount)}"
        await message.answer(f"Лимит на месяц: <b>{user.money(amount)}</b>. Потрачено {user.money(total)}, {rest}.\nПредупрежу на 80% и на 100%.")
        return True

    @r.message(Command("limit"))
    async def limit(message: Message, command: CommandObject, state: FSMContext) -> None:
        await state.clear()
        user = await get_user(message.from_user.id)
        if command.args and await set_limit(message, command.args):
            return
        now = f"Сейчас: {user.money(user.limit)}. " if user.limit else ""
        await state.set_state(Ask.limit)
        await message.answer(f"{now}Напишите, сколько готовы тратить в месяц, например 250 000.", reply_markup=keys([("Убрать лимит", "nolimit")] if user.limit else None, [("Отмена", "stop")]))

    @r.message(Ask.limit, F.text, ~F.text.startswith("/"))
    async def typed_limit(message: Message, state: FSMContext) -> None:
        if await set_limit(message, message.text):
            await state.clear()
        else:
            await message.answer("Напишите сумму цифрами, например 250 000.")

    @r.callback_query(Tap("nolimit"))
    async def no_limit(call: CallbackQuery, state: FSMContext) -> None:
        await state.clear()
        await db.run("UPDATE users SET month_limit = NULL, warned = NULL WHERE id = ?", call.from_user.id)
        await show(call, "Лимита больше нет.")

    @r.callback_query(Tap("stop"))
    async def stop(call: CallbackQuery, state: FSMContext) -> None:
        await state.clear()
        await show(call, "Хорошо, оставил как было.")

    async def settings_page(event: Message | CallbackQuery, user: User) -> None:
        text = f"<b>Валюта:</b> {CURRENCIES.get(user.sign, user.sign)}\n<b>Часовой пояс:</b> {zone_title(user.zone_name)}, сейчас {user.now:%H:%M}"
        buttons = [(f"{'• ' if s == user.sign else ''}{s}", f"sign:{s}") for s in CURRENCIES]
        await show(event, text, keys(buttons[:4], buttons[4:], [("Часовой пояс", "zones")]))

    @r.message(Command("settings"))
    async def settings(message: Message, state: FSMContext) -> None:
        await state.clear()
        await settings_page(message, await get_user(message.from_user.id))

    @r.callback_query(Tap("sign"))
    async def set_sign(call: CallbackQuery, args: list[str]) -> str:
        await get_user(call.from_user.id)
        if args[0] in CURRENCIES:
            await db.run("UPDATE users SET sign = ? WHERE id = ?", args[0], call.from_user.id)
        await settings_page(call, await get_user(call.from_user.id))
        return "Запомнил. Суммы остались прежними, изменился только знак"

    @r.callback_query(Tap("zones"))
    async def zones(call: CallbackQuery, state: FSMContext) -> None:
        await state.set_state(Ask.clock)
        await show(call, f"Выберите город, где часы идут так же, как у вас. Или напишите, который у вас час, например {app.now():%H:%M}.", keys(*zone_rows(app.now(), "zone")))

    @r.callback_query(Tap("zone"))
    async def set_zone(call: CallbackQuery, args: list[str], state: FSMContext) -> str:
        await state.clear()
        await get_user(call.from_user.id)
        await db.run("UPDATE users SET zone = ? WHERE id = ?", ":".join(args), call.from_user.id)
        await settings_page(call, await get_user(call.from_user.id))
        return "Часы сверили"

    @r.message(Ask.clock, F.text, ~F.text.startswith("/"))
    async def zone_from_clock(message: Message, state: FSMContext) -> None:
        if not (name := zone_by_clock(message.text, app.now())):
            await message.answer(f"Напишите время цифрами, например {app.now():%H:%M}, или выберите город выше.")
            return
        await state.clear()
        await db.run("UPDATE users SET zone = ? WHERE id = ?", name, message.from_user.id)
        await settings_page(message, await get_user(message.from_user.id))

    # --- просто текст
    @r.message(F.text.startswith("/"))
    async def unknown(message: Message) -> None:
        await message.answer("Такой команды нет. Список команд — в кнопке «Меню» слева от поля ввода.")

    @r.message(F.text)
    async def typed(message: Message, state: FSMContext) -> None:
        await state.clear()
        user = await get_user(message.from_user.id)
        entries, failed = read_all(message.text, user.today, await learned(user.id))
        if len(entries) > 50:
            await message.answer("За раз приму до 50 строк. Пришлите частями.")
            return
        if not entries:
            await message.answer(f"Не вижу суммы. Напишите, например:\n{EXAMPLES}")
            return
        async with db.together():
            numbers = [await add(user, e, message.message_id, i) for i, e in enumerate(entries)]
        if len(entries) == 1:
            text, kb = await entry_card(await mine(user.id, numbers[0]), user)
        else:
            names = await titles(user.id)
            lines = [f"{names[e.category][0]} {esc(short(e.note or names[e.category][1], 40))}: {'+' if e.income else ''}{user.money(e.amount)}" for e in entries]
            out = sum(e.amount for e in entries if not e.income)
            text, kb = f"Записал {count(len(entries), 'строку', 'строки', 'строк')}:\n" + "\n".join(lines) + (f"\n\nВсего {user.money(out)}" if out else ""), keys([("Изменить", "last")])
        if failed:
            text += "\n\nНе понял: " + "; ".join(esc(short(x, 40)) for x in failed[:5])
        sent = await message.answer(text, reply_markup=kb)
        if len(entries) == 1:
            await db.run("UPDATE entries SET card = ? WHERE id = ?", sent.message_id, numbers[0])
        await warn(message, user)

    @r.callback_query(Tap("last"))
    async def last_button(call: CallbackQuery) -> None:
        await show(call, *await last_page(await get_user(call.from_user.id)))

    @r.edited_message(F.text)
    async def edited(message: Message) -> None:
        """Человек исправил своё сообщение: меняем запись."""
        rows = await db.all("SELECT * FROM entries WHERE user_id = ? AND source = ? AND NOT gone", message.from_user.id, message.message_id)
        user = await get_user(message.from_user.id)
        words = await learned(user.id)
        found, _ = read_all(message.text, user.today, words)
        if len(rows) != 1 or rows[0]["card"] is None or len(found) != 1:
            if rows:
                await message.answer("Исправить запись по сообщению не вышло. Измените её в /last")
            return
        row, e = rows[0], found[0]
        category = row["category"] if plain(e.note) == plain(row["note"]) and e.income == bool(row["income"]) else e.category
        # «вчера кофе» день не сбивает: без даты в тексте остаётся тот день, который был
        same_day = read(message.text, date.fromisoformat(row["day"]), words)
        day = e.day if e.day != user.today else same_day.day
        await db.run("UPDATE entries SET amount = ?, note = ?, category = ?, income = ?, day = ? WHERE id = ?", e.amount, e.note, category, e.income, day.isoformat(), row["id"])
        text, kb = await entry_card(await mine(user.id, row["id"]), user)
        try:
            await app.bot.edit_message_text(text, chat_id=user.id, message_id=row["card"], reply_markup=kb)
        except TelegramAPIError:
            await message.answer(text, reply_markup=kb)

    @r.message()
    async def not_text(message: Message) -> None:
        await message.answer("Пока понимаю только текст: «кофе 900».")


__all__ = ["ABOUT", "STEPS", "build"]
