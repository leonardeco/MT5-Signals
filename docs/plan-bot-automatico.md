# Plan: de terminal de señales a bot automático

Redactado el 10-dic-2026. Cumple la [constitución](constitution.md); donde una fase la necesite cambiar, lo dice y espera tu aprobación.

## Objetivo

El bot corre solo: arranca con Windows, opera sin que nadie lo mire, se recupera de caídas, avisa al móvil y no necesita el panel abierto. Opera **solo** las estrategias que superan su puerta de evidencia; las demás las sigue midiendo en sombra.

> [!IMPORTANT]
> Automatizar no crea ventaja. Hoy ninguna estrategia del repo la ha demostrado. El motor intradía neto de costes da −0,04R. H-B (tendencia de 12 meses) da +0,067R, pero su DSR es 0,61 y no llega a 0,95. Un bot que opera sin ventaja pierde dinero más rápido y con más disciplina que una persona. Por eso la mitad de este plan son puertas, no órdenes.

## Punto de partida

| Ya existe en este repo | Falta para que sea un bot |
|---|---|
| Escáner cada 1,5 s dentro de `main.py` (no necesita el panel) | Arranque solo al iniciar sesión, sin ventanas de consola |
| Riesgo: 1 %, kill switch −3 %, noticias, sesión, exposición | Watchdog que reinicie el motor caído o colgado |
| Órdenes en dos patas: el parcial TP1 lo cierra el broker | Breakeven y gestión de la pata TP2 sin depender de Python |
| `history_allows_auto` como puerta | Ejecutor para H-B (D1). Hoy H-B solo existe en el laboratorio |
| Prueba en sombra con reglas congeladas (15-oct) | Estado del auto-trading persistente; hoy vuelve a `False` al reiniciar |
| Diario, backtest con costes, laboratorio | Alertas y resumen diario en el móvil |
| | Puertas por estrategia y símbolo: sombra → ensayo demo → real |

## Qué se reutiliza de BOT-IQ

| Pieza de BOT-IQ | Uso aquí |
|---|---|
| `worker/watchdog.py`: latido en archivo, reinicio con espera creciente, alertas por patrón de log, puerto de bloqueo | Se adapta casi tal cual para lanzar `uvicorn main:app` |
| `servicio_motor.ps1`: tarea de Windows al iniciar sesión (`instalar`, `iniciar`, `detener`, `estado`, `quitar`) | Igual, con el nombre «MT5 Señales Motor» |
| `daily_summary.py`: resumen diario como función pura y probada, con envío a Telegram | Mismo patrón con R, kill switch y prueba a futuro |
| `IQ_ALLOW_REAL`: la cuenta real queda bloqueada salvo una variable explícita | `MT5_ALLOW_REAL` más la comprobación de `account_info().trade_mode` |
| `lease.py`: un solo motor por cuenta | Aquí basta un bloqueo local, porque MT5 vive en un solo PC |
| Regla estricta con validación en vivo antes de activar | Puertas por estrategia (fase 4) |
| Constitución 4: «simulación = ejecución» | El ejecutor de H-B importa el mismo código congelado de `h_b.py` |

Lo que no se copia: Neon y Next.js. Aquí el motor y el panel ya hablan directo, y la constitución fija SQLite, FastAPI y React.

## Decisión de arquitectura

```mermaid
flowchart LR
    subgraph PC["PC o VPS Windows"]
        TASK["Tarea de Windows"] --> WD["watchdog.py<br/>latido + reinicio"]
        WD --> M["Motor main.py<br/>escáner + ejecutores"]
        M <--> MT5["terminal64.exe"]
        EA["EA Guardián MQL5<br/>dentro de MT5"] --- MT5
        M -. latido en archivo común .-> EA
        M --- DB[(SQLite)]
    end
    M & WD --> TG["Telegram"]
    TG -. /estado /pausar .-> M
```

