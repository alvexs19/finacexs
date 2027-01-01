import csv
import io
import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import app


class FinanceApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "finance.db"
        app.initialize_database(self.db_path, legacy_path=Path(self.temp_dir.name) / "no-legacy.db")
        self.server = app.create_server(self.db_path, 0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = "http://127.0.0.1:{}".format(self.server.server_port)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.temp_dir.cleanup()

    def call(self, path, method="GET", data=None):
        body = json.dumps(data).encode("utf-8") if data is not None else None
        request = urllib.request.Request(
            self.base + path, data=body, method=method,
            headers={"Content-Type": "application/json"} if body else {},
        )
        try:
            response = urllib.request.urlopen(request)
        except urllib.error.HTTPError as error:
            response = error
        result = response.status, response.headers, response.read()
        response.close()
        return result

    def add(self, data):
        status, _, body = self.call("/api/transactions", "POST", data)
        self.assertEqual(status, 201, body)
        return json.loads(body)["transaction"]["id"]

    def test_api_crud_validation_and_filters(self):
        payload = {
            "date": "2026-03-05", "type": "despesa", "description": "Compra teste",
            "amount": "12.34", "classification": "variável", "category": "Mercado",
        }
        transaction_id = self.add(payload)
        status, _, body = self.call("/api/transactions?month=2026-03&type=despesa&classification=vari%C3%A1vel")
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(body)["transactions"]), 1)

        payload["description"] = "Compra atualizada"
        status, _, body = self.call("/api/transactions/{}".format(transaction_id), "PUT", payload)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["transaction"]["description"], "Compra atualizada")
        status, _, body = self.call("/api/transactions", "POST", dict(payload, amount="-5"))
        self.assertEqual(status, 400)
        status, _, _ = self.call("/api/transactions/{}".format(transaction_id), "DELETE")
        self.assertEqual(status, 200)
        status, _, _ = self.call("/api/transactions/{}".format(transaction_id), "DELETE")
        self.assertEqual(status, 404)

    def test_serves_legacy_inspired_dashboard_and_modal(self):
        for path, expected in (
            ("/", b'<dialog id="transaction-dialog"'),
            ("/styles.css", b"--purple: #a78bfa"),
            ("/app.js", b"function drawDistribution()"),
        ):
            status, _, body = self.call(path)
            self.assertEqual(status, 200)
            self.assertIn(expected, body)

    def test_dashboard_totals_distribution_and_six_month_series(self):
        self.add({"date": "2026-03-02", "type": "entrada", "description": "Salário teste",
                  "amount": 1000, "classification": "fixa"})
        self.add({"date": "2026-03-03", "type": "entrada", "description": "Bônus teste",
                  "amount": 100, "classification": "bônus"})
        self.add({"date": "2026-03-04", "type": "despesa", "description": "Conta teste",
                  "amount": 200, "classification": "fixa", "category": "Moradia"})
        self.add({"date": "2026-03-05", "type": "investimento", "description": "Aporte teste",
                  "amount": 50, "movement": "aporte"})
        self.add({"date": "2026-03-06", "type": "investimento", "description": "Rendimento teste",
                  "amount": 10, "movement": "rendimento"})
        result = app.dashboard(self.db_path, "2026-03")
        self.assertEqual(result["totals"], {
            "entradas": 1100, "despesas": 200, "aportes": 50, "rendimentos": 10, "saldo": 860,
        })
        self.assertEqual(result["details"]["fixed_income"], 1000)
        self.assertEqual(result["details"]["bonus_income"], 100)
        self.assertEqual(result["details"]["fixed_expenses"], 200)
        self.assertEqual(result["details"]["all_contributions"], 50)
        self.assertEqual(result["details"]["return_ratio"], 20.0)
        self.assertEqual(result["distribution"]["expenses_by_category"], {"Moradia": 200})
        self.assertEqual(result["distribution"]["income_by_classification"], {"fixa": 1000, "bônus": 100})
        self.assertEqual(result["distribution"]["investments_by_movement"], {"aporte": 50, "rendimento": 10})
        self.assertEqual(len(result["six_months"]), 6)
        self.assertEqual(result["six_months"][-1], {"month": "2026-03", "entradas": 1100, "despesas": 200, "aportes": 50})
        self.assertNotIn("rendimentos", result["six_months"][-1])

    def test_dashboard_sums_in_integer_cents(self):
        for date, description in (("2026-03-02", "Dez centavos"), ("2026-03-03", "Vinte centavos")):
            self.add({"date": date, "type": "entrada", "description": description,
                      "amount": "0.10" if description.startswith("Dez") else "0.20",
                      "classification": "variável"})
        result = app.dashboard(self.db_path, "2026-03")
        self.assertEqual(result["totals"]["entradas"], 0.3)
        self.assertEqual(result["distribution"]["income_by_classification"]["variável"], 0.3)

    def test_csv_formula_mitigation(self):
        self.add({"date": "2026-03-02", "type": "entrada", "description": "=HYPERLINK(\"bad\")",
                  "amount": 10, "classification": "variável"})
        status, headers, body = self.call("/api/export.csv?month=2026-03")
        self.assertEqual(status, 200)
        self.assertIn("text/csv", headers["Content-Type"])
        rows = list(csv.reader(io.StringIO(body.decode("utf-8-sig"))))
        self.assertEqual(rows[1][2], "'=HYPERLINK(\"bad\")")


