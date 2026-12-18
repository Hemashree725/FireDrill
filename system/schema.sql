CREATE TABLE menu (item TEXT PRIMARY KEY, price_paise INTEGER);
INSERT INTO menu VALUES ('Dosa', 6000), ('Idli', 4000), ('Thali', 12000);
CREATE TABLE price_history (item TEXT, price_paise INTEGER, changed_on TEXT, changed_by TEXT);
INSERT INTO price_history VALUES
  ('Thali', 11000, '2026-03-01', 'Lakshmi'), ('Dosa', 6000, '2026-04-10', 'Lakshmi'),
  ('Idli', 4000, '2026-04-10', 'Lakshmi'), ('Thali', 12000, '2026-09-01', 'Lakshmi');
CREATE TABLE orders (id INTEGER PRIMARY KEY, customer TEXT, item TEXT, qty INTEGER, amount REAL, status TEXT);
INSERT INTO orders (customer, item, qty, amount, status) VALUES
  ('Kavya', 'Thali', 2, 240, 'CONFIRMED'), ('Rohan', 'Dosa', 1, 60, 'CONFIRMED'),
  ('Meera', 'Idli', 4, 160, 'CONFIRMED'), ('Imran', 'Thali', 1, 120, 'CONFIRMED'),
  ('Divya', 'Dosa', 3, 180, 'CONFIRMED');
