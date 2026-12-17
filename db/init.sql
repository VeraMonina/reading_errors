SET NAMES utf8mb4; -- для корректного хранения русских букв и символа ё


-- группы детей: norma, norma_0.5, dyslexia 
CREATE TABLE child_group (
    group_id INT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(50) NOT NULL UNIQUE
);

-- дети; text_speed и dyslexia_score взяты из тестов (есть не у всех)
-- по ROC_balanced, просто обрабатываем всю инфу, которая там есть
CREATE TABLE child (
    child_id INT AUTO_INCREMENT PRIMARY KEY,
    code VARCHAR(20) NOT NULL UNIQUE,          -- например 100f16
    sex CHAR(1) NOT NULL,
    age INT NOT NULL,
    group_id INT NOT NULL,
    text_speed INT,
    dyslexia_score DECIMAL(3,2),
    CHECK (sex IN ('f', 'm')),
    CHECK (age BETWEEN 6 AND 30),
    FOREIGN KEY (group_id) REFERENCES child_group(group_id)
);

-- тексты, которые читали дети
CREATE TABLE reading_text (
    text_id INT AUTO_INCREMENT PRIMARY KEY,
    title VARCHAR(100) NOT NULL UNIQUE
);

-- признаки ошибок из разных файлов: category = что размечали, name = какая отметка
CREATE TABLE feature (
    feature_id INT AUTO_INCREMENT PRIMARY KEY,
    category VARCHAR(50) NOT NULL,             -- например "способ"
    name VARCHAR(60) NOT NULL,                 -- например "замена"
    UNIQUE (category, name)
);

-- главная таблица: одна строка = одна ошибка при чтении
CREATE TABLE mistake (
    mistake_id INT AUTO_INCREMENT PRIMARY KEY,
    child_id INT NOT NULL,
    text_id INT NOT NULL,
    attempt_no INT NOT NULL,                   -- номер попытки
    error_no INT NOT NULL DEFAULT 1,           -- номер ошибки внутри попытки
    correct_reading VARCHAR(255) NOT NULL,      -- как надо было прочитать
    read_as VARCHAR(1000) COLLATE utf8mb4_0900_as_cs,   -- учитываем ударение (заглавные) и ё
    CHECK (attempt_no BETWEEN 1 AND 20),
    CHECK (error_no >= 1),
    FOREIGN KEY (child_id) REFERENCES child(child_id),
    FOREIGN KEY (text_id) REFERENCES reading_text(text_id),
    -- индекс для частого поиска: ошибки ребёнка в конкретном тексте
    INDEX idx_child_text (child_id, text_id)
);

-- Связующая таблица между ошибками (mistake) и признаками (feature).
-- У одной ошибки может быть несколько признаков (например, способ "замена"
-- и при этом "практически полное" фонетическое сходство), и один признак
-- встречается у многих ошибок. Это связь "многие ко многим", напрямую её
-- сделать нельзя, поэтому нужна отдельная таблица.
-- Одна строка означает: у такой-то ошибки есть такой-то признак.
CREATE TABLE mistake_feature (
    mistake_id INT NOT NULL,      -- номер ошибки из таблицы mistake
    feature_id INT NOT NULL,      -- номер признака из таблицы feature

    -- первичный ключ из двух столбцов: один и тот же признак
    -- нельзя привязать к одной ошибке дважды
    PRIMARY KEY (mistake_id, feature_id),

    -- нельзя сослаться на несуществующую ошибку;
    -- если ошибку удалить, её связи с признаками удалятся сами (CASCADE)
    FOREIGN KEY (mistake_id) REFERENCES mistake(mistake_id) ON DELETE CASCADE,

    -- нельзя сослаться на несуществующий признак;
    -- а удалить признак, который где-то используется, база не даст
    FOREIGN KEY (feature_id) REFERENCES feature(feature_id)
);

-- журнал исправлений, его заполняет триггер
CREATE TABLE mistake_log (
    log_id INT AUTO_INCREMENT PRIMARY KEY,
    mistake_id INT NOT NULL,
    old_read_as VARCHAR(1000),
    new_read_as VARCHAR(1000),
    changed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

DELIMITER //

-- триггер: если исправили "как прочитал", сохраняем старое и новое значение
CREATE TRIGGER mistake_after_update
AFTER UPDATE ON mistake FOR EACH ROW
BEGIN
    IF NOT (OLD.read_as <=> NEW.read_as) THEN
        INSERT INTO mistake_log (mistake_id, old_read_as, new_read_as)
        VALUES (OLD.mistake_id, OLD.read_as, NEW.read_as);
    END IF;
END//

-- Процедура добавляет новую ошибку. Пользователю не нужно знать внутренние id:
-- он передаёт код ребёнка и название текста, а номера процедура находит сама.
CREATE PROCEDURE add_mistake(
    IN p_code VARCHAR(20),       -- код ребёнка, например 100f16
    IN p_title VARCHAR(100),     -- название текста
    IN p_attempt INT,            -- номер попытки чтения
    IN p_correct VARCHAR(255),   -- как нужно было прочитать
    IN p_read_as VARCHAR(1000),  -- как прочитал ребёнок
    OUT p_id INT                 -- сюда вернётся номер новой записи
)
BEGIN
    -- переменные для найденных номеров
    DECLARE v_child INT;
    DECLARE v_text INT;

    -- ищем ребёнка и текст; если их нет, в переменной окажется NULL
    SET v_child = (SELECT child_id FROM child WHERE code = p_code);
    SET v_text = (SELECT text_id FROM reading_text WHERE title = p_title);

    -- SIGNAL останавливает процедуру и отправляет понятное сообщение об ошибке
    -- (45000 означает "ошибка, заданная пользователем")
    IF v_child IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Ребёнок с таким кодом не найден';
    END IF;
    IF v_text IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Текст с таким названием не найден';
    END IF;

    -- всё нашлось, добавляем ошибку (error_no по умолчанию будет 1)
    INSERT INTO mistake (child_id, text_id, attempt_no, correct_reading, read_as)
    VALUES (v_child, v_text, p_attempt, p_correct, p_read_as);

    -- номер только что добавленной строки
    SET p_id = LAST_INSERT_ID();
END//

DELIMITER ;

-- пользователь для API: может работать с данными, но не может удалять таблицы
CREATE USER 'api_user'@'%' IDENTIFIED BY 'api_pass';
GRANT SELECT, INSERT, UPDATE, DELETE, EXECUTE ON reading_errors.* TO 'api_user'@'%';