class FinanceLogicTests(unittest.TestCase):
    def test_validation_and_money_rounding(self):
        data = {"date": "2026-01-01", "type": "entrada", "description": "Teste",
                "amount": "1.235", "classification": "fixa"}
        self.assertEqual(app.validate_transaction(data)["amount_cents"], 124)
        with self.assertRaises(ValueError):
            app.validate_transaction(dict(data, date="31/01/2026"))
        with self.assertRaises(ValueError):
            app.validate_transaction(dict(data, classification="aporte"))
        with self.assertRaises(ValueError):
            app.validate_transaction(dict(data, type="despesa", classification="bônus", category="Teste"))

    def test_legacy_database_imported_then_removed(self):
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            legacy = directory / "legacy.db"
            destination = directory / "user-data" / "finance.db"
            import sqlite3
            with sqlite3.connect(legacy) as connection:
                connection.execute(
                    "CREATE TABLE transactions (id INTEGER, date TEXT, type TEXT, description TEXT, amount REAL, classification TEXT)"
                )
                connection.execute(
                    "INSERT INTO transactions VALUES (7,'2025-12-01','income','Entrada de teste',125.50,'fixed')"
                )
                connection.execute(
                    "INSERT INTO transactions VALUES (8,'2025-12-01','income','Entrada de teste',125.50,'fixed')"
                )
            connection.close()
            app.initialize_database(destination, legacy_path=legacy)
            result = app.list_transactions(destination, {"month": "2025-12"})
            self.assertFalse(legacy.exists())
            self.assertTrue((directory / "user-data" / "finance.db.legacy").exists())
            self.assertEqual(len(result), 2)
            self.assertEqual(result[0]["amount"], 125.5)
            self.assertEqual(result[0]["classification"], "fixa")
            shutil.copy2(directory / "user-data" / "finance.db.legacy", legacy)
            app.initialize_database(destination, legacy_path=legacy)
            self.assertEqual(len(app.list_transactions(destination, {"month": "2025-12"})), 2)

    def test_existing_user_database_schema_is_migrated_without_dropping_source_table(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "finance.db"
            import sqlite3
            with sqlite3.connect(database) as connection:
                connection.execute(
                    """CREATE TABLE transactions (
                        id INTEGER PRIMARY KEY, date TEXT, type TEXT, description TEXT,
                        amount REAL, classification TEXT, category TEXT
                    )"""
                )
                connection.execute(
                    """INSERT INTO transactions VALUES
                       (42, '2026-04-12', 'despesa', 'Conta antiga', 87.65, 'fixed', 'Moradia')"""
                )
            connection.close()

            app.initialize_database(database, legacy_path=Path(directory) / "missing-legacy.db")
            result = app.list_transactions(database, {"month": "2026-04"})
            self.assertEqual(len(result), 1)
            self.assertEqual(result[0]["description"], "Conta antiga")
            self.assertEqual(result[0]["amount"], 87.65)
            self.assertEqual(result[0]["classification"], "fixa")
            self.assertEqual(result[0]["category"], "Moradia")
            with sqlite3.connect(database) as connection:
                archived_tables = connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE '_transactions_legacy%'"
                ).fetchall()
            connection.close()
            self.assertEqual(len(archived_tables), 1)
            app.initialize_database(database, legacy_path=Path(directory) / "missing-legacy.db")
            self.assertEqual(len(app.list_transactions(database, {"month": "2026-04"})), 1)

    def test_database_location_and_host_binding(self):
        with tempfile.TemporaryDirectory() as directory:
            custom = Path(directory) / "custom.db"
            from unittest.mock import patch
            with patch.dict(os.environ, {"FINANCE_DB_PATH": str(custom)}):
                self.assertEqual(app.default_db_path(), custom)
            server = app.create_server(custom, 0)
            try:
                self.assertEqual(server.server_address[0], "127.0.0.1")
                self.assertTrue(custom.exists())
            finally:
                server.server_close()


if __name__ == "__main__":
    unittest.main()
