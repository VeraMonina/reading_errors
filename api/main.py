# API для базы с ошибками чтения (FastAPI + MySQL)
# документация и кнопки для проверки: http://localhost:8000/docs -- вот тоже та штука, с которой клод активно помогал
import os

import mysql.connector
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

app = FastAPI(title="Ошибки при чтении")   # само приложение, title виден в /docs


def run(sql, params=()):
    # общая функция: подключаемся, выполняем один запрос и закрываем соединение
    # хост и порт берутся из переменных окружения,чтобы была возможность запускать API и на локальной машине, и в Docker
    con = mysql.connector.connect(host=os.getenv("DB_HOST", "127.0.0.1"),
                                  port=int(os.getenv("DB_PORT", "3306")),
                                  user="api_user", password="api_pass", database="reading_errors")
    cur = con.cursor(dictionary=True)      # строки возравщаются в виде словарей
    cur.execute(sql, params)               # параметры передаются отдельно, чтобы избежать SQL-инъекций
    rows = cur.fetchall() if cur.with_rows else []   # у UPDATE и DELETE строк в ответе нет
    con.commit()                           # сохраняем изменения
    con.close()
    return rows


#  Проверка входных данных 
# что должно прийти в запросе (FastAPI сам проверит и вернёт ошибку 422)
class NewMistake(BaseModel):
    child_code: str = Field(pattern=r"^\d+[fm]\d+$")   # код ребёнка: цифры, f или m, снова цифры (чтобы все коды были в одном формате)
    text_title: str = Field(min_length=1)              # название текста, не пустое (потому что по эксперементу изначальному это важно)
    attempt_no: int = Field(ge=1, le=20)               # номер попытки от 1 до 20 (попытка прочитать отрывок или слово)
    correct_reading: str = Field(min_length=1, max_length=255)   # как надо было прочитать
    read_as: str = Field(min_length=1, max_length=1000)          # как прочитал ребёнок


class Fix(BaseModel):
    # при исправлении можно поменять только то, как прочитал ребёнок 
    # это вообще очень важно, потому что иногда вовремя мастеркой мы находили реальные ошибки в базе, и их нужно было исправлять
    read_as: str = Field(min_length=1, max_length=1000)


def find(mistake_id):
    # найти ошибку по id или вернуть 404
    rows = run("SELECT * FROM mistake WHERE mistake_id = %s", (mistake_id,))
    if not rows:
        raise HTTPException(404, "Ошибка с таким id не найдена")
    return rows[0]




# подсчет и поиск разных типов данных

# сравнение групп: сколько детей и ошибок в каждой
@app.get("/stats")
def stats():
    # LEFT JOIN сохраняет детей без ошибок, DISTINCT не даёт посчитать ребёнка дважды
    # ну по сути запрос, как был в основной части, так и остался, только теперь он в API
    return run("""
        SELECT g.name, COUNT(DISTINCT c.child_id) AS children, COUNT(m.mistake_id) AS mistakes
        FROM child_group g
        JOIN child c ON c.group_id = g.group_id
        LEFT JOIN mistake m ON m.child_id = c.child_id
        GROUP BY g.name""")


# все ошибки одного ребёнка по его коду
# можно протестить разных детей, например: http://localhost:8000/children/223m15/mistakes
# или http://localhost:8000/children/140m14/mistakes
# или_v.2.0 можно вставить коды детей вручную 223m15 // 140m14
@app.get("/children/{code}/mistakes")
def child_mistakes(code: str):
    # если такого кода нет, вернётся пустой список
    return run("""
        SELECT m.mistake_id, t.title, m.attempt_no, m.correct_reading, m.read_as
        FROM mistake m
        JOIN child c ON c.child_id = m.child_id
        JOIN reading_text t ON t.text_id = m.text_id
        WHERE c.code = %s""", (code,))


# Create: добавить новую ошибку (201 = запись создана)
@app.post("/mistakes", status_code=201)
def create(body: NewMistake):
    # отдельное соединение: CALL и SELECT @new_id должны идти в одной сессии
    con = mysql.connector.connect(host=os.getenv("DB_HOST", "127.0.0.1"),
                                  port=int(os.getenv("DB_PORT", "3306")),
                                  user="api_user", password="api_pass", database="reading_errors")
    cur = con.cursor()
    try:
        # вызываем процедуру, id новой записи вернётся в @new_id
        cur.execute("CALL add_mistake(%s, %s, %s, %s, %s, @new_id)",
                    (body.child_code, body.text_title, body.attempt_no,
                     body.correct_reading, body.read_as))
        cur.execute("SELECT @new_id")
        new_id = cur.fetchone()[0]
        con.commit()
    except mysql.connector.Error as e:
        # например, "Ребёнок с таким кодом не найден"
        raise HTTPException(422, e.msg)
    finally:
        con.close()        # соединение закрывается и при успехе, и при ошибке
    return {"mistake_id": new_id}


# Read: получить одну ошибку
# можно протестировать, например: http://localhost:8000/mistakes/7767
@app.get("/mistakes/{mistake_id}")
def read(mistake_id: int):
    return find(mistake_id)


# Update: исправить прочтение
@app.put("/mistakes/{mistake_id}")
def update(mistake_id: int, body: Fix):
    find(mistake_id)       # сначала проверяем, что запись есть (иначе 404)
    run("UPDATE mistake SET read_as = %s WHERE mistake_id = %s", (body.read_as, mistake_id))
    return find(mistake_id)    # возвращаем уже обновлённую запись


# Delete: удалить ошибку
@app.delete("/mistakes/{mistake_id}")
def delete(mistake_id: int):
    find(mistake_id)       # 404, если удалять нечего
    run("DELETE FROM mistake WHERE mistake_id = %s", (mistake_id,))
    return {"deleted": mistake_id}
