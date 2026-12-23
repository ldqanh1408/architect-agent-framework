-- CREATE TABLE ignored_ghost (id INT);
CREATE TABLE accounts (
    account_id INTEGER PRIMARY KEY,
    owner_name TEXT NOT NULL,
    status TEXT CHECK (status IN ('active', 'frozen'))
);

CREATE TYPE entry_kind AS ENUM ('debit', 'credit');
