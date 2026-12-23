import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from bot.money import guess, month_start, read, read_all, show_money

TODAY = date(2026, 12, 23)  # среда

# что написали | сумма | описание | категория | день
LINES = """
кофе 900 | 900 | Кофе | cafe | 23.12
900 кофе | 900 | Кофе | cafe | 23.12
такси 2 500 | 2500 | Такси | transport | 23.12
такси 2500 тг | 2500 | Такси | transport | 23.12
обед 3к | 3000 | Обед | cafe | 23.12
обед 2.5к | 2500 | Обед | cafe | 23.12
кроссовки 45 тыс | 45000 | Кроссовки | clothes | 23.12
ноутбук 1,2 млн | 1200000 | Ноутбук | tech | 23.12
хлеб 150,50 | 150.5 | Хлеб | food | 23.12
подписка $20 | 20 | Подписка | fun | 23.12
кино 1500₸ | 1500 | Кино | fun | 23.12
вчера такси 1200 | 1200 | Такси | transport | 22.12
позавчера аптека 3400 | 3400 | Аптека | health | 21.12
в понедельник стрижка 5000 | 5000 | Стрижка | beauty | 21.12
12.12 аренда 180 000 | 180000 | Аренда | home | 12.12
5 декабря интернет 6500 | 6500 | Интернет | phone | 05.12
31.12 подарки 20000 | 20000 | Подарки | gifts | 31.12.2025
молоко 2 л 890 | 890 | Молоко 2 л | food | 23.12
кофе 2 шт 1800 | 1800 | Кофе 2 шт | cafe | 23.12
корм 5 кг 7000 | 7000 | Корм 5 кг | pets | 23.12
потратил 700 на автобус | 700 | Автобус | transport | 23.12
1500 | 1500 |  | other | 23.12
1 500 000 | 1500000 |  | other | 23.12
шаурма - 1700 | 1700 | Шаурма | cafe | 23.12
Magnum 12 345 | 12345 | Magnum | food | 23.12
что-то странное 100 | 100 | Что-то странное | other | 23.12
""".strip().splitlines()


class Reading(unittest.TestCase):
    def test_lines(self):
        for line in LINES:
            text, amount, note, category, day = (x.strip() for x in line.split("|"))
            with self.subTest(text):
                e = read(text, TODAY)
                got = f"{e.day:%d.%m}" + (f".{e.day.year}" if e.day.year != 2026 else "")
                self.assertEqual((e.amount / 100, e.note, e.category, got, e.income), (float(amount), note, category, day, False))

    def test_income(self):
        for text, amount, category in (("+350000 зарплата", 350000, "salary"), ("зарплата 350 000", 350000, "salary"), ("+5к Олег", 5000, "income"), ("возврат 1200", 1200, "back")):
            with self.subTest(text):
                e = read(text, TODAY)
                self.assertEqual((e.amount / 100, e.category, e.income), (amount, category, True))

    def test_no_amount(self):
        for text in ("привет", "", "молоко 2 л", "0", "кофе 0", "...", "₸", "😀"):
            with self.subTest(text):
                self.assertIsNone(read(text, TODAY))

    def test_future_dates_are_not_dates(self):
        self.assertEqual(read("30.12.2026 билет 500", TODAY).day, TODAY)
        self.assertEqual(read("31.02 билет 500", TODAY).day, TODAY)

    def test_learning(self):
        self.assertEqual(guess("Бублик"), "other")
        self.assertEqual(guess("Бублик у дома", {"бублик": "cafe"}), "cafe")
        self.assertEqual(guess("Кофе", {"кофе": "food"}), "food", "правка человека важнее словаря")
        self.assertEqual(guess("Кофе", {"кофе": "salary"}), "cafe", "расход не попадёт в доходы")

    def test_words_are_not_confused(self):
        """«Бар» не должен ловить баранину, а «зал» — залог."""
        words = {
            "Баранина": "food", "Бар с друзьями": "fun", "Залог": "other", "Зал": "sport", "Газета": "other", "Газ": "home",
            "Котлеты": "food", "Корм коту": "pets", "Клубника": "other", "Клуб": "fun", "Чайник": "other", "Чай": "cafe",
            "Крем-брюле": "beauty", "Симпатия": "other", "Симка": "phone", "Турка для кофе": "cafe", "Тур в Турцию": "travel", "Сокол": "other", "Сок": "food",
        }
        self.assertEqual({w: guess(w) for w in words}, words)

    def test_many(self):
        entries, failed = read_all("кофе 900\n\nтакси 1500\nпривет\nхлеб 200", TODAY)
        self.assertEqual(([e.note for e in entries], failed), (["Кофе", "Такси", "Хлеб"], ["привет"]))

    def test_several_in_one_line(self):
        for text, expected in {
            "такси 2500 и обед 3к": ["Такси 2500 23.12", "Обед 3000 23.12"],
            "вчера такси 1 200, обед 3000 и кофе 900": ["Такси 1200 22.12", "Обед 3000 22.12", "Кофе 900 22.12"],
            "такси 2500 и вчера обед 3000": ["Такси 2500 23.12", "Обед 3000 22.12"],
            "кофе и булочка 1500": ["Кофе и булочка 1500 23.12"],
            "молоко 2 л и хлеб 500": ["Молоко 2 л и хлеб 500 23.12"],
            "хлеб 150,50": ["Хлеб 150 23.12"],
            "продукты 12 500, вчера": ["Продукты 12500 22.12"],
        }.items():
            with self.subTest(text):
                self.assertEqual([f"{e.note} {e.amount // 100} {e.day:%d.%m}" for e in read_all(text, TODAY)[0]], expected)

    def test_money(self):
        self.assertEqual([show_money(x).replace("\u00a0", " ") for x in (90000, 123456700, 1250, -5000)], ["900 ₸", "1 234 567 ₸", "12,50 ₸", "−50 ₸"])
        self.assertEqual((month_start(TODAY, -12), month_start(TODAY, 1)), (date(2025, 12, 1), date(2027, 1, 1)))


if __name__ == "__main__":
    unittest.main()
