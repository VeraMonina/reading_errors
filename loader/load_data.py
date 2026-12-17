# Загрузка данных из всех таблиц в MySQL
# запуск из папки проекта: python loader/load_data.py
import glob
import re

import mysql.connector
import pandas as pd

similarity = ["N/a", "очень плохое", "плохое", "промежуточное", "частичное", "практически полное", "полное"]
element_types = ["пропуск", "пауза", "обрыв", "псевдослово", "слово", "PP", "несколько слов", "смешанный тип"]
repeats = ["0", "1", "2", "3+"]

# что размечено в каждом виде файла: (слова из заголовка, список блоков колонок по порядку)
# блок = (название признака, варианты); порядок списка = в каком порядке читаем файлы
file_types = [
    ("тип использованных звуков", [("звуки", ["N/a", "те же звуки", "только похожие", "только непохожие", "смесь"])]),
    ("фонетическое сходство", [("фонетическое сходство", similarity)]),
    ("сегментная фонетика", [("сегментная фонетика", ["N/a", "отсутствие звука", "гласная", "согласная",
                                                      "сочетание гласных и согласных"])]),
    ("способ реализации", [("способ", ["послоговое/запинки/растяжения", "обрыв/пропуск слова", "замена",
                                       "удаление", "добавление", "перестановка", "взаимный обмен", "смесь",
                                       "повтор букв и слогов", "полный повтор"])]),
    ("тип полученного элемента", [("тип элемента", element_types), ("повторы до", repeats),
                                  ("повторы после", repeats),
                                  ("что затронуто", ["часть слова", "слово", "PP", "несколько слов"])]),
    ("грамматическое сходство", [("тип элемента", element_types), ("грамматическое сходство", similarity)]),
]


def to_number(text):
    # из ячейки достаём число; если пусто, то 1
    digits = re.findall(r"\d+", text)
    return max(1, int(digits[0])) if digits else 1


def read_file(path):
    # читаем таблицу и узнаём по заголовку, что в ней размечено
    table = pd.read_excel(path, header=None, dtype=str).fillna("")
    table = table.apply(lambda col: col.str.replace("\xa0", " ").str.strip())
    header_text = " ".join(table.iloc[:3].values.flatten()).lower()

    # грамматику проверяем первой, потому что в этом файле есть и другие заголовки
    for number in [5, 1, 4, 3, 0, 2]:
        if file_types[number][0] in header_text:
            break
    else:
        print("Пропускаю незнакомый файл", path)
        return None

    # колонка с кодом ребёнка в первой строке подписана буквой А
    code_col = [i for i, name in enumerate(table.iloc[0]) if name.upper() in ("А", "A")][0]
    rows = []
    for _, line in table.iterrows():
        row = line.tolist()
        # строки с заголовками и без кода ребёнка пропускаем
        if not re.fullmatch(r"\d+[fm]\d+", row[code_col]):
            continue

        attempt = to_number(row[code_col + 8])
        if attempt > 20:          # в данных есть опечатки вроде 117
            attempt = 1

        # после 10 общих колонок идут блоки, нужный вариант отмечен единицей
        features = []
        position = code_col + 10
        for category, names in file_types[number][1]:
            for i, mark in enumerate(row[position: position + len(names)]):
                if mark in ("1", "1.0"):
                    features.append((category, names[i]))
                    break
            position += len(names)

        rows.append({"code": row[code_col], "status": row[code_col + 1], "text": row[code_col + 2],
                     "correct": row[code_col + 4], "read_as": row[code_col + 5],
                     "attempt": attempt, "error_no": to_number(row[code_col + 9]),
                     "features": features})
    print("Прочитан файл", path, "строк:", len(rows))
    return number, rows


files = [read_file(path) for path in glob.glob("data/*.xlsx")]
files = sorted([f for f in files if f], key=lambda f: f[0])
if not files:
    raise SystemExit("В папке data нет подходящих xlsx файлов")


# объединяем файлы: одна и та же ошибка не должна записаться несколько раз
def full_key(r):
    return (r["code"], r["text"], r["correct"], r["read_as"], r["attempt"], r["error_no"])


def short_key(r):
    # без "как прочитал": в разных файлах его иногда записали чуть по-разному
    return (r["code"], r["text"], r["correct"], r["attempt"], r["error_no"])


