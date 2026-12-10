"""Aislamiento común de los tests.

Los ajustes persistentes del bot (auto-trading, modo, pausa, resumen enviado) se guardan en quant_terminal.db, la
MISMA base que usa el motor en marcha. Sin este aislamiento, un test que llama a /bot/mode o /bot/autotrading
cambiaría el estado real del bot. Cada test usa una base temporal para esos ajustes.
"""
import os
import sys

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_bot_settings(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'ajustes_test.db'}")
    database.Base.metadata.create_all(bind=eng, tables=[database.BotSetting.__table__])
    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=eng))
    yield
    eng.dispose()
