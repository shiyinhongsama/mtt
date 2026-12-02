import json
from pathlib import Path

from sqlmodel import Session, create_engine, func, select
from typer.testing import CliRunner

import mtt.cli
import mtt.db
from mtt.corpus.models import Question


def test_seed_dev_is_idempotent(tmp_path: Path, monkeypatch):
    test_engine = create_engine(f"sqlite:///{tmp_path / 'seed.db'}")
    monkeypatch.setattr(mtt.db, "engine", test_engine)
    monkeypatch.setattr(mtt.cli, "engine", test_engine)
    runner = CliRunner()

    first = runner.invoke(mtt.cli.app, ["seed-dev", "admin", "--password", "local-test-password"])
    assert first.exit_code == 0, first.output
    first_payload = json.loads(first.stdout)
    assert first_payload["created"] is True

    second = runner.invoke(mtt.cli.app, ["seed-dev", "admin", "--password", "local-test-password"])
    assert second.exit_code == 0, second.output
    second_payload = json.loads(second.stdout)
    assert second_payload["created"] is False
    assert second_payload["sample"]["question_ids"] == first_payload["sample"]["question_ids"]

    with Session(test_engine) as session:
        assert session.exec(select(func.count()).select_from(Question)).one() == 3
