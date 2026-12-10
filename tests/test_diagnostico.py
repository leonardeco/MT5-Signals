"""Fase 6: diagnóstico de instalación y copia diaria de la base de datos."""
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bot_runtime  # noqa: E402
import diagnostico as D  # noqa: E402

GOOD = {
    "version": "1.1.0", "mt5_connected": True, "autotrading": True, "paused": False, "telegram": True,
    "strategies": {"MOTOR": "ENSAYO_DEMO", "H-B": "ENSAYO_DEMO"},
    "account_check": {"known": True, "login": 116947655, "demo": True, "hedging": True, "algo_trading": True,
                      "guardian": {"alive": True, "locked": False}},
}
ENV = {"telegram": True, "allow_real": False}


def levels(results):
    return [lv for lv, _ in results]


def text(results):
    return "\n".join(m for _, m in results)


def test_everything_ready():
    res = D.evaluate(GOOD, ENV, True, 3.0, 0)
    assert set(levels(res)) == {D.OK}
    assert "116947655 DEMO, de cobertura" in text(res) and "MOTOR en ENSAYO_DEMO" in text(res)


def test_motor_down_is_a_failure_and_stops_early():
    res = D.evaluate(None, ENV, True, None, None)
    assert levels(res) == [D.OK, D.FAIL] and "no responde" in text(res)


def test_missing_task_and_hung_scanner():
    res = D.evaluate(GOOD, ENV, False, 400.0, 0)
    assert "servicio_motor.ps1 instalar" in text(res) and "colgado" in text(res)
    assert levels(res).count(D.FAIL) == 2


def test_algo_trading_off_and_guardian_missing():
    st = {**GOOD, "account_check": {**GOOD["account_check"], "algo_trading": False, "guardian": {"alive": False}}}
    res = D.evaluate(st, ENV, True, 3.0, 0)
    assert any(lv == D.FAIL and "Algo Trading" in m for lv, m in res)
    assert any(lv == D.WARN and "Guardián" in m for lv, m in res)


def test_not_trading_paused_and_netting_are_reported():
    st = {**GOOD, "autotrading": False, "account_check": {**GOOD["account_check"], "hedging": False}}
    res = D.evaluate(st, {"telegram": False}, True, 3.0, 5)
    t = text(res)
    assert "NETTING" in t and "auto-trading apagado" in t and "Sin avisos por Telegram" in t and "hace 5 días" in t
    paused = D.evaluate({**GOOD, "paused": True}, ENV, True, 3.0, 0)
    assert "EN PAUSA" in text(paused)


def test_mt5_disconnected():
    res = D.evaluate({**GOOD, "mt5_connected": False, "mt5_status": "sin sesión"}, ENV, True, 3.0, 0)
    assert levels(res)[-1] == D.FAIL and "sin sesión" in text(res)


# ---------------------------------------------------------------- copia diaria

def make_db(path, rows=3):
    c = sqlite3.connect(path)
    c.execute("create table t (x int)")
    c.executemany("insert into t values (?)", [(i,) for i in range(rows)])
    c.commit()
    c.close()


def test_backup_is_a_consistent_copy_and_rotates(tmp_path):
    src = tmp_path / "quant_terminal.db"
    make_db(src)
    dest_dir = tmp_path / "copias"
    for day in ("2026-12-01", "2026-12-02", "2026-12-03"):
        out = bot_runtime.backup_database(src, dest_dir, day=day, keep=2)
    assert out.name == "quant_terminal_2026-12-03.db"
    c = sqlite3.connect(out)
    assert c.execute("select count(*) from t").fetchone()[0] == 3
    c.close()
    assert sorted(p.name for p in dest_dir.iterdir()) == ["quant_terminal_2026-12-02.db", "quant_terminal_2026-12-03.db"]


def test_backup_without_database_does_nothing(tmp_path):
    assert bot_runtime.backup_database(tmp_path / "no.db", tmp_path / "copias") is None
