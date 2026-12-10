"""Avisos y control por Telegram (fase 2 del plan).

Variables (en motor.env, que no se sube a git):
  TELEGRAM_BOT_TOKEN   token de @BotFather
  TELEGRAM_CHAT_ID     el único chat al que se avisa y del que se aceptan comandos
  DAILY_SUMMARY_HOUR   hora local del resumen diario (8 por defecto)

Sin token o sin chat, todo funciona igual y los avisos solo quedan en el log.

Reglas:
- Un aviso fallido NUNCA detiene ni frena el motor: se envían desde un hilo propio, con cola.
- La misma clase de aviso, como máximo una vez cada ALERT_COOLDOWN_SECONDS (anti-spam).
- Comandos de solo lectura más pausa: /estado, /posiciones, /pausar, /reanudar, /ayuda. No hay comando para abrir
  ni cerrar operaciones (decisión del 10-dic-2026).
- Los mensajes de otros chats se ignoran y se registran.
- El token nunca aparece en logs ni en errores.

Uso directo:
  python alertas.py prueba          envía un mensaje de prueba al chat configurado
  python alertas.py chat-id         muestra los chats que escribieron al bot (para rellenar TELEGRAM_CHAT_ID)
  python alertas.py enlace-celular  envía a tu chat el enlace de acceso a la app (un toque y queda guardada)
"""
from __future__ import annotations

import json
import logging
import os
import queue
import socket
import sys
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Callable, Optional

logger = logging.getLogger("alertas")

ALERT_COOLDOWN_SECONDS = 900
POLL_TIMEOUT_SECONDS = 25
HOST = socket.gethostname()
COMMANDS = ("estado", "posiciones", "pausar", "reanudar", "ayuda")


def settings_from_env(environ=os.environ) -> tuple[str, str]:
    return environ.get("TELEGRAM_BOT_TOKEN", "").strip(), environ.get("TELEGRAM_CHAT_ID", "").strip()


def summary_hour(environ=os.environ) -> int:
    try:
        return max(0, min(23, int(environ.get("DAILY_SUMMARY_HOUR", "8"))))
    except ValueError:
        return 8


# ---------------------------------------------------------------- transporte

class TelegramClient:
    def __init__(self, token: str, timeout: float = 10.0):
        self._token = token
        self.timeout = timeout

    def _redact(self, text: str) -> str:
        return text.replace(self._token, "<TOKEN>") if self._token else text

    def _call(self, method: str, params: dict, timeout: Optional[float] = None) -> dict:
        data = urllib.parse.urlencode(params).encode()
        req = urllib.request.Request(f"https://api.telegram.org/bot{self._token}/{method}", data=data)
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as e:  # noqa: BLE001 - el error se devuelve sin el token
            raise RuntimeError(self._redact(str(e))) from None

    def send_message(self, chat_id: str, text: str) -> bool:
        return bool(self._call("sendMessage", {"chat_id": chat_id, "text": text[:4000]}).get("ok"))

    def get_updates(self, offset: Optional[int], timeout: int = POLL_TIMEOUT_SECONDS) -> list[dict]:
        params = {"timeout": timeout, "allowed_updates": json.dumps(["message"])}
        if offset is not None:
            params["offset"] = offset
        return self._call("getUpdates", params, timeout=timeout + 10).get("result", [])


# ---------------------------------------------------------------- avisos

