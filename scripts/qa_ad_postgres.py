"""Run ad report HTTP tests on a disposable local PostgreSQL cluster."""
import argparse
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

import psycopg
from sqlalchemy import URL


def run_tests(port, password):
    os.environ.update(DATABASE_URL="sqlite:///:memory:", REDIS_URL=" ",
                      RAG_EMBEDDING_MODEL=" ", HF_HUB_OFFLINE="1",
                      DEEPSEEK_API_KEY=" ", SCHEDULER_ENABLED="false")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from tests.test_ad_reports import AdReportTests
    from tests.test_business_plans import DurableTests
    from tests.test_task_center import TaskCenterTests
    from tests.test_business_reports import BusinessReportTests
    from tests.test_interventions import InterventionTests

    class PostgresAdReports(AdReportTests):
        def database_url(self):
            schema = "trial_" + uuid4().hex
            with psycopg.connect(host="127.0.0.1", port=port, dbname="postgres",
                                 user="trial", password=password) as conn:
                conn.execute(psycopg.sql.SQL("CREATE SCHEMA {}").format(psycopg.sql.Identifier(schema)))
            return URL.create("postgresql+psycopg", username="trial", password=password,
                              host="127.0.0.1", port=port, database="postgres",
                              query={"options": "-csearch_path=" + schema})

    class PostgresPlans(DurableTests):
        database_url = PostgresAdReports.database_url

    class PostgresTaskCenter(TaskCenterTests):
        database_url = PostgresAdReports.database_url

    class PostgresBusinessReports(BusinessReportTests):
        database_url = PostgresAdReports.database_url

    class PostgresInterventions(InterventionTests):
        database_url = PostgresAdReports.database_url

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(PostgresAdReports)
    suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(PostgresPlans))
    suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(PostgresTaskCenter))
    suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(PostgresBusinessReports))
    suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(PostgresInterventions))
    return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", required=True, type=Path, help="Local PostgreSQL bin directory")
    binary = parser.parse_args().bin.resolve()
    with tempfile.TemporaryDirectory() as temp:
        data = Path(temp) / "data"
        password = secrets.token_urlsafe(32)
        pwfile = Path(temp) / "init.pw"
        pwfile.write_text(password + "\n", encoding="ascii")
        subprocess.run([binary / "initdb", "-D", data, "-U", "trial", "-A", "scram-sha-256",
                        "--pwfile", pwfile, "--no-locale", "-E", "UTF8", "--no-sync"], check=True)
        pwfile.unlink()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        ctl = [binary / "pg_ctl", "-D", data, "-w"]
        subprocess.run([*ctl, "-l", Path(temp) / "server.log", "-o",
                        f"-h 127.0.0.1 -p {port}", "start"], check=True)
        try:
            return 0 if run_tests(port, password) else 1
        finally:
            subprocess.run([*ctl, "-m", "fast", "stop"], check=True)


if __name__ == "__main__":
    sys.exit(main())
