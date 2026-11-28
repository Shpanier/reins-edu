-- The waiting list. Only what the form asks for, plus the day it was sent.
-- No address, no browser details, no time of day.
CREATE TABLE signups (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  created      TEXT    NOT NULL CHECK (created GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
  name         TEXT    NOT NULL,
  email        TEXT    NOT NULL COLLATE NOCASE UNIQUE,
  institution  TEXT    NOT NULL,
  course       TEXT    NOT NULL DEFAULT '',
  students     INTEGER CHECK (students IS NULL OR students BETWEEN 1 AND 10000),
  reason       TEXT    NOT NULL CHECK (reason IN ('no_computer', 'no_install', 'no_terminal', 'other')),
  reason_other TEXT    NOT NULL DEFAULT '',
  consent      INTEGER NOT NULL CHECK (consent = 1),
  lang         TEXT    NOT NULL CHECK (lang IN ('en', 'he'))
);

-- The daily ceiling counts the rows of one day.
CREATE INDEX signups_created ON signups (created);
