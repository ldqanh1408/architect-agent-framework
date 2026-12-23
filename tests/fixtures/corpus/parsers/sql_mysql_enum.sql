-- MySQL: backtick identifiers, an inline ENUM column, a string holding "--", and a NOT IN exclusion list.
CREATE TABLE `orders` (
  id int,
  status ENUM('new','paid') NOT NULL,
  note text DEFAULT 'a--b',
  kind text CHECK (kind IN ('x','y')),
  flag text CHECK (flag NOT IN ('z'))
);
