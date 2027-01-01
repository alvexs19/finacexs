"""Aplicativo local de finanças pessoais, sem dependências externas."""

import csv
import datetime as dt
import io
import json
import os
import sqlite3
import sys
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


ROOT = Path(__file__).resolve().parent
TRANSACTION_TYPES = {"entrada", "despesa", "investimento"}
CLASSIFICATIONS = {"fixa", "variável", "bônus"}
MOVEMENTS = {"aporte", "rendimento"}
MAX_AMOUNT_CENTS = 99_999_999_999


def default_db_path():
    override = os.environ.get("FINANCE_DB_PATH")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA")
        if not base:
            base = str(Path.home() / "AppData" / "Local")
        return Path(base) / "FinanceXS" / "finance.db"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "FinanceXS" / "finance.db"
    base = os.environ.get("XDG_DATA_HOME")
    return (Path(base).expanduser() if base else Path.home() / ".local" / "share") / "financexs" / "finance.db"


def _connect(db_path):
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path))
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def _canonicalize_legacy_row(row, columns):
    values = dict(zip(columns, row))
    raw_date = values.get("date") or values.get("data")
    try:
        date = dt.date.fromisoformat(str(raw_date)[:10]).isoformat()
    except (TypeError, ValueError):
        return None
    raw_type = str(values.get("type") or values.get("tipo") or "").strip().lower()
    type_aliases = {"income": "entrada", "expense": "despesa", "investment": "investimento"}
    transaction_type = type_aliases.get(raw_type, raw_type)
    if transaction_type not in TRANSACTION_TYPES:
        return None
    try:
        if "amount_cents" in values or "valor_centavos" in values:
            cents = int(values.get("amount_cents", values.get("valor_centavos")))
        else:
            amount = Decimal(str(values.get("amount", values.get("valor"))))
            cents = int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if cents <= 0 or cents > MAX_AMOUNT_CENTS:
        return None
    classification = values.get("classification") or values.get("classificacao") or values.get("frequency")
    movement = values.get("movement") or values.get("movimento")
    if transaction_type in ("entrada", "despesa"):
        classification = str(classification or "").strip().lower()
        classification = {"fixed": "fixa", "variable": "variável", "bonus": "bônus"}.get(
            classification, classification
        )
        if classification not in CLASSIFICATIONS:
            classification = "variável"
        if transaction_type == "despesa" and classification == "bônus":
            classification = "variável"
        movement = None
    else:
        movement = str(movement or "").strip().lower()
        if movement not in MOVEMENTS:
            movement = "aporte"
        classification = None
    category = values.get("category") or values.get("categoria")
    if transaction_type == "despesa" and not category:
        category = "Outros"
    return (
        date,
        transaction_type,
        str(values.get("description") or values.get("descricao") or "Transação importada")[:160],
        cents,
        classification,
        str(category)[:80] if category else None,
        movement,
    )


def _import_legacy(connection, legacy_path):
    legacy = sqlite3.connect(str(legacy_path))
    legacy.row_factory = sqlite3.Row
    try:
        tables = [row[0] for row in legacy.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )]
        for table in tables:
            safe_table = table.replace('"', '""')
            columns = [row[1] for row in legacy.execute('PRAGMA table_info("{}")'.format(safe_table))]
            if not columns or not ({"date", "data"} & set(columns)) or not ({"type", "tipo"} & set(columns)):
                continue
            rows = legacy.execute('SELECT * FROM "{}"'.format(safe_table)).fetchall()
            _import_legacy_rows(connection, rows, columns)
    finally:
        legacy.close()