class Notifier:
    """Cola de avisos con anti-spam. `transport` envía un texto y devuelve True si salió."""

    def __init__(self, transport: Optional[Callable[[str], bool]], label: str = "MT5 Señales",
                 cooldown: float = ALERT_COOLDOWN_SECONDS, clock: Callable[[], float] = time.time):
        self.transport = transport
        self.label = label
        self.cooldown = cooldown
        self.clock = clock
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()
        self._queue: "queue.Queue[str]" = queue.Queue(maxsize=200)
        self._worker: Optional[threading.Thread] = None
        self.listener: Optional[Callable[[str], None]] = None  # p. ej. el historial de la nube (cloud_sync)

    def _tell_listener(self, text: str) -> None:
        if self.listener:
            try:
                self.listener(text)
            except Exception as e:  # noqa: BLE001 - un oyente roto no impide avisar
                logger.error("El oyente de avisos falló: %s", e)

    @property
    def enabled(self) -> bool:
        return self.transport is not None

    def _allowed(self, key: Optional[str]) -> bool:
        if not key:
            return True
        with self._lock:
            now = self.clock()
            if now - self._last.get(key, -1e18) < self.cooldown:
                return False
            self._last[key] = now
            return True

    def format(self, text: str) -> str:
        return f"📈 {self.label} ({HOST})\n{text}"

    def notify(self, text: str, key: Optional[str] = None) -> bool:
        """Encola el aviso sin bloquear. Devuelve False si el anti-spam lo descartó."""
        if not self._allowed(key):
            return False
        logger.warning("AVISO: %s", text)
        self._tell_listener(text)
        if not self.enabled:
            return True
        self._ensure_worker()
        try:
            self._queue.put_nowait(self.format(text))
        except queue.Full:
            logger.error("Cola de avisos llena: se descarta uno.")
        return True

    def send_now(self, text: str, key: Optional[str] = None) -> bool:
        """Envío síncrono (para el vigilante, que puede terminar justo después)."""
        if not self._allowed(key):
            return False
        logger.warning("AVISO: %s", text)
        return self._deliver(self.format(text))

    def _deliver(self, message: str) -> bool:
        if not self.enabled:
            return False
        try:
            return bool(self.transport(message))
        except Exception as e:  # noqa: BLE001 - un aviso fallido nunca tumba a quien avisa
            logger.error("No se pudo enviar el aviso a Telegram: %s", e)
            return False

    def _ensure_worker(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        self._worker = threading.Thread(target=self._run, name="avisos-telegram", daemon=True)
        self._worker.start()

    def _run(self) -> None:
        while True:
            self._deliver(self._queue.get())

    def flush(self, timeout: float = 10.0) -> None:
        end = time.time() + timeout
        while not self._queue.empty() and time.time() < end:
            time.sleep(0.1)


def notifier_from_env(label: str = "MT5 Señales", environ=os.environ) -> Notifier:
    token, chat_id = settings_from_env(environ)
    if not (token and chat_id):
        logger.info("Telegram sin configurar (TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID): avisos solo en el log.")
        return Notifier(None, label)
    client = TelegramClient(token)
    return Notifier(lambda text: client.send_message(chat_id, text), label)


# ---------------------------------------------------------------- comandos

def parse_command(text: Optional[str]) -> Optional[str]:
    """'/Estado@mi_bot algo' -> 'estado'. Devuelve None si no es un comando conocido."""
    if not text or not text.startswith("/"):
        return None
    name = text[1:].split()[0].split("@")[0].lower() if text[1:].split() else ""
    if name in ("start", "help"):
        name = "ayuda"
    return name if name in COMMANDS else None


def _money(v) -> str:
    try:
        return f"{float(v):,.2f}"
    except (TypeError, ValueError):
        return "—"


def format_status(market: dict, paused: bool, autotrading: bool) -> str:
    if not market:
        return "El motor acaba de arrancar: aún no hay datos."
    acc = market.get("account") or {}
    risk = market.get("risk") or {}
    check = market.get("account_check") or {}
    lines = [
        f"🔌 MT5: {'conectado' if market.get('mt5_connected') else 'DESCONECTADO'}"
        + (f" · cuenta {check.get('login')} ({'demo' if check.get('demo') else 'REAL'})" if check.get("known") else ""),
        f"💰 Balance {_money(acc.get('balance'))} · Equidad {_money(acc.get('equity'))} · Flotante {_money(acc.get('profit'))}",
        f"📉 Día: {risk.get('daily_pnl_pct', 0):+.2f}% (kill switch a −{risk.get('max_daily_loss_pct', 3)}%)"
        + (" · 🚨 BLOQUEADO" if risk.get("locked") else ""),
        f"🤖 Auto-trading: {'encendido' if autotrading else 'apagado'} · {'⏸️ EN PAUSA' if paused else 'sin pausa'}",
        f"📂 Posiciones abiertas: {len(market.get('positions') or [])}",
    ]
    verdict = market.get("verdict") or {}
    if verdict.get("headline"):
        lines.append(f"🧭 {verdict['headline']}")
    active = [s for s in market.get("signals") or [] if s.get("state") == "ACTIVADA"]
    if active:
        lines.append("⚡ Activadas: " + ", ".join(f"{s['symbol']} {s.get('direction')}" for s in active))
    stages = market.get("strategies") or {}
    if stages:
        lines.append("🎚️ Etapas: " + " · ".join(
            f"{k} {v.get('stage')}" + ("" if v.get("can_send") else " (no envía)") for k, v in stages.items()))
    g = check.get("guardian") or {}
    if g.get("alive"):
        lines.append("🛡️ EA Guardián activo" + (" · KILL SWITCH" if g.get("locked") else "")
                     + (f" · {g['last_action']}" if g.get("last_action") else ""))
    for w in check.get("warnings") or []:
        lines.append(f"⚠️ {w}")
    return "\n".join(lines)


def format_positions(market: dict) -> str:
    positions = (market or {}).get("positions") or []
    if not positions:
        return "No hay posiciones abiertas."
    lines = [f"📂 {len(positions)} posiciones:"]
    for p in positions:
        lines.append(f"• {p.get('symbol')} {p.get('type')} {p.get('volume')} L @ {p.get('price_open')} · "
                     f"SL {p.get('sl')} · TP {p.get('tp')} · {_money(p.get('profit'))}"
                     + (" · BE" if p.get("is_breakeven") else ""))
    return "\n".join(lines)


HELP_TEXT = (
    "Comandos:\n"
    "/estado — conexión, saldo, día, auto-trading y pausa\n"
    "/posiciones — posiciones abiertas\n"
    "/pausar — el bot deja de abrir posiciones (las abiertas se siguen gestionando)\n"
    "/reanudar — quita la pausa (no enciende el auto-trading si estaba apagado)\n"
    "Desde aquí no se abren ni se cierran operaciones."
)


class CommandPoller:
    """Lee comandos con long polling en un hilo propio. Solo atiende a `chat_id`."""

    def __init__(self, client: TelegramClient, chat_id: str, handlers: dict[str, Callable[[], str]],
                 reply: Optional[Callable[[str], bool]] = None):
        self.client = client
        self.chat_id = str(chat_id)
        self.handlers = handlers
        self.reply = reply or (lambda text: client.send_message(self.chat_id, text))
        self.offset: Optional[int] = None
        self._ignored: set[str] = set()
        self._stop = threading.Event()

    def skip_pending(self) -> None:
        """Al arrancar se descartan los mensajes viejos: un /pausar de ayer no debe aplicarse hoy."""
        updates = self.client.get_updates(offset=-1, timeout=0)
        if updates:
            self.offset = updates[-1]["update_id"] + 1

    def handle(self, update: dict) -> Optional[str]:
        msg = update.get("message") or {}
        chat = str((msg.get("chat") or {}).get("id", ""))
        if chat != self.chat_id:
            if chat and chat not in self._ignored:
                logger.warning("Telegram: mensaje de un chat no autorizado (%s) ignorado.", chat)
                self._ignored.add(chat)
            return None
        cmd = parse_command(msg.get("text"))
        if cmd is None:
            return None
        if cmd == "ayuda":
            return HELP_TEXT
        try:
            return self.handlers[cmd]()
        except Exception as e:  # noqa: BLE001 - el comando falla, el motor no
            logger.error("Comando /%s falló: %s", cmd, e)
            return f"No se pudo ejecutar /{cmd}."

    def poll_once(self) -> int:
        updates = self.client.get_updates(self.offset)
        for upd in updates:
            self.offset = upd["update_id"] + 1
            answer = self.handle(upd)
            if answer:
                try:
                    self.reply(answer)
                except Exception as e:  # noqa: BLE001
                    logger.error("No se pudo responder en Telegram: %s", e)
        return len(updates)

    def run_forever(self) -> None:
        backoff = 5
        try:
            self.skip_pending()
        except Exception as e:  # noqa: BLE001
            logger.error("Telegram: no se pudieron descartar los mensajes pendientes: %s", e)
        while not self._stop.is_set():
            try:
                self.poll_once()
                backoff = 5
            except Exception as e:  # noqa: BLE001 - sin red se reintenta con espera creciente
                logger.error("Telegram: fallo al leer comandos: %s", e)
                self._stop.wait(backoff)
                backoff = min(backoff * 2, 300)

    def start(self) -> threading.Thread:
        t = threading.Thread(target=self.run_forever, name="comandos-telegram", daemon=True)
        t.start()
        return t

    def stop(self) -> None:
        self._stop.set()


# ---------------------------------------------------------------- resumen diario

def summary_due(now_local: datetime, sent_on: Optional[str], hour: int) -> bool:
    return now_local.hour >= hour and sent_on != now_local.strftime("%Y-%m-%d")


def build_daily_summary(now_local: datetime, market: dict, paused: bool, autotrading: bool,
                        r_day: dict, r_week: dict, forward_results: Optional[dict]) -> str:
    """`r_day` / `r_week`: {"n": operaciones cerradas, "r": suma de R}."""
    lines = [f"🗓️ Resumen del {now_local.strftime('%d/%m/%Y')}", format_status(market, paused, autotrading)]
    lines.append(f"📊 Planes cerrados en 24 h: {r_day.get('n', 0)} ({r_day.get('r', 0.0):+.2f}R) · "
                 f"últimos 7 días: {r_week.get('n', 0)} ({r_week.get('r', 0.0):+.2f}R)")
    if forward_results:
        parts = []
        for name in ("MOTOR", "H-B"):
            res = forward_results.get(name) or {}
            if res:
                avg = res.get("avg_r")
                parts.append(f"{name} n={res.get('n', 0)}" + (f" {avg:+.2f}R" if isinstance(avg, (int, float)) else ""))
        if parts:
            lines.append("🧪 Prueba a futuro: " + " · ".join(parts))
        if forward_results.get("reglas_modificadas"):
            lines.append("⚠️ Reglas congeladas modificadas: " + ", ".join(forward_results["reglas_modificadas"]))
    return "\n".join(lines)


def weekly_forward_due(now_local: datetime, last_generated_iso: Optional[str], min_days: int = 6) -> bool:
    """La prueba a futuro se recalcula en fin de semana (mercado cerrado, nada que gestionar), como mucho una vez."""
    if now_local.weekday() < 5:
        return False
    if not last_generated_iso:
        return True
    try:
        last = datetime.fromisoformat(last_generated_iso).astimezone().replace(tzinfo=None)
    except ValueError:
        return True
    return (now_local - last).days >= min_days


def build_forward_report(results: dict) -> str:
    """Resumen semanal de la prueba a futuro: n, media, t e IC95 por estrategia, y si las reglas siguen intactas."""
    lines = [f"🧪 Prueba a futuro semanal (reglas congeladas el {str(results.get('congelado', ''))[:10]})"]
    for name in ("MOTOR", "H-B"):
        r = results.get(name) or {}
        if not r:
            continue
        avg, t, ic = r.get("avg_r"), r.get("t_stat"), r.get("ic95_media")
        lines.append(f"• {name}: n={r.get('n', 0)}"
                     + (f" · {avg:+.3f}R" if isinstance(avg, (int, float)) else "")
                     + (f" · t {t:.2f}" if isinstance(t, (int, float)) else "")
                     + (f" · IC95 [{ic[0]:+.2f}, {ic[1]:+.2f}]" if ic else "")
                     + f" (esperado {r.get('esperado_r', 0):+.3f}R)")
    changed = results.get("reglas_modificadas") or []
    lines.append("⚠️ Reglas modificadas: " + ", ".join(changed) + ". La prueba deja de valer." if changed
                 else "✅ Reglas intactas. Nada es concluyente hasta que t ≥ 2 con suficiente muestra.")
    return "\n".join(lines)


# Muestra a partir de la cual la prueba a futuro permite decidir (10-dic-2026). Motor: con la dispersión observada
# (~1,3R por operación) hacen falta ~85 operaciones para confirmar +0,28R con t ≥ 2. H-B: su puerta pide n ≥ 30.
DECISION_SAMPLE = {"MOTOR": 85, "H-B": 30}
EARLY_MIN_N, GATE_T = 30, 2.0


def forward_passes_gate(res: dict) -> bool:
    """Puerta de la prueba a futuro: t ≥ 2, media positiva y los dos tramos (antiguo 60 % y reciente 40 %) positivos."""
    halves = [(res.get(k) or {}).get("avg_r") for k in ("tramo_antiguo", "tramo_reciente")]
    return ((res.get("t_stat") or 0) >= GATE_T and (res.get("avg_r") or 0) > 0
            and all(isinstance(h, (int, float)) and h > 0 for h in halves))


def decision_alerts(results: dict) -> list[tuple[str, str]]:
    """(clave de una sola vez, texto) para cada estrategia que ya tiene muestra para decidir o una señal temprana."""
    out = []
    if results.get("reglas_modificadas"):
        return out  # con reglas tocadas la prueba no vale: no hay nada que decidir
    for name, needed in DECISION_SAMPLE.items():
        r = results.get(name) or {}
        n, t, avg = r.get("n") or 0, r.get("t_stat"), r.get("avg_r")
        ok = forward_passes_gate(r)
        stats = f"n={n}" + (f" · {avg:+.3f}R" if isinstance(avg, (int, float)) else "") + (
            f" · t {t:.2f}" if isinstance(t, (int, float)) else "")
        if n >= needed:
            verdict = ("✅ PASA la puerta de la prueba a futuro: tiene sentido plantear real con lote mínimo "
                       "(REAL_MICRO al 0,25 %), con VPS y tu autorización explícita." if ok else
                       "❌ NO pasa la puerta: con esta muestra no hay ventaja demostrada. Lo honesto es no llevarla "
                       "a dinero real.")
            out.append((f"decision_{name}", f"🧭 {name}: ya hay muestra para decidir ({stats}, objetivo {needed}).\n{verdict}"))
        elif n >= EARLY_MIN_N and ok:
            out.append((f"temprana_{name}", f"🔔 {name}: señal temprana ({stats}). Pasa la puerta antes de la muestra "
                                            f"objetivo ({needed}); conviene esperar a confirmarla, no actuar aún."))
    return out


APP_URL = "https://mt5-signals.vercel.app"


def access_link(view_token: str, base: str = APP_URL) -> str:
    """Enlace de acceso a la app: la clave va tras el «#» (no viaja al servidor) y la app la guarda al abrirlo."""
    import urllib.parse
    return f"{base.rstrip('/')}/#clave={urllib.parse.quote(view_token.strip(), safe='')}"


def access_link_message(view_token: str, base: str = APP_URL) -> str:
    return ("🔑 Acceso a la app del bot\n"
            f"{access_link(view_token, base)}\n\n"
            "Tócalo una vez en tu celular: la app guarda la clave y desde entonces entras directo.\n"
            "No lo reenvíes: quien lo tenga ve tu cuenta y puede pausar el bot.")


# ---------------------------------------------------------------- uso directo

def _main(argv: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass
    from engine_auth import load_env_file
    load_env_file()
    token, chat_id = settings_from_env()
    if not token:
        print("Falta TELEGRAM_BOT_TOKEN en motor.env (créalo con @BotFather).")
        return 1
    client = TelegramClient(token)
    cmd = argv[1] if len(argv) > 1 else "prueba"
    if cmd == "enlace-celular":
        if not chat_id:
            print("Falta TELEGRAM_CHAT_ID en motor.env.")
            return 1
        import view_relay
        ok = client.send_message(chat_id, access_link_message(view_relay.ensure_view_token()))
        print("Enlace enviado a tu Telegram: ábrelo en el celular." if ok else "Telegram no aceptó el mensaje.")
        return 0 if ok else 1
    if cmd == "chat-id":
        updates = client.get_updates(None, timeout=0)
        chats = {str(u["message"]["chat"]["id"]): u["message"]["chat"].get("first_name") or u["message"]["chat"].get("title")
                 for u in updates if "message" in u}
        if not chats:
            print("Nadie ha escrito al bot todavía: envíale cualquier mensaje desde Telegram y repite.")
        for cid, name in chats.items():
            print(f"TELEGRAM_CHAT_ID={cid}   ({name})")
        return 0
    if not chat_id:
        print("Falta TELEGRAM_CHAT_ID en motor.env. Escribe al bot y ejecuta: python alertas.py chat-id")
        return 1
    ok = client.send_message(chat_id, f"📈 MT5 Señales ({HOST})\n✅ Prueba de avisos: Telegram está bien configurado.")
    print("Mensaje enviado." if ok else "Telegram no aceptó el mensaje.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(_main(sys.argv))
