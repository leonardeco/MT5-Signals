from datetime import datetime, timedelta, timezone
import json
from sqlalchemy import create_engine, Column, Integer, Float, String, DateTime, Text
from sqlalchemy.orm import declarative_base, sessionmaker
import MetaTrader5 as mt5

from journal import finalize_closed_trade
from bot_runtime import server_epoch_to_utc

# Desfase del servidor del broker respecto a UTC (horas). main.py lo mantiene al día con ticks frescos y lo guarda.
SERVER_UTC_OFFSET_H = 2


def set_server_offset(hours: int) -> None:
    global SERVER_UTC_OFFSET_H
    SERVER_UTC_OFFSET_H = int(hours)

DATABASE_URL = "sqlite:///./quant_terminal.db"

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

class TradeRecord(Base):
    __tablename__ = "trade_records"

    id = Column(Integer, primary_key=True, index=True)
    ticket = Column(Integer, unique=True, index=True)
    symbol = Column(String(20), index=True)
    direction = Column(String(10))
    volume_initial = Column(Float)
    entry_price = Column(Float)
    sl_initial = Column(Float)
    tp_initial = Column(Float)
    tp1 = Column(Float, nullable=True)  # objetivo parcial (50%) del plan; tp_initial es el TP2
    signal_score = Column(Integer)
    status = Column(String(20), default="OPEN")  # OPEN, CLOSED
    profit = Column(Float, default=0.0)
    close_price = Column(Float, nullable=True)
    open_time = Column(DateTime, default=datetime.utcnow)
    close_time = Column(DateTime, nullable=True)
    # Órdenes divididas: las dos patas comparten group_id (ticket de la pata TP1); leg = TP1 | TP2 | UNICA
    group_id = Column(Integer, nullable=True, index=True)
    leg = Column(String(10), nullable=True)
    requested_price = Column(Float, nullable=True)  # precio pedido: entry_price − requested_price = deslizamiento
    r_multiple = Column(Float, nullable=True)       # resultado en R (beneficio / dinero en riesgo al SL inicial)
    mae_r = Column(Float, nullable=True)            # peor excursión en contra durante la operación, en R
    mfe_r = Column(Float, nullable=True)            # mejor excursión a favor, en R
    # Fase 4: MOTOR | H-B. En H-B, sl_initial es la referencia de 1R (entrada ∓ σ·√21), no el stop del broker (3R)
    strategy = Column(String(10), nullable=True, index=True)

class KillSwitchEvent(Base):
    __tablename__ = "kill_switch_events"

    id = Column(Integer, primary_key=True, index=True)
    timestamp = Column(DateTime, default=datetime.utcnow)
    starting_balance = Column(Float)
    trigger_equity = Column(Float)
    daily_loss_pct = Column(Float)
    reason = Column(Text)

class SignalLog(Base):
    __tablename__ = "signal_logs"

    id = Column(Integer, primary_key=True, index=True)
    timestamp = Column(DateTime, default=datetime.utcnow)
    symbol = Column(String(20), index=True)
    direction = Column(String(10))
    score = Column(Integer)
    quality = Column(String(20))
    entry_price = Column(Float)
    sl = Column(Float)
    tp = Column(Float)
    reasons = Column(Text)

class DailyRiskState(Base):
    """Balance de inicio del día y estado del kill switch; sobrevive a reinicios de la app."""
    __tablename__ = "daily_risk_state"

    day = Column(String(10), primary_key=True)  # YYYY-MM-DD (hora local)
    starting_balance = Column(Float)
    locked = Column(Integer, default=0)
    lock_reason = Column(Text, default="")

class EquitySample(Base):
    """Balance y equidad de la cuenta cada pocos minutos: con ellos la app dibuja la curva (fase 8)."""
    __tablename__ = "equity_samples"

    ts = Column(DateTime, primary_key=True)  # UTC sin zona
    balance = Column(Float)
    equity = Column(Float)


def add_equity_sample(balance: float, equity: float, ts: datetime | None = None, session_factory=None) -> bool:
    try:
        with (session_factory or SessionLocal)() as db:
            ts = (ts or datetime.now(timezone.utc)).replace(tzinfo=None, microsecond=0)
            if db.get(EquitySample, ts) is None:
                db.add(EquitySample(ts=ts, balance=float(balance), equity=float(equity)))
                db.commit()
        return True
    except Exception as e:
        print(f"[Equidad] No se pudo guardar la muestra: {e}")
        return False


def recent_equity(hours: float, session_factory=None) -> list[dict]:
    """Muestras de las últimas `hours` horas, de la más antigua a la más reciente (ts en UTC, ISO con +00:00)."""
    try:
        with (session_factory or SessionLocal)() as db:
            since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=hours)
            rows = db.query(EquitySample).filter(EquitySample.ts >= since).order_by(EquitySample.ts).all()
            return [{"ts": r.ts.replace(tzinfo=timezone.utc).isoformat(timespec="seconds"),
                     "balance": r.balance, "equity": r.equity} for r in rows]
    except Exception as e:
        print(f"[Equidad] No se pudieron leer las muestras: {e}")
        return []