def _import_legacy_rows(connection, rows, columns):
    for row in rows:
        normalized = _canonicalize_legacy_row(row, columns)
        if normalized:
            connection.execute(
                """INSERT INTO transactions
                   (date, type, description, amount_cents, classification, category, movement)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                normalized,
            )


def initialize_database(db_path, legacy_path=None):
    """Create the schema and import a project-local legacy database if present."""
    path = Path(db_path)
    legacy = Path(legacy_path) if legacy_path else ROOT / "finance.db"
    import_legacy = legacy.exists() and legacy.resolve() != path.resolve()
    connection = _connect(path)
    try:
        existing_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(transactions)")
        }
        required = {"id", "date", "type", "description", "amount_cents", "classification", "category", "movement"}
        migrated_table = None
        if existing_columns and not required.issubset(existing_columns):
            migrated_table = "_transactions_legacy"
            suffix = 1
            while connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (migrated_table,)
            ).fetchone():
                suffix += 1
                migrated_table = "_transactions_legacy_{}".format(suffix)
            connection.execute('ALTER TABLE transactions RENAME TO "{}"'.format(migrated_table))

        connection.execute(
            """CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT NOT NULL,
                type TEXT NOT NULL CHECK(type IN ('entrada','despesa','investimento')),
                description TEXT NOT NULL,
                amount_cents INTEGER NOT NULL CHECK(amount_cents > 0),
                classification TEXT,
                category TEXT,
                movement TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(transactions)")}
        if not required.issubset(columns):
            raise RuntimeError("O banco existente tem uma tabela transactions incompatível.")
        if migrated_table:
            safe_table = migrated_table.replace('"', '""')
            old_columns = [
                row["name"] for row in connection.execute('PRAGMA table_info("{}")'.format(safe_table))
            ]
            old_rows = connection.execute('SELECT * FROM "{}"'.format(safe_table)).fetchall()
            _import_legacy_rows(connection, old_rows, old_columns)
        connection.execute(
            """CREATE TABLE IF NOT EXISTS legacy_imports (
                source_path TEXT PRIMARY KEY,
                imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        if import_legacy:
            source_key = str(legacy.resolve())
            imported = connection.execute(
                "SELECT 1 FROM legacy_imports WHERE source_path=?", (source_key,)
            ).fetchone()
            if not imported:
                _import_legacy(connection, legacy)
                connection.execute("INSERT INTO legacy_imports (source_path) VALUES (?)", (source_key,))
        connection.commit()
    finally:
        connection.close()
    if import_legacy:
        check = _connect(path)
        try:
            check.execute("SELECT COUNT(*) FROM transactions").fetchone()
        finally:
            check.close()
        archive = path.with_name(path.name + ".legacy")
        if archive.exists():
            archive = path.with_name("{}-{}.legacy".format(path.name, dt.datetime.now().strftime("%Y%m%d%H%M%S%f")))
        source = sqlite3.connect(str(legacy))
        archived = sqlite3.connect(str(archive))
        try:
            source.backup(archived)
            archived.commit()
        finally:
            archived.close()
            source.close()
        legacy.unlink()


def _parse_amount(value):
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("Informe um valor numérico válido.")
    if not amount.is_finite() or amount <= 0:
        raise ValueError("O valor deve ser maior que zero.")
    if amount > Decimal(MAX_AMOUNT_CENTS) / 100:
        raise ValueError("O valor informado está fora do limite permitido.")
    cents = int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if cents <= 0 or cents > MAX_AMOUNT_CENTS:
        raise ValueError("O valor informado está fora do limite permitido.")
    return cents


def validate_transaction(data):
    if not isinstance(data, dict):
        raise ValueError("Envie os dados da transação em formato JSON.")
    try:
        raw_date = data.get("date", "")
        date = dt.date.fromisoformat(str(raw_date)).isoformat()
        if raw_date != date:
            raise ValueError
    except ValueError:
        raise ValueError("Informe uma data válida no formato AAAA-MM-DD.")
    transaction_type = data.get("type")
    if not isinstance(transaction_type, str) or transaction_type not in TRANSACTION_TYPES:
        raise ValueError("Selecione entrada, despesa ou investimento.")
    if not isinstance(data.get("description"), str):
        raise ValueError("A descrição deve ser um texto.")
    description = data["description"].strip()
    if not description or len(description) > 160:
        raise ValueError("A descrição é obrigatória e deve ter até 160 caracteres.")
    cents = _parse_amount(data.get("amount"))
    classification = data.get("classification")
    category = str(data.get("category", "")).strip()
    movement = data.get("movement")
    if transaction_type in ("entrada", "despesa"):
        allowed_classifications = CLASSIFICATIONS if transaction_type == "entrada" else {"fixa", "variável"}
        if not isinstance(classification, str) or classification not in allowed_classifications:
            raise ValueError("Classificação inválida.")
        movement = None
        if transaction_type == "despesa":
            if not category or len(category) > 80:
                raise ValueError("Informe uma categoria de até 80 caracteres para a despesa.")
        else:
            category = ""
    else:
        if not isinstance(movement, str) or movement not in MOVEMENTS:
            raise ValueError("Selecione aporte ou rendimento.")
        classification = None
        category = ""
    return {
        "date": date,
        "type": transaction_type,
        "description": description,
        "amount_cents": cents,
        "classification": classification,
        "category": category or None,
        "movement": movement,
    }


def list_transactions(db_path, filters=None):
    filters = filters or {}
    clauses, params = [], []
    month = filters.get("month")
    if month:
        if not _valid_month(month):
            raise ValueError("Mês inválido. Use o formato AAAA-MM.")
        clauses.append("substr(date, 1, 7)=?")
        params.append(month)
    transaction_type = filters.get("type")
    if transaction_type:
        if transaction_type not in TRANSACTION_TYPES:
            raise ValueError("Tipo de transação inválido.")
        clauses.append("type=?")
        params.append(transaction_type)
    classification = filters.get("classification")
    if classification:
        if classification not in CLASSIFICATIONS | MOVEMENTS:
            raise ValueError("Classificação inválida.")
        clauses.append("(classification=? OR movement=?)")
        params.extend([classification, classification])
    search = str(filters.get("search", "")).strip()
    if search:
        clauses.append("(description LIKE ? ESCAPE '\\' OR category LIKE ? ESCAPE '\\')")
        escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        params.extend(["%" + escaped + "%", "%" + escaped + "%"])
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    connection = _connect(db_path)
    try:
        rows = connection.execute(
            "SELECT id, date, type, description, amount_cents, classification, category, movement "
            "FROM transactions" + where + " ORDER BY date DESC, id DESC",
            params,
        ).fetchall()
        return [_transaction_dict(row) for row in rows]
    finally:
        connection.close()


def _valid_month(month):
    try:
        return len(month) == 7 and dt.date.fromisoformat(month + "-01").strftime("%Y-%m") == month
    except (TypeError, ValueError):
        return False


def _transaction_dict(row):
    item = dict(row)
    item["amount"] = item.pop("amount_cents") / 100
    return item


def dashboard(db_path, month):
    if not _valid_month(month):
        raise ValueError("Mês inválido. Use o formato AAAA-MM.")
    connection = _connect(db_path)
    try:
        rows = connection.execute(
            """SELECT type, classification, category, movement, SUM(amount_cents) AS total
               FROM transactions WHERE substr(date,1,7)=?
               GROUP BY type, classification, category, movement""",
            (month,),
        ).fetchall()
        totals_cents = {"entradas": 0, "despesas": 0, "aportes": 0, "rendimentos": 0}
        details_cents = {
            "fixed_income": 0, "variable_income": 0, "bonus_income": 0,
            "fixed_expenses": 0, "variable_expenses": 0,
        }
        expenses, income_sources, investment_movements = {}, {}, {}
        for row in rows:
            amount = row["total"]
            if row["type"] == "entrada":
                totals_cents["entradas"] += amount
                income_sources[row["classification"]] = income_sources.get(row["classification"], 0) + amount
                if row["classification"] == "fixa":
                    details_cents["fixed_income"] += amount
                elif row["classification"] == "bônus":
                    details_cents["bonus_income"] += amount
                else:
                    details_cents["variable_income"] += amount
            elif row["type"] == "despesa":
                totals_cents["despesas"] += amount
                if row["classification"] == "fixa":
                    details_cents["fixed_expenses"] += amount
                else:
                    details_cents["variable_expenses"] += amount
                key = row["category"] or "Outros"
                expenses[key] = expenses.get(key, 0) + amount
            elif row["movement"] == "aporte":
                totals_cents["aportes"] += amount
                investment_movements["aporte"] = investment_movements.get("aporte", 0) + amount
            else:
                totals_cents["rendimentos"] += amount
                investment_movements["rendimento"] = investment_movements.get("rendimento", 0) + amount
        totals_cents["saldo"] = (
            totals_cents["entradas"] + totals_cents["rendimentos"]
            - totals_cents["despesas"] - totals_cents["aportes"]
        )
        totals = {key: value / 100 for key, value in totals_cents.items()}
        all_time = connection.execute(
            """SELECT type, movement, SUM(amount_cents) AS total FROM transactions
               GROUP BY type, movement"""
        ).fetchall()
        all_contributions_cents = sum(
            row["total"] for row in all_time
            if row["type"] == "investimento" and row["movement"] == "aporte"
        )
        all_yields_cents = sum(
            row["total"] for row in all_time
            if row["type"] == "investimento" and row["movement"] == "rendimento"
        )
        details = {key: value / 100 for key, value in details_cents.items()}
        details["variable_and_bonus_income"] = (
            details_cents["variable_income"] + details_cents["bonus_income"]
        ) / 100
        details["all_contributions"] = all_contributions_cents / 100
        details["return_ratio"] = (
            round(all_yields_cents * 100 / all_contributions_cents, 2)
            if all_contributions_cents else None
        )
        expenses = {key: value / 100 for key, value in expenses.items()}
        income_sources = {key: value / 100 for key, value in income_sources.items()}
        investment_movements = {key: value / 100 for key, value in investment_movements.items()}
        first = dt.date.fromisoformat(month + "-01")
        six_months = []
        cursor = first
        for _ in range(5):
            cursor = (cursor.replace(day=1) - dt.timedelta(days=1)).replace(day=1)
        for _ in range(6):
            current = cursor.strftime("%Y-%m")
            month_rows = connection.execute(
                """SELECT type, movement, SUM(amount_cents) AS total FROM transactions
                   WHERE substr(date,1,7)=? GROUP BY type, movement""",
                (current,),
            ).fetchall()
            values_cents = {"month": current, "entradas": 0, "despesas": 0, "aportes": 0}
            for row in month_rows:
                amount = row["total"]
                if row["type"] == "entrada":
                    values_cents["entradas"] += amount
                elif row["type"] == "despesa":
                    values_cents["despesas"] += amount
                elif row["movement"] == "aporte":
                    values_cents["aportes"] += amount
            values = {
                key: value / 100 if key != "month" else value
                for key, value in values_cents.items()
            }
            six_months.append(values)
            cursor = (cursor.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
        return {
            "month": month,
            "totals": totals,
            "details": details,
            "distribution": {
                "expenses_by_category": expenses,
                "income_by_classification": income_sources,
                "investments_by_movement": investment_movements,
            },
            "six_months": six_months,
        }
    finally:
        connection.close()


def _csv_safe(value):
    text = "" if value is None else str(value)
    if text.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


class FinanceHandler(BaseHTTPRequestHandler):
    db_path = None

    def log_message(self, _format, *_args):
        pass

    def _send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _body_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 32_768:
                raise ValueError("Corpo da requisição ausente ou muito grande.")
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ValueError("O corpo da requisição deve conter JSON válido.")

    def _filters(self, query):
        return {
            key: query.get(key, [""])[0]
            for key in ("month", "type", "classification", "search")
        }

    def do_GET(self):
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        try:
            if parsed.path == "/api/transactions":
                self._send_json(200, {"transactions": list_transactions(self.db_path, self._filters(query))})
            elif parsed.path == "/api/dashboard":
                month = query.get("month", [dt.date.today().strftime("%Y-%m")])[0]
                self._send_json(200, dashboard(self.db_path, month))
            elif parsed.path == "/api/export.csv":
                transactions = list_transactions(self.db_path, self._filters(query))
                output = io.StringIO(newline="")
                writer = csv.writer(output)
                writer.writerow(["Data", "Tipo", "Descrição", "Valor (R$)", "Classificação", "Categoria", "Movimento"])
                for item in transactions:
                    writer.writerow([
                        _csv_safe(item["date"]), _csv_safe(item["type"]), _csv_safe(item["description"]),
                        "{:.2f}".format(item["amount"]), _csv_safe(item["classification"]),
                        _csv_safe(item["category"]), _csv_safe(item["movement"]),
                    ])
                body = output.getvalue().encode("utf-8-sig")
                self.send_response(200)
                self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition", 'attachment; filename="financas.csv"')
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif parsed.path.startswith("/api/"):
                self._send_json(404, {"error": "Endpoint não encontrado."})
            else:
                self._serve_static(parsed.path)
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
        except (sqlite3.Error, OSError) as exc:
            self._send_json(500, {"error": "Falha ao acessar os dados: {}".format(exc)})

    def _serve_static(self, request_path):
        names = {"/": "index.html", "/index.html": "index.html", "/app.js": "app.js", "/styles.css": "styles.css"}
        name = names.get(request_path)
        if not name:
            self._send_json(404, {"error": "Arquivo não encontrado."})
            return
        path = ROOT / name
        content_type = "text/html; charset=utf-8" if name.endswith(".html") else (
            "text/javascript; charset=utf-8" if name.endswith(".js") else "text/css; charset=utf-8"
        )
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path != "/api/transactions":
            self._send_json(404, {"error": "Endpoint não encontrado."})
            return
        try:
            item = validate_transaction(self._body_json())
            connection = _connect(self.db_path)
            try:
                cursor = connection.execute(
                    """INSERT INTO transactions
                       (date,type,description,amount_cents,classification,category,movement)
                       VALUES (:date,:type,:description,:amount_cents,:classification,:category,:movement)""",
                    item,
                )
                connection.commit()
                item["id"] = cursor.lastrowid
                item["amount"] = item.pop("amount_cents") / 100
            finally:
                connection.close()
            self._send_json(201, {"transaction": item})
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
        except sqlite3.Error as exc:
            self._send_json(500, {"error": "Falha ao salvar a transação: {}".format(exc)})

    def do_PUT(self):
        parsed = urlparse(self.path)
        parts = parsed.path.split("/")
        if len(parts) != 4 or parts[:3] != ["", "api", "transactions"]:
            self._send_json(404, {"error": "Endpoint não encontrado."})
            return
        try:
            transaction_id = int(parts[3])
            if transaction_id <= 0:
                raise ValueError("Identificador de transação inválido.")
            item = validate_transaction(self._body_json())
            connection = _connect(self.db_path)
            try:
                cursor = connection.execute(
                    """UPDATE transactions SET date=:date,type=:type,description=:description,
                       amount_cents=:amount_cents,classification=:classification,category=:category,
                       movement=:movement WHERE id=:id""",
                    dict(item, id=transaction_id),
                )
                connection.commit()
                if cursor.rowcount == 0:
                    self._send_json(404, {"error": "Transação não encontrada."})
                    return
            finally:
                connection.close()
            item["id"] = transaction_id
            item["amount"] = item.pop("amount_cents") / 100
            self._send_json(200, {"transaction": item})
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
        except sqlite3.Error as exc:
            self._send_json(500, {"error": "Falha ao atualizar a transação: {}".format(exc)})

    def do_DELETE(self):
        parts = urlparse(self.path).path.split("/")
        if len(parts) != 4 or parts[:3] != ["", "api", "transactions"]:
            self._send_json(404, {"error": "Endpoint não encontrado."})
            return
        try:
            transaction_id = int(parts[3])
            if transaction_id <= 0:
                raise ValueError("Identificador de transação inválido.")
            connection = _connect(self.db_path)
            try:
                cursor = connection.execute("DELETE FROM transactions WHERE id=?", (transaction_id,))
                connection.commit()
            finally:
                connection.close()
            if cursor.rowcount == 0:
                self._send_json(404, {"error": "Transação não encontrada."})
            else:
                self._send_json(200, {"deleted": True})
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
        except sqlite3.Error as exc:
            self._send_json(500, {"error": "Falha ao excluir a transação: {}".format(exc)})


def create_server(db_path=None, port=8000):
    path = Path(db_path) if db_path else default_db_path()
    initialize_database(path)
    handler = type("BoundFinanceHandler", (FinanceHandler,), {"db_path": path})
    return ThreadingHTTPServer(("127.0.0.1", int(port)), handler)


def main():
    port = int(os.environ.get("PORT", "8000"))
    server = create_server(port=port)
    print("FinanceXS disponível em http://127.0.0.1:{}".format(server.server_port))
    print("Banco de dados: {}".format(default_db_path()))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor encerrado.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

#
#*      .        *             .        *
#*   *       .        _..._        .
#                  .:::::. `.          *
#        .        :::::::.  :     .
#    .            ::::::::  :
#                 `::::::' .'   *
#          /\       `'::'-'         /\
#   /\    /  \         /\          /  \    /\
#  /  \  /    \   /\  /  \   /\   /    \  /  \
# /____\/______\_/__\/____\_/__\_/______\/____\
#
#               por: alvexs19
#