# Riesgo y seguridad

## La cuenta

| Capa | Regla | Dónde |
|---|---|---|
| Riesgo por operación | 1 % del balance hasta el SL, spread incluido. Si hasta el lote mínimo arriesga más, la orden se rechaza | `signal_engine.py`, `main.py · risk_capped_volume` |
| Lote del cliente | El servidor recalcula el máximo con el precio actual y **nunca sube** el volumen pedido | `main.py · cap_volume` |
| Kill switch | −3 % diario sobre el balance de inicio. Bloquea entradas, apaga el auto-trading y persiste tras reinicios | `risk_guardian.py` |
| Noticias | Bloquea 15 min antes y después de un evento de alto impacto de las divisas del símbolo. **Sin calendario de menos de 12 h, bloquea** | `news_filter.py` |
| Sesión | Entradas intradía solo de 02:00 a 16:00 hora de Colombia, de lunes a viernes | `news_filter.py` |
| Exposición | Máximo 2 símbolos abiertos por divisa, oro o índice | `news_filter.py · exposure_check` |
| Auto-trading | Solo en símbolos que pasan `history_allows_auto` (ambos tramos ≥ +0,05R, n ≥ 30 por tramo, t ≥ 2) | `main.py` |
| Cierre de emergencia | Solo posiciones con `MAGIC_NUMBER = 202605`. Las manuales y las de otros EAs no se tocan | `risk_guardian.py` |
| Parcial en el broker | El plan va en dos órdenes (TP1 y TP2); el broker cierra la mitad aunque la app esté apagada. **En una cuenta netting** las dos órdenes se fusionarían, así que el plan va en una sola orden y la app hace el parcial | `execution.py`, `main.py · open_plan` |
| Tipo de cuenta | Cada minuto se comprueba si la cuenta es demo o real, de cobertura o netting, y si «Algo Trading» está encendido. Sin datos de la cuenta o con Algo Trading apagado, el auto-trading no envía nada | `bot_runtime.py · account_check` |
| Cuenta real | El auto-trading no opera en una cuenta real salvo `MT5_ALLOW_REAL=true` en `motor.env` | `main.py · auto_trade_account_ok` |
| Un solo motor | El motor reserva el puerto local 47841 **antes** de conectar con MT5; un segundo motor no arranca | `bot_runtime.py`, `main.py · lifespan` |
| Vigilante | Relanza el motor caído o colgado. Tras 10 reinicios en una hora se rinde y deja el auto-trading apagado | `vigilante.py` |
| Etapas por estrategia | SOMBRA (no envía), ENSAYO_DEMO (solo en cuenta demo), REAL_MICRO (0,25 %) y REAL (1 %). Subir lo decide el dueño en el panel local. Para real hacen falta evidencia, 30 planes y `MT5_ALLOW_REAL`. Baja sola a sombra si en vivo rinde por debajo de lo esperado menos 2 errores estándar | `estrategias.py`, `main.py · request_stage` |
| H-B | Una posición por símbolo y periodo de 21 sesiones, con riesgo 1R ≈ 1 % del balance. Stop de emergencia a 3R en el broker y sin TP: sale por tiempo. Nunca entra tarde si se perdió el día de rebalanceo. Su exposición no cuenta en el límite del motor intradía | `hb_executor.py` |
| Telegram | Solo lectura más pausa: ningún comando abre ni cierra operaciones. Solo responde a `TELEGRAM_CHAT_ID`; al arrancar descarta los mensajes viejos, para que un `/pausar` de ayer no se aplique hoy. El token nunca aparece en logs ni errores | `alertas.py` |
| Pausa | `/pausar` bloquea solo las entradas nuevas del bot y persiste tras reinicios; `/reanudar` no enciende el auto-trading | `main.py · set_paused` |

| EA Guardián | Dentro de MetaTrader, sin depender de Python: mueve a breakeven la pata TP2 cuando cierra la TP1, tiene su propio kill switch del −3 % (cierra las posiciones del bot, y las nuevas, hasta el día siguiente o hasta «reiniciar kill switch» en el panel) y vigila el latido del motor. **Nunca abre operaciones** y solo toca el magic 202605 | `mql5/GuardianSenales.mq5`, `guardian.py` |

**Antes había un límite conocido:** mover la pata TP2 a breakeven necesitaba la app abierta. Con el EA Guardián adjunto a un gráfico, ya no. El motor sigue haciéndolo también, con el mismo objetivo (el precio de entrada), así que si actúan los dos el resultado es idéntico.

## El motor

El motor escucha solo en `127.0.0.1`: nada fuera de este PC puede conectarse. El riesgo real está en el navegador, porque cualquier página abierta podría intentar llamar a `127.0.0.1:8765`.

| Defensa | Efecto |
|---|---|
| Lista de orígenes | CORS solo responde a orígenes conocidos; un WebSocket de otro origen se cierra con `1008` |
| Middleware de escritura | Un `POST` de un origen sin permiso de operar recibe 403 **antes** de llegar al endpoint. Esto cubre los POST «simples», que el navegador envía sin preflight |
| Dos niveles | `operar`: el panel local (5180/4180) y los orígenes marcados así. `lectura`: los demás orígenes de `allowed_origins.local` |
| Red privada | El preflight de Chrome desde una página https se acepta solo para orígenes permitidos |
| Encabezados en Vercel | CSP estricta (`script-src 'self'`, `frame-ancestors 'none'`), `nosniff`, `no-referrer` y `Permissions-Policy` cerrada |

### Por qué el panel publicado es de solo lectura

El código de `mt5-signals.vercel.app` sale del repositorio de GitHub y de la cuenta de Vercel. Si alguna de las dos se viera comprometida, ese código correría en tu navegador con el origen autorizado. Con permiso de solo lectura podría ver la cuenta, pero no operar. El panel local se sirve desde tu disco y no tiene ese riesgo.

### Lo que no hay que hacer

- **No expongas el motor a internet** con un túnel público (ngrok, Cloudflare Tunnel abierto, port forwarding). El control de origen protege del navegador, no de un cliente que llama directamente sin `Origin`. Para usarlo fuera de este PC, sigue [Motor en un VPS](vps.md): red privada con Tailscale y claves del motor (`motor.env`), con las que nada responde sin una clave válida, ni siquiera curl.
- No subas `allowed_origins.local`, `quant_terminal.db` ni `news_cache.json`; `.gitignore` ya los excluye.
