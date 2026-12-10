# Arquitectura

## Vista general

```mermaid
flowchart TB
    subgraph Navegador
        UI["Panel React<br/>(local o Vercel)"]
    end
    subgraph Motor["Motor · main.py (FastAPI)"]
        Loop["Escáner<br/>cada 1,5 s"]
        REST["REST + WebSocket"]
        Origins["Control de origen<br/>operar / lectura"]
    end
    subgraph Dominio
        SE["signal_engine.py<br/>score de confluencia"]
        ST["setups.py<br/>zona, gatillo M5, SL/TP"]
        CP["quant_bot_copilot.py<br/>telemetría, BE, parciales"]
        NF["news_filter.py<br/>sesión, noticias, exposición"]
        RG["risk_guardian.py<br/>kill switch diario"]
        EX["execution.py<br/>órdenes y reintentos"]
    end
    subgraph Medición
        BT["backtest.py + costs.py"]
        FW["forward.py<br/>prueba en sombra"]
        JR["journal.py<br/>R, MAE/MFE"]
        LAB["research/<br/>laboratorio"]
    end
    DB[("quant_terminal.db<br/>SQLite")]
    MT5["MetaTrader 5"]

    UI <--> Origins --> REST
    Loop --> SE --> ST
    Loop --> CP & NF & RG
    Loop --> EX --> MT5
    SE & CP & RG & BT & FW --> MT5
    Loop --> DB
    JR --> DB
    BT -->|backtest_results.json| Loop
```

## Ciclo del escáner

En cada vuelta, cada 1,5 s, `market_scanner_loop` hace esto:

1. Si MT5 no responde, reintenta conectar cada 5 s. Sin MT5 no hay señales: solo un marcador `OFFLINE` y velas simuladas para la vista.
2. El kill switch compara la equidad con el balance de inicio del día. Al llegar a −3 % bloquea y apaga el auto-trading.
3. Sincroniza la bitácora con el historial de MT5 y gestiona breakeven y parciales de las posiciones del bot.
4. Por cada símbolo:
   - `signal_engine` puntúa la confluencia (tendencia H1, estructura M15, liquidez, momentum y coste);
   - `setups` construye el plan y su estado;
   - `history_for` adjunta el resultado del backtest en ese rango de score;
   - `news_filter` evalúa sesión, noticias y exposición.
5. Solo si **todo** se cumple, el auto-trading envía el plan: interruptor encendido, sin bloqueo, entorno permitido, copiloto aprobado, plan ejecutable, `history_allows_auto` y sin posición en el símbolo.
6. Difunde un `MARKET_UPDATE` por WebSocket y lo deja disponible en `GET /market`.

## Ciclo de vida de una señal

```mermaid
stateDiagram-v2
    [*] --> PREPARANDO: setup detectado
    PREPARANDO --> EN_ZONA: precio en la zona
    EN_ZONA --> ACTIVADA: gatillo M5
    ACTIVADA --> [*]: ejecutada
    PREPARANDO --> EXPIRADA: 4 velas M15
    EN_ZONA --> EXPIRADA
    ACTIVADA --> EXPIRADA: 2 velas M5 o avance de 0,5R
    PREPARANDO --> INVALIDADA: rompe invalidación
    EN_ZONA --> INVALIDADA
    PREPARANDO --> DESCARTADA: no cumple riesgo
```

## Módulos

| Archivo | Responsabilidad |
|---|---|
| `main.py` | API, escáner, control de origen, auto-trading y lote limitado por riesgo |
| `signal_engine.py` | Resolución de símbolos del broker, score de confluencia y lote al 1 % |
| `setups.py` | Planes de zona y gatillo, SL por estructura y TP por niveles |
| `quant_bot_copilot.py` | Modos de score mínimo (PARIDAD 55, DYNAMIC 65, INSTITUTIONAL 75, SNIPER 85), bitácora, breakeven, parciales y cierre a las 8 h |
| `news_filter.py` | Sesión, calendario de alto impacto (con caché en disco) y exposición por divisa |
| `risk_guardian.py` | Kill switch diario persistente y cierre de emergencia por `MAGIC_NUMBER` |
| `execution.py` | Validación de niveles, modos de llenado, reintentos con tick nuevo y órdenes divididas |
| `database.py` | Tablas SQLite, ajustes persistentes del bot (`bot_settings`) y sincronización con el historial de MT5 |
| `bot_runtime.py` | Latido, bloqueo de instancia única, parada ordenada y chequeo de la cuenta (demo/real, netting, Algo Trading) |
| `guardian.py` · `mql5/GuardianSenales.mq5` | EA Guardián dentro de MT5 (breakeven TP2, kill switch propio, latido del motor) y su lógica espejo en Python |
| `estrategias.py` · `hb_executor.py` | Etapas por estrategia (sombra, ensayo, real) y ejecutor diario de H-B con la rejilla congelada |
| `cloud_sync.py` · `frontend/api/` | Copia en la nube: el motor envía a `/api/sync` (Neon), el celular lee `/api/bot` y pide pausar o reanudar en `/api/command` |
| `alertas.py` | Avisos por Telegram (con cola y anti-spam), comandos de consulta y pausa, y resumen diario |
| `vigilante.py` · `servicio_motor.ps1` | Motor desatendido: reinicio ante caída o cuelgue, y tarea de Windows al iniciar sesión |
| `journal.py` | R, MAE/MFE y expectativa |
| `backtest.py` · `costs.py` | Backtest con el mismo código del escáner y costes reales |
| `forward.py` | Congelación de reglas y prueba en sombra |
| `research/` | Datos largos, registro de hipótesis, métricas de robustez y laboratorio |
| `frontend/` | Panel React + Vite + lightweight-charts |

## Archivos de datos

| Archivo | En git | Contenido |
|---|---|---|
| `quant_terminal.db` | No | Operaciones, señales, eventos del kill switch y estado diario |
| `news_cache.json` | No | Última descarga buena del calendario |
| `allowed_origins.local` | No | Orígenes extra y su permiso |
| `research/cache/` | No | Historial MT5 en caché (≈ 85 MB) |
| `backtest_results.json` | Sí | Último backtest; alimenta el filtro del auto-trading |
| `forward_config.json` | Sí | Fecha de congelación y huellas de las reglas |
| `forward_results.json` | Sí | Último cálculo de la prueba a futuro |
| `costes.json` | Sí | Costes por símbolo |
| `research/registro_hipotesis.json` | Sí | Todas las hipótesis y su criterio |
