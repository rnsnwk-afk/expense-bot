"""Разговоры с ботом целиком: что человек пишет и что видит."""
import io
import unittest

from openpyxl import load_workbook

from tests.fake import BotCase


class Expenses(BotCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.anna = self.person("Аня")
        await self.anna.says("/start")

    @property
    def text(self):
        return self.anna.last.text.replace("\u00a0", " ")

    async def test_simple(self):
        await self.anna.says("кофе 900")
        self.assertEqual(self.text, "☕️ Кафе: 900 ₸\nКофе\n\nСегодня 900 ₸, за декабрь 900 ₸")
        await self.anna.says("вчера такси 2 500")
        self.assertEqual(self.text, "🚕 Транспорт: 2 500 ₸\nТакси\nВчера\n\nСегодня 900 ₸, за декабрь 3 400 ₸")
        await self.anna.says("+350 000 зарплата")
        self.assertEqual(self.text, "💰 Зарплата: +350 000 ₸\n\nДоходов за декабрь: 350 000 ₸")

    async def test_several_lines(self):
        await self.anna.says("кофе 900\nтакси 1500\nпривет")
        self.assertEqual(self.text, "Записал 2 строки:\n☕️ Кофе: 900 ₸\n🚕 Такси: 1 500 ₸\n\nВсего 2 400 ₸\n\nНе понял: привет")
        await self.anna.taps("Изменить")
        self.assertIn("Сегодня\n1. 🚕 Такси: 1 500 ₸\n2. ☕️ Кофе: 900 ₸", self.text)

    async def test_learns_category(self):
        anna = self.anna
        await anna.says("бублик 300")
        self.assertIn("📦 Другое", self.text)
        await anna.taps("Другая категория")
        self.assertEqual(await anna.taps("Кафе"), "Запомнил: Бублик")
        self.assertIn("☕️ Кафе: 300 ₸", self.text)
        await anna.says("бублик с маком 400")
        self.assertIn("☕️ Кафе: 400 ₸", self.text)

    async def test_own_category(self):
        anna = self.anna
        await anna.says("саженцы 5000")
        await anna.taps("Другая категория")
        await anna.taps("Своя категория")
        await anna.says("дача 2")
        self.assertIn("без цифр", self.text)
        await anna.says("дача")
        self.assertIn("🏷 Дача: 5 000 ₸\nСаженцы", self.text)
        await anna.says("саженцы 100")
        self.assertIn("🏷 Дача: 100 ₸", self.text)
        await anna.says("/month")
        self.assertEqual(anna.last.kind, "photo")

    async def test_limit(self):
        anna = self.anna
        await anna.says("/limit")
        await anna.says("много")
        await anna.says("100 000")
        self.assertIn("Лимит на месяц: 100 000 ₸", self.text)
        await anna.says("аренда 70000")
        self.assertIn("До лимита 30 000 ₸, это по 3 333 ₸ в день", self.text)
        await anna.says("продукты 12000")
        self.assertEqual(self.text, "⚠️ Потрачено 82% лимита\nОсталось 18 000 ₸, до конца месяца 8 дней.")
        await anna.says("кофе 1000")
        self.assertNotIn("⚠️", self.text, "предупреждение приходит один раз")
        await anna.says("куртка 20000")
        self.assertIn("⛔️ Лимит на месяц кончился\nПотрачено 103 000 ₸ из 100 000 ₸", self.text)
        await anna.says("/limit 200к")
        self.assertIn("осталось 97 000 ₸", self.text)
        await anna.says("/limit")
        await anna.taps("Убрать лимит")
        await anna.says("кофе 900")
        self.assertNotIn("лимит", self.text.lower())

    async def test_edit_own_message(self):
        anna = self.anna
        note = await anna.says("вчера кофе 900")
        card = anna.last
        await anna.edits(note, "кофе с собой 1900")
        self.assertIn("☕️ Кафе: 1 900 ₸\nКофе с собой\nВчера", card.text.replace("\u00a0", " "))
        self.assertEqual(await self.db.value("SELECT count(*) FROM entries"), 1)
        await anna.edits(note, "передумал")
        self.assertIn("не вышло", self.text)

    async def test_delete_and_restore(self):
        anna = self.anna
        await anna.says("кофе 900")
        await anna.taps("Удалить")
        self.assertEqual(self.text, "Удалено: Кофе, 900 ₸")
        await anna.taps("Вернуть")
        self.assertIn("за декабрь 900 ₸", self.text)

    async def test_month_report(self):
        anna = self.anna
        await anna.says("20.11 кофе 1000\n30.11 продукты 9000\nкофе 1500\nтакси 1500\n+10000 зарплата")
        await anna.says("/month")
        self.assertEqual((anna.last.kind, self.text), ("photo", "Декабрь 2026: 3 000 ₸\nВ среднем 130 ₸ в день\nДоходы 10 000 ₸, осталось 7 000 ₸"))
        await anna.taps("‹ Ноябрь")
        self.assertIn("Ноябрь 2026: 10 000 ₸", self.text)
        await anna.taps("‹ Октябрь")
        self.assertIn("Октябрь 2026\nРасходов нет", self.text)
        await anna.taps("Ноябрь ›")
        self.assertIn("Ноябрь 2026", self.text)
        self.assertEqual(sum(n.kind == "photo" for n in anna.notes), 1, "листание не засоряет чат")

    async def test_table(self):
        anna = self.anna
        await anna.says("/table")
        self.assertIn("Записей пока нет", self.text)
        await anna.says("кофе 900,50\n+5000 возврат\n10.12 =cmd 100")
        await anna.says("/table")
        self.assertEqual((anna.last.kind, anna.last.fields["document"]["file_name"], self.text), ("document", "Расходы по 2026-12-23.xlsx", "3 записи"))
        book = load_workbook(io.BytesIO(anna.last.file))
        rows = [[c.value for c in row] for row in book.active.iter_rows()]
        self.assertEqual(rows[0], ["Дата", "Расход", "Доход", "Категория", "Описание"])
        self.assertEqual([f"{rows[1][0]:%d.%m.%Y}", *rows[1][1:]], ["10.12.2026", 100, None, "Другое", "Cmd"])
        self.assertEqual(rows[2][1:], [900.5, None, "Кафе", "Кофе"])
        self.assertEqual(rows[-1][:2], ["Итого", "=SUBTOTAL(9,B2:B4)"])

    async def test_months_do_not_mix(self):
        await self.anna.says("кофе 900")
        await self.forward(days=10)
        await self.anna.says("чай 100")
        self.assertIn("за январь 100 ₸", self.text)

    async def test_night_belongs_to_local_day(self):
        self.clock = self.clock.replace(hour=1, day=1, month=12)
        await self.anna.says("такси 900")
        self.assertEqual(await self.db.value("SELECT day FROM entries"), "2026-12-01")

    async def test_settings(self):
        anna = self.anna
        await anna.says("/settings")
        await anna.taps("$")
        await anna.says("кофе 4.5")
        self.assertIn("Кафе: 4,50 $", self.text)

    async def test_strangers_cannot_touch(self):
        await self.anna.says("секрет 900")
        oleg, note = self.person("Олег"), self.anna.last
        await oleg.says("/start")
        await oleg.taps("Удалить", note=note)
        await oleg.taps("Другая категория", note=note)
        self.assertNotIn("секрет", oleg.screen.lower())
        self.assertEqual(await self.db.value("SELECT gone FROM entries"), 0)

    async def test_odd_input(self):
        for text in ("<b>кофе</b> & 900", "/nope", "просто так", "9" * 30, "кофе 0", "\n".join(["кофе 1"] * 51)):
            await self.anna.says(text)
        await self.anna.sends("photo")
        self.assertIn("<b>кофе</b> &", self.anna.screen)
        self.assertEqual(await self.db.value("SELECT count(*) FROM entries"), 1)


if __name__ == "__main__":
    unittest.main()