class BotSetting(Base):
    """Estado del bot que debe sobrevivir a un reinicio (auto-trading, modo). Valor en JSON."""
    __tablename__ = "bot_settings"

    key = Column(String(40), primary_key=True)
    value = Column(Text, nullable=False)
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))


def load_setting(key: str, default=None, session_factory=None):
    """Lee un ajuste guardado; ante cualquier fallo devuelve `default` (el motor arranca con valores seguros)."""
    try:
        with (session_factory or SessionLocal)() as db:
            row = db.get(BotSetting, key)
            return json.loads(row.value) if row else default
    except Exception as e:
        print(f"[Ajustes] No se pudo leer {key}: {e}")
        return default


def save_setting(key: str, value, session_factory=None) -> bool:
    try:
        with (session_factory or SessionLocal)() as db:
            row = db.get(BotSetting, key)
            if not row:
                row = BotSetting(key=key, value="null")
                db.add(row)
            row.value = json.dumps(value)
            row.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
            db.commit()
        return True
    except Exception as e:
        print(f"[Ajustes] No se pudo guardar {key}: {e}")
        return False


TRADE_RECORD_ADDED_COLUMNS = {
    "tp1": "FLOAT", "group_id": "INTEGER", "leg": "VARCHAR(10)", "requested_price": "FLOAT",
    "r_multiple": "FLOAT", "mae_r": "FLOAT", "mfe_r": "FLOAT", "strategy": "VARCHAR(10)",
}

def init_db():
    Base.metadata.create_all(bind=engine)
    # create_all no añade columnas a tablas existentes: migración mínima para bases creadas antes
    with engine.begin() as conn:
        cols = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(trade_records)")}
        for name, sql_type in TRADE_RECORD_ADDED_COLUMNS.items():
            if name not in cols:
                conn.exec_driver_sql(f"ALTER TABLE trade_records ADD COLUMN {name} {sql_type}")

def log_strong_signal_if_new(db, res: dict):
    # Se registra cada activación (gatillo confirmado), no cada escaneo
    if not res or res.get("direction") == "NEUTRAL" or res.get("state") != "ACTIVADA":
        return
    
    symbol = res.get("symbol")
    direction = res.get("direction")
    cutoff = datetime.utcnow() - timedelta(minutes=15)
    
    recent = db.query(SignalLog).filter(
        SignalLog.symbol == symbol,
        SignalLog.direction == direction,
        SignalLog.timestamp >= cutoff
    ).first()

    if not recent:
        new_log = SignalLog(
            symbol=symbol,
            direction=direction,
            score=res.get("score", 0),
            quality=res.get("quality", "MODERATE"),
            entry_price=res.get("entry_price", 0.0),
            sl=res.get("sl", 0.0),
            tp=res.get("tp", 0.0),
            reasons=" | ".join(res.get("reasons", []))
        )
        db.add(new_log)
        db.commit()

HISTORY_WAIT = timedelta(minutes=10)
_missing_since: dict[int, datetime] = {}  # ticket -> primera vez que no apareció entre las posiciones abiertas


def should_give_up_on_history(ticket: int, now_utc: datetime, missing_since: dict | None = None) -> bool:
    """Una posición que ya no está abierta pero aún sin deals en el historial se reintenta durante HISTORY_WAIT,
    contado desde que desapareció (no desde que se abrió: una operación de dos días no debe darse por perdida)."""
    seen = _missing_since if missing_since is None else missing_since
    first = seen.setdefault(ticket, now_utc)
    if now_utc - first > HISTORY_WAIT:
        seen.pop(ticket, None)
        return True
    return False


def sync_open_trades_with_mt5_history(db):
    open_trades = db.query(TradeRecord).filter(TradeRecord.status == "OPEN").all()
    if not open_trades:
        return

    # Check if position is still open in active positions
    try:
        current_positions = {p.ticket: p for p in (mt5.positions_get() or [])}
    except Exception:
        return

    for trade in open_trades:
        if trade.ticket not in current_positions:
            # Position is no longer in active positions, check history deals
            try:
                deals = mt5.history_deals_get(position=trade.ticket)
                if deals and len(deals) > 1:
                    close_deal = deals[-1]
                    total_profit = sum(d.profit + d.swap + d.commission for d in deals)
                    trade.status = "CLOSED"
                    trade.profit = round(total_profit, 2)
                    trade.close_price = close_deal.price
                    # La hora del deal es «hora del servidor codificada como UTC», no la hora local del PC
                    trade.close_time = server_epoch_to_utc(close_deal.time, SERVER_UTC_OFFSET_H)
                    finalize_closed_trade(trade, deals, mt5)
                    _missing_since.pop(trade.ticket, None)
                elif should_give_up_on_history(trade.ticket, datetime.utcnow()):
                    # Sin historial tras el margen de espera: se cierra sin resultado para no quedar abierta siempre
                    trade.status = "CLOSED"
                    trade.close_time = datetime.utcnow()
                else:
                    # MT5 puede tardar en cargar los deals de una posición recién cerrada: si se marcaba CLOSED ya,
                    # quedaba con beneficio 0 y sin R para siempre (el diario no la vuelve a mirar)
                    continue
                db.commit()
            except Exception:
                pass