- **El cerebro sigue en Python.** El motor, el riesgo y los tests ya están ahí, y reescribirlos en MQL5 rompería la paridad con el backtest.
- **Hay un EA pequeño, el «Guardián», dentro de MT5.** Solo protege y no abre operaciones: breakeven de la pata TP2, kill switch diario y cierre de las posiciones del bot si el motor deja de latir durante N minutos. Así resuelve el «límite conocido» de [riesgo y seguridad](riesgo-y-seguridad.md).
- **No se usa el VPS de MQL5.** No admite Python ni DLL ([reglas del servicio](https://www.mql5.com/en/vps/rules), [foro MQL5](https://www.mql5.com/en/forum/509181)). Para 24/5 sin este PC hace falta un VPS Windows normal (fase 6).

---

## Fases

Cada fase termina con `python -m pytest tests -q` en verde, un commit y la documentación al día. Los criterios van en formato EARS.

### Fase 0 · Línea base (1 sesión)

- [x] Commitear los cambios pendientes del panel (adaptación al móvil).
- [x] Integrar el PR #1 de GitHub (16-nov), que este PC no tenía. Trajo:
  - claves del motor para un VPS (`engine_auth.py`, `motor.env`);
  - [docs/vps.md](vps.md) y `vps/arrancar_motor_vps.bat`, que relanza el motor si termina, pero no si se cuelga;
  - arreglos de ejecución y la ficha de decisión;
  - [research/PROPUESTA_MEJORA.md](../research/PROPUESTA_MEJORA.md), que ya pedía el EA de breakeven.

  Se conservan las dos vías remotas: la clave del celular, vía Vercel, y las claves del motor en el VPS. Quedan 186 tests en verde.
- [x] [ADR 0001](adr/0001-bot-python-mas-ea-guardian.md): Python como cerebro y EA Guardián que solo protege.
- [x] Cuenta demo nueva. La 114125612 caducó por inactividad («Invalid account»), y el 10-dic se abrió la **116947655** en MetaQuotes-Demo: cobertura (hedge), 100 000 USD, 1:100. US100 se resuelve a `USTEC`, el mismo símbolo con que se congeló la caché, así que la prueba no cambia.
- [x] `python forward.py run` el 10-dic, con 8 semanas después de la congelación y ninguna regla modificada. Resultados en la tabla siguiente.
- [x] Las tres [decisiones](#decisiones-aprobadas-el-10-dic-2026), aprobadas.

| Estrategia | n | R medio | t | IC 95 % | Lectura |
|---|---|---|---|---|---|
| Motor intradía | 34 | +0,28 | 1,28 | −0,15 a +0,71 | No significativo. El intervalo incluye el −0,04 del backtest. Las operaciones se concentran en EURUSD (12) y GBPUSD (15), que se mueven juntos, y USDJPY da −0,67 |
| H-B (12 meses, D1) | 5 | −0,22 | −0,32 | −1,55 a +1,11 | Ruido puro: 5 operaciones no dicen nada |

**Qué significa:** nada cambia todavía. Con la dispersión observada (≈ 1,3R por operación), confirmar +0,28R necesitaría unas 83 operaciones, y confirmar +0,05R unas 2600. **No se tocan las reglas por este resultado**: hacerlo sería elegir a posteriori y anularía la prueba. La próxima lectura será a mediados de enero de 2027.

**Fase 0 terminada el 10-dic-2026.**

### Fase 1 · Motor desatendido (2-3 sesiones)

Objetivo: el motor corre solo y sobrevive a caídas, cuelgues y reinicios del PC.

**Estado (10-dic-2026): hecha y probada en vivo** con MT5 conectado a la demo 116947655:

| Prueba | Resultado |
|---|---|
| Matar el motor | Relanzado en 12 s, con el modo guardado intacto |
| Congelar el motor (vivo, sin latido) | Detectado y relanzado. Prueba hecha con la tolerancia bajada a 20 s; la normal es 180 s |
| Segundo motor | Se niega a arrancar antes de conectar con MT5 (código 3) |
| Motor abierto a mano | El vigilante espera y no lanza otro |
| Parada ordenada | El motor cierra limpio en 1,5 s |

Falta **instalar la tarea de Windows** (`.\servicio_motor.ps1 instalar`), que toca la configuración del sistema y la decides tú, y **reiniciar Windows** para comprobarla. El resto está en `vigilante.py`, `bot_runtime.py` y `servicio_motor.ps1`.

Además de lo previsto, ya se aplica la protección de cuenta real (`MT5_ALLOW_REAL`) que estaba prevista para la fase 4.

- `bot/watchdog.py`, adaptado de BOT-IQ: lanza uvicorn, vigila el latido que escribe `market_scanner_loop` y reinicia con espera creciente. Log rotativo en `logs/motor.log`.
- `servicio_motor.ps1`: tarea de Windows al iniciar sesión, oculta y sin permisos de administrador.
- Abre `terminal64.exe` si no está, espera a que tenga sesión iniciada y, si no la consigue, alerta.
- Guarda en SQLite el estado del auto-trading, del modo y de las pausas; hoy se pierde al reiniciar.
- Bloqueo de instancia única, para que nunca haya dos motores contra la misma cuenta.
- Comprobación de la cuenta al conectar. En una cuenta *netting*, las dos patas de un plan se fusionarían en una sola posición, así que el motor se niega a enviar planes divididos. Además avisa si «Algo Trading» está apagado en el terminal (hoy lo está).
- `start_terminal.bat` sigue sirviendo para el uso manual con panel. `vps/arrancar_motor_vps.bat` pasa a lanzar el watchdog en vez de su bucle propio.

Criterios:
- CUANDO el proceso del motor termina, EL SISTEMA lo relanza en ≤ 30 s y registra la causa.
- SI el latido del escáner pasa 180 s sin actualizarse, ENTONCES EL SISTEMA reinicia el motor.
- SI hay más de 10 reinicios en una hora, ENTONCES EL SISTEMA deja de reiniciar, deja el auto-trading apagado y alerta.
- CUANDO el motor arranca, EL SISTEMA recupera el estado de auto-trading y pausas que había antes del reinicio.
- SI ya hay un motor escuchando, ENTONCES un segundo arranque termina sin conectarse a MT5.
- SI la cuenta conectada es *netting*, ENTONCES EL SISTEMA no envía planes en dos patas y lo avisa.

**Terminada cuando** matar el proceso a mano, colgarlo con un `sleep` de prueba y reiniciar Windows dejen siempre el motor de vuelta sin tocar nada.

### Fase 2 · Avisos y control desde el móvil (1-2 sesiones)

**Estado (10-dic-2026): hecha y probada de punta a punta** con el bot @Lanxa_bot: llegan el mensaje de prueba y el aviso de arranque del motor, y `/estado`, `/pausar` y `/reanudar` responden desde el móvil. Está en `alertas.py`, integrada en el motor y en el vigilante, con 38 tests. La configuración vive en `motor.env` (fuera de git); pasos en la [guía de uso](guia-de-uso.md#avisos-en-el-móvil-telegram).

De paso se corrigió un fallo de la fase 1: los tests de la API escribían el modo del copiloto en la base de datos real. Ahora `tests/conftest.py` aísla esos ajustes.

- `alertas.py`: Telegram con `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID` en `motor.env`, anti-spam por clase de alerta y el token ocultado en los logs.
- Eventos: señal ACTIVADA, orden enviada o rechazada (con el deslizamiento), kill switch, caída o reinicio, MT5 desconectado, calendario de noticias caducado, reglas congeladas modificadas.
- Resumen diario a las 8:00 con saldo, R del día y de la semana, posiciones, estado de cada puerta y avance de la prueba a futuro.
- Comandos de **solo lectura más pausa**: `/estado`, `/posiciones`, `/pausar`, `/reanudar`. Solo responde al `chat_id` configurado. **No hay comando para abrir operaciones.**

Criterios:
- CUANDO salta el kill switch, EL SISTEMA envía una alerta en ≤ 10 s.
- SI un mensaje llega de un chat distinto de `TELEGRAM_CHAT_ID`, ENTONCES EL SISTEMA lo ignora y lo registra.
- CUANDO se recibe `/pausar`, EL SISTEMA deja de abrir posiciones y mantiene la gestión de las abiertas.
- SI Telegram no responde, ENTONCES EL SISTEMA sigue operando y lo registra; una alerta fallida nunca detiene el motor.

### Fase 3 · EA Guardián en MQL5 (2-3 sesiones)

**Estado (10-dic-2026): hecha.**
- `mql5/GuardianSenales.mq5` compila sin errores ni avisos y quedó instalado con `mql5/instalar_guardian.ps1`.
- Está adjunto a EURUSD H1 en la demo 116947655 y comprobado en vivo: escribe su estado cada segundo, lee el latido del motor (1 s) y tomó 100 000 como balance de inicio del día.
- La lógica espejo está en `guardian.py`, con 26 tests, que incluyen la paridad de parámetros con el `.mq5`.
- **Sin probar todavía con una posición real.** El breakeven y el kill switch se ejercitarán en la fase 4, cuando el modo ensayo abra operaciones en la demo.
- Por defecto, sin latido del motor el EA **solo avisa**: así no altera operaciones que el broker ya protege con su SL y su TP.

- `mql5/GuardianSenales.mq5`: solo actúa sobre `MAGIC_NUMBER = 202605`.
  - Cuando la pata TP1 se cierra, mueve la pata TP2 a breakeven.
  - Kill switch diario propio (−3 %) como segunda capa, independiente de Python.
  - Lee el latido que el motor escribe en la carpeta común de MT5. Si pasa N minutos sin latido, cierra o protege las posiciones del bot según la configuración y lo marca.
- Instalación documentada: copiar a `MQL5/Experts`, compilar, adjuntar a un gráfico y activar «Algo Trading».
- Tests en Python de la lógica espejo, y una prueba en el probador de estrategias de MT5.

Criterios:
- CUANDO la pata TP1 de un plan se cierra, EL SISTEMA mueve el SL de la pata TP2 a la entrada en ≤ 1 tick aunque el motor esté apagado.
- MIENTRAS la pérdida del día sea ≥ 3 %, EL SISTEMA bloquea nuevas posiciones del bot desde el EA.
- EL SISTEMA nunca modifica posiciones con otro `MAGIC_NUMBER`.

### Fase 4 · Ejecutores y puertas por estrategia (3-4 sesiones)

**Estado (10-dic-2026): construida.**

Decisiones del dueño (10-dic-2026):
- las dos estrategias pasan a ensayo en la demo;
- la exposición se cuenta **por estrategia**: el límite de 2 por divisa solo cuenta las posiciones del motor intradía, y H-B tiene su propio presupuesto de 1R por símbolo;
- H-B lleva un **stop de emergencia a 3R** en el broker, que es una pequeña desviación del backtest, documentada.

Cómo quedó:
- `estrategias.py` define las etapas y sus reglas. Subir siempre lo decide el dueño desde el panel; bajar a sombra es automático si hay degradación. Esto cambia el plan original, que preveía subidas automáticas: así es más seguro.
- `hb_executor.py` usa la rejilla y la señal de `h_b.py` (congelado). Un test comprueba que elige los mismos días y la misma dirección que `tsmom_trades`.
- El panel tiene la tarjeta «Estrategias y etapas», y `/estado` las muestra.
- Hay 37 tests nuevos (317 en total).

El corazón del bot. Cada combinación de estrategia y símbolo vive en una de estas etapas:

```mermaid
stateDiagram-v2
    [*] --> SOMBRA
    SOMBRA --> ENSAYO_DEMO: pasa la puerta de evidencia
    ENSAYO_DEMO --> REAL_MICRO: ≥ 30 ops en demo y vivo ≈ backtest
    REAL_MICRO --> REAL: ≥ 30 ops reales sin degradación
    ENSAYO_DEMO --> SOMBRA: vivo < backtest − 2σ
    REAL_MICRO --> SOMBRA: idem o drawdown > tope
    REAL --> SOMBRA: idem
```

- **Interfaz común de estrategia:** `señal(datos) → plan | None`, con el mismo código en backtest, sombra y vivo.
- **Ejecutor de H-B:** se evalúa al cierre de D1, abre al inicio de la sesión siguiente, mantiene 21 sesiones y usa el stop por volatilidad. Importa `research/hipotesis/h_b.py` sin editarlo, para no invalidar la congelación.
- **Ejecutor del motor intradía:** el actual, con su puerta `history_allows_auto`.
- **Etapas en SQLite**, visibles en el panel y en `/estado`. Bajan solas a SOMBRA, pero nunca suben sin cumplir el criterio.
- **Riesgo por etapa:** ENSAYO_DEMO al 1 %, REAL_MICRO al 0,25 % y REAL al 1 %.
- **Cuenta real bloqueada** salvo `MT5_ALLOW_REAL=true` **y** una etapa REAL_MICRO o REAL.

Criterios:
- EL SISTEMA no envía órdenes de una estrategia en etapa SOMBRA.
- SI `account_info().trade_mode` no es demo y `MT5_ALLOW_REAL` no es `true`, ENTONCES EL SISTEMA no envía ninguna orden y alerta.
- CUANDO el R medio en vivo de una etapa cae por debajo del backtest menos 2 errores estándar con n ≥ 20, EL SISTEMA la devuelve a SOMBRA y alerta.
- EL SISTEMA calcula las señales en vivo y en backtest con la misma función; un test lo comprueba con velas fijas.

> [!NOTE]
> Con las reglas actuales, al terminar esta fase **el bot no abrirá ninguna operación**: todo seguirá en SOMBRA. Eso es correcto. La fase 5 es la que puede cambiarlo, y si quieres verlo operar ya en demo, mira la decisión 1.

### Fase 5 · Investigación continua (sesiones recurrentes)

**Estado (10-dic-2026): en marcha.**
- Prueba a futuro semanal automática: el motor la recalcula en fin de semana y la manda por Telegram.
- **H-B2 (intento 23): no pasa.** Es la regla de H-B, sin tocar, en 27 mercados nuevos: −0,023R, t −1,53, con los dos tramos negativos. No hay evidencia de que H-B tenga una ventaja general. Detalle en [Investigación](investigacion.md#h-b2-la-prueba-fuera-de-muestra-10-dic-2026).
- La investigación usa un MetaTrader aparte ([ADR 0002](adr/0002-terminal-separado-para-investigacion.md)), así que no cuelga al bot.
- **Pausa en las ideas nuevas** (recomendación del 10-dic-2026): con 23 intentos, cada idea nueva sube el listón y la fuente limpia es la prueba a futuro. El motor avisa por Telegram cuando hay muestra para decidir (≈ 85 operaciones del motor, hacia marzo de 2027) y con qué veredicto.
- Lección aprendida: las descargas de historia cuelgan el motor si corren a la vez, así que ahora se niegan a hacerlo.

La única forma de que el bot llegue a operar con dinero es encontrar ventaja.

- Tarea semanal automática: `forward.py run` más un resumen por Telegram del avance y la significancia acumulada.
- **H-B tiene un problema de muestra.** Da 1 operación al mes por símbolo; con 5 símbolos, 3 meses dejan unas 15 operaciones, que no deciden nada. La palanca con más respaldo publicado es **ampliar el universo**. El momentum de series temporales se documenta en carteras diversificadas de decenas de mercados (Moskowitz, Ooi y Pedersen 2012). Propuesta: registrar **H-B2** (intento 23) con la misma regla sobre 15-25 símbolos de MT5 (FX mayores y cruces, índices, metales, energía) y su criterio fijado antes de mirar los datos.
- Cada idea nueva pasa por `python -m research.lab` y suma al contador de intentos (constitución 3).
- Revisión trimestral: qué etapas suben, cuáles bajan y qué se descarta.

**Hecho cuando** sea un hábito: no tiene fin. Una estrategia sale de aquí hacia ENSAYO_DEMO solo si pasa su puerta.

### Fase 6 · Infraestructura 24/5 (1 sesión más la contratación)

**Estado (10-dic-2026): lista la parte que no depende del VPS.**
- `python diagnostico.py` revisa si la máquina está lista.
- El motor hace una copia diaria en caliente de la base de datos (`copias\`, 14 días).
- El 10-dic el PC estuvo apagado 9 horas sin operar: ese es el argumento para el VPS.

- Opción A, **este PC**: gratis. Requiere desactivar la suspensión, tener un SAI si hay cortes, el inicio de sesión automático de Windows y aceptar huecos cuando el PC se apague.
- Opción B, **VPS Windows** cerca del servidor del broker: unos 10-30 USD al mes. La guía ya existe en [docs/vps.md](vps.md) (Autologon, tarea al iniciar sesión, Tailscale serve y claves del motor). Falta que use el watchdog de la fase 1 en lugar del bucle del `.bat`.
- Ver desde el móvil: ya resuelto de dos formas. La clave del celular lee una foto publicada en Vercel, y las claves del motor sirven con Tailscale en el VPS. Nunca un túnel público.
- Copia diaria de `quant_terminal.db`.

Criterio: EL SISTEMA reporta en el resumen diario el porcentaje de tiempo en marcha de la semana, con un objetivo ≥ 99 % en horario de mercado.

### Fase 7 · Paso a dinero real (solo si una etapa lo gana)

No se planifica por fecha. Se activa cuando una estrategia completa ENSAYO_DEMO.

- Primero la cuenta real con el mínimo y REAL_MICRO al 0,25 %.
- Se compara el deslizamiento y los costes reales contra demo, porque los spreads de demo suelen ser menores.
- Tienes un botón de apagado total (`/pausar` y el kill switch) y lo pruebas antes del primer día.

---

### Fase 8 · App web en la nube para el celular

**Estado (10-dic-2026): hecha y probada de punta a punta.**

Decisiones del dueño:
- base de datos Neon con el plan gratis, creada desde Vercel;
- desde la web solo se puede ver y pausar;
- se entra con la clave del celular.

Cómo quedó:
- `mt5-signals-db` (Neon, plan Free sin tarjeta) es una **copia** para mirar. La fuente de verdad sigue en el SQLite del PC.
- Hay tres funciones de Vercel:
  - `/api/sync`: el motor escribe, con su propia clave;
  - `/api/bot`: el celular lee;
  - `/api/command`: pausar o reanudar, a través de Blob para no despertar a Neon.
- `cloud_sync.py` envía cuando algo cambia y cada 15 minutos. Así Neon duerme el resto del tiempo y no se pasa de las horas de cómputo gratis.
- La app publicada tiene las pestañas **Resumen** (funciona con el PC apagado), **Mercado** (señales en vivo), **Análisis** (prueba a futuro) y **Usuarios** (solo el administrador).
- Verificado en vivo:
  - el motor sincronizó y la nube devolvió cuenta, etapas, operaciones, avisos y prueba a futuro;
  - sin clave, o con una falsa, responde 401;
  - «comprar» se rechaza;
  - la pausa se aplicó en 6 s y la reanudación en 61 s.
- El README se reestructuró para describir el bot completo.

### Revisión del 15-dic-2026

Primera revisión con operaciones reales en la demo: 3 planes el 14-dic (+510, −976 y +503 USD; la cuenta quedó en 100 037,96). Los mecanismos (dos patas, parcial, breakeven, cierre por stop) funcionaron. Hallazgos y arreglos:
- **El EA Guardián llevaba 5 días caído sin que nadie lo notara:** el motor solo lo anotaba en el panel. Ahora avisa por Telegram a los 10 minutos.
- **El PC se suspendía a las 2 horas sin uso,** con huecos de 5,2 y 1,6 horas el 15-dic. Se desactivó el sueño enchufado y el vigilante ya no reinicia el motor al despertar.
- **Las horas de cierre de la bitácora estaban desplazadas 3 horas** (usaban la hora local del PC en vez de la del servidor del broker). Corregido, y las 6 filas existentes reparadas con copia previa.

## Decisiones (aprobadas el 10-dic-2026)

1. **Modo ensayo en demo: sí.** La [constitución 1](constitution.md) queda enmendada: en cuenta demo, una estrategia en ENSAYO_DEMO puede operar sola para medir la ejecución. En cuenta real nunca opera sin pasar la puerta. Se aplica desde la fase 4, en la demo 116947655.
2. **Dónde corre:** en este PC primero, y en un VPS ([docs/vps.md](vps.md)) cuando haya algo que operar.
3. **Telegram:** solo lectura más pausa (`/estado`, `/posiciones`, `/pausar`, `/reanudar`). Sin comandos para abrir ni cerrar operaciones.

## Calendario orientativo

| Semana | Fases |
|---|---|
| 1 | 0 y 1 |
| 2 | 2 y 3 |
| 3-4 | 4 y registro de H-B2 |
| Desde la 4 | 5 (continua) y 6 cuando haga falta |
| Sin fecha | 7, condicionada a la evidencia |

## Fuentes

- [Reglas del VPS de MQL5: sin DLL](https://www.mql5.com/en/vps/rules) · [MQL5 VPS no admite Python](https://www.mql5.com/en/forum/509181)
- [Moskowitz, Ooi y Pedersen: Time Series Momentum](https://fairmodel.econ.yale.edu/ec439/jpde.pdf)
- [Bailey y López de Prado: The Deflated Sharpe Ratio](https://papers.ssrn.com/abstract=2460551)
- Repositorio de referencia: [leonardeco/BOT-IQ](https://github.com/leonardeco/BOT-IQ) (watchdog, tarea de Windows, Telegram y regla estricta)
