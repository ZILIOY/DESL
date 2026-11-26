PRAGMA foreign_keys = ON;

CREATE TABLE members (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE workshops (id INTEGER PRIMARY KEY, title TEXT NOT NULL);
CREATE TABLE attendance (
    member_id INTEGER NOT NULL REFERENCES members(id),
    workshop_id INTEGER NOT NULL REFERENCES workshops(id),
    PRIMARY KEY (member_id, workshop_id)
);

INSERT INTO members VALUES (1, 'Alice'), (2, 'Bob'), (3, 'Cara');
INSERT INTO workshops VALUES (1, 'SQL Basics'), (2, 'Data Visualization'), (3, 'Python Basics');
INSERT INTO attendance VALUES (1, 1), (1, 2), (2, 1), (2, 3), (3, 1);