mistakes = []
for number, rows in files:
    used = set()          # какие ошибки этот файл уже дополнил
    left = []

    # сначала ищем полные совпадения
    exact = {}
    for i, m in enumerate(mistakes):
        exact.setdefault(full_key(m), []).append(i)
    for r in rows:
        free = [i for i in exact.get(full_key(r), []) if i not in used]
        if free:
            used.add(free[0])
            for category, name in r["features"]:
                mistakes[free[0]]["marks"].setdefault(category, name)
        else:
            left.append(r)

    # потом для остальных пробуем без "как прочитал", иначе это новая ошибка
    similar = {}
    for i, m in enumerate(mistakes):
        similar.setdefault(short_key(m), []).append(i)
    for r in left:
        free = [i for i in similar.get(short_key(r), []) if i not in used]
        if free:
            i = free[0]
        else:
            i = len(mistakes)
            mistakes.append(dict(r, marks={}))
        used.add(i)
        for category, name in r["features"]:
            mistakes[i]["marks"].setdefault(category, name)

# статус ребёнка берём из любой строки, где он указан
statuses = {}
for number, rows in files:
    for r in rows:
        if r["status"]:
            statuses.setdefault(r["code"], r["status"])

# результаты тестов: делаем словарь "код ребёнка -> строка таблицы"
tests = pd.read_csv("data/ROC_balanced.csv")
tests = {row["subject"].strip(): row for _, row in tests.iterrows()}

con = mysql.connector.connect(host="127.0.0.1", port=3307, user="root",
                              password="secret", database="reading_errors")
cur = con.cursor()

# очищаем таблицы, чтобы скрипт можно было запускать повторно
# (сначала те, которые ссылаются на другие)
for name in ["mistake_log", "mistake_feature", "mistake", "feature", "child",
             "child_group", "reading_text"]:
    cur.execute(f"DELETE FROM {name}")

def get_id(table_name, id_col, value_col, value):
    # вернуть id записи, а если её ещё нет, то сначала добавить
    cur.execute(f"SELECT {id_col} FROM {table_name} WHERE {value_col} = %s", (value,))
    found = cur.fetchone()
    if found:
        return found[0]
    cur.execute(f"INSERT INTO {table_name} ({value_col}) VALUES (%s)", (value,))
    return cur.lastrowid


def add_child(code, status):
    # пол и возраст берём прямо из кода: 100f16 -> f, 16
    sex, age = re.match(r"\d+([fm])(\d+)", code).groups()
    test = tests.get(code)
    speed, score = None, None
    if test is not None:
        speed = None if pd.isna(test["text_RF"]) else int(test["text_RF"])
        score = None if pd.isna(test["dyslexia"]) else float(test["dyslexia"])
        if not status:
            status = "norma" if test["status"] == "norm" else "dyslexia"
    group_id = get_id("child_group", "group_id", "name", status or "неизвестно")
    cur.execute("""INSERT INTO child (code, sex, age, group_id, text_speed, dyslexia_score)
                   VALUES (%s, %s, %s, %s, %s, %s)""", (code, sex, int(age), group_id, speed, score))
    return cur.lastrowid


children = {}
features = {}
for m in mistakes:
    code = m["code"]
    if code not in children:
        children[code] = add_child(code, statuses.get(code, ""))

    text_id = get_id("reading_text", "text_id", "title", m["text"])

    cur.execute("""INSERT INTO mistake (child_id, text_id, attempt_no, error_no, correct_reading, read_as)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (children[code], text_id, m["attempt"], m["error_no"], m["correct"], m["read_as"] or None))
    mistake_id = cur.lastrowid

    # привязываем к ошибке все её признаки
    for pair in m["marks"].items():
        if pair not in features:
            cur.execute("INSERT INTO feature (category, name) VALUES (%s, %s)", pair)
            features[pair] = cur.lastrowid
        cur.execute("INSERT INTO mistake_feature (mistake_id, feature_id) VALUES (%s, %s)",
                    (mistake_id, features[pair]))

# дети, которые проходили тесты, но ошибок в таблицах у них нет
for code in tests:
    if code not in children:
        children[code] = add_child(code, "")

con.commit()      # всё сохраняется только если скрипт дошёл до конца
con.close()
print("Загружено детей:", len(children), "ошибок:", len(mistakes))
