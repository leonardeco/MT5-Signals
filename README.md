<div align="center">

<img src="frontend/public/favicon.svg" width="72" alt="MT5 Señales" />

# MT5 Señales · bot automático para MetaTrader 5

**Opera solo, se protege solo y te lo cuenta en el celular, pero solo con dinero real cuando una estrategia demuestra ventaja con datos.**

[![CI](https://github.com/leonardeco/MT5-Signals/actions/workflows/ci.yml/badge.svg)](https://github.com/leonardeco/MT5-Signals/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-motor-009688?logo=fastapi&logoColor=white)
![MetaTrader 5](https://img.shields.io/badge/MetaTrader-5-4A76A8)
![MQL5](https://img.shields.io/badge/MQL5-EA_Guardián-4A76A8)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![Neon](https://img.shields.io/badge/BD-Neon_Postgres-00E599?logo=postgresql&logoColor=070b14)
[![Vercel](https://img.shields.io/badge/app-mt5--signals.vercel.app-000000?logo=vercel)](https://mt5-signals.vercel.app)

[**📱 Abrir la app**](https://mt5-signals.vercel.app) · [Guía de uso](docs/guia-de-uso.md) · [Arquitectura](docs/arquitectura.md) · [Plan por fases](docs/plan-bot-automatico.md) · [Investigación](docs/investigacion.md) · [Constitución](docs/constitution.md)

</div>

---

## 📋 Contenido

1. [Estado honesto](#-estado-honesto)
2. [Qué hace](#-qué-hace)
3. [Arquitectura](#-arquitectura)
4. [Estrategias y etapas](#-estrategias-y-etapas)
5. [Capas de protección](#-capas-de-protección)
6. [La app en el celular](#-la-app-en-el-celular)
7. [Instalación](#-instalación)
8. [Uso diario](#-uso-diario)
9. [Estructura del repositorio](#-estructura-del-repositorio)
10. [Desarrollo](#-desarrollo)
11. [Documentación](#-documentación)
12. [Aviso de riesgo](#-aviso-de-riesgo)

---

## 🎯 Estado honesto

> [!IMPORTANT]
> **Ninguna estrategia tiene ventaja demostrada, así que el bot opera solo en una cuenta demo.** Tras 23 intentos registrados:
> - el motor intradía da −0,04R por operación en el backtest con costes;
> - H-B (tendencia de 12 meses) da +0,067R, pero no pasa el Sharpe deflactado, y su validación en 27 mercados nuevos (H-B2) da −0,023R.
>
> La evidencia limpia sale de la **prueba a futuro**, con reglas congeladas el 15-oct-2026: el motor lleva +0,28R en 34 operaciones, con t = 1,28, que no es concluyente. Cuando haya muestra para decidir (≈ 85 operaciones, hacia marzo de 2027), llega un aviso con el veredicto.

Detalle en [Investigación](docs/investigacion.md).

## ✨ Qué hace

| | |
|---|---|
| **Opera solo** | Dos estrategias: el motor intradía (M15/M5, modo `PARIDAD` ≥ 55, zona, gatillo y salida a las 8 h) y H-B (tendencia de 12 meses en D1), cada una en su [etapa](#-estrategias-y-etapas). En demo operan en *ensayo* para medir la ejecución real. |
| **Se recupera solo** | Un vigilante reinicia el motor si se cae o se cuelga, y la tarea de Windows lo arranca al iniciar sesión. El estado (auto-trading, modo, pausa, etapas) sobrevive a los reinicios. |
| **Se protege dentro de MT5** | El EA Guardián mueve a breakeven la segunda pata del plan y tiene su propio kill switch, aunque Python esté apagado. Nunca abre operaciones. |
| **Te avisa sin ruido** | Por Telegram: cuando ya opera solo, envía únicamente **entradas y cierres reales**, el kill switch, rechazos del broker, la víspera de cada rebalanceo de H-B, el resumen diario, el informe semanal y el día en que hay muestra para decidir (sin spam de señales previas ni de arranques). Responde `/estado`, `/posiciones`, `/pausar` y `/reanudar`. |
| **Se ve en web y celular con cuentas** | La app en Vercel tiene inicio de sesión y registro con correo y contraseña (`scrypt` en Neon, con ojito para ver clave): muestra curva de equidad (24 h / 7 d / 30 d), radar de 5 activos, posiciones, operaciones en R, etapas y prueba a futuro aunque el PC esté apagado. El administrador gestiona accesos en **Usuarios** y puede pausar; los invitados solo ven la demo. |
| **No se engaña** | Backtest con costes reales, hipótesis registradas antes de medir, Sharpe deflactado por el número de intentos y prueba a futuro con reglas congeladas por huella SHA-256. |

![Panel conectado a MetaTrader 5](docs/img/panel.png)

## 🏗 Arquitectura

```mermaid
flowchart LR
    subgraph PC["💻 Tu PC (Windows)"]
        TASK["Tarea de Windows"] --> VIG["vigilante.py<br/>reinicio + latido"]
        VIG --> M["Motor · main.py<br/>escáner, estrategias, riesgo"]
        M <--> MT5["MetaTrader 5<br/>demo del bot"]
        EA["EA Guardián (MQL5)<br/>breakeven · kill switch"] --- MT5
        M --- DB[("SQLite<br/>fuente de verdad")]
        INV["MetaTrader de investigación<br/>(/portable)"] -.- LAB["research/<br/>laboratorio"]
    end
    subgraph Nube["☁️ Vercel"]
        APP["App React<br/>Login · Resumen · Mercado · Análisis · Usuarios"]
        API["Funciones<br/>/api/auth · /api/users · /api/sync · /api/bot · /api/command"]
        NEON[("Neon Postgres<br/>copia + cuentas · plan gratis")]
        BLOB[("Blob<br/>vista Mercado · órdenes pausa")]
    end
    M -- "historial (si cambia, o cada 15 min)" --> API --> NEON
    M -- "foto si cambia (sesión activa)" --> BLOB
    API -. "pausar / reanudar" .-> M
    APP --> API
    M & VIG --> TG["📱 Telegram"]
```

- **La fuente de verdad es el PC.** La nube es una copia para mirar: si se corta internet, el bot sigue operando.
- **El motor solo escucha en `127.0.0.1`.** La nube nunca le habla: es el motor el que envía y el que pregunta si hay una pausa pendiente.
- **La investigación usa su propio MetaTrader** ([ADR 0002](docs/adr/0002-terminal-separado-para-investigacion.md)): descargar historia acapara el terminal y, si fuera el del bot, colgaría el escáner.

Más detalle en [Arquitectura](docs/arquitectura.md) y en las ADR [0001](docs/adr/0001-bot-python-mas-ea-guardian.md) y [0002](docs/adr/0002-terminal-separado-para-investigacion.md).

## 🎚 Estrategias y etapas

| Etapa | Qué hace | Cómo se llega |
|---|---|---|
| **Sombra** | Mide sin enviar órdenes | Es la etapa inicial, y la vuelta automática si en vivo rinde peor que lo esperado |
| **Ensayo demo** | Opera sola, **solo en una cuenta demo**, para medir la ejecución | Lo decide el dueño desde el panel local (constitución 1) |
| **Real 0,25 %** | Opera en real con riesgo reducido | Evidencia + 30 planes sin degradación + `MT5_ALLOW_REAL` |
| **Real 1 %** | Riesgo completo | Igual, tras 30 planes en la etapa anterior |

| Estrategia | Idea | Etapa hoy |
|---|---|---|
| Motor intradía | Tendencia H1, estructura M15, zona y gatillo M5 (`PARIDAD` ≥ 55), SL por estructura, TP1/TP2 y cierre a las 8 h | Ensayo demo |
| H-B | Signo del retorno de 12 meses, rebalanceo cada 21 sesiones, stop de emergencia a 3R | Ensayo demo |

## 🛡 Capas de protección

| Capa | Regla |
|---|---|
| Riesgo por operación | 1 % del balance hasta el SL, spread incluido. El servidor nunca sube el lote |
| Kill switch | −3 % diario. Lo aplican dos veces y de forma independiente: el motor y el EA Guardián |
| Noticias y sesión | Sin calendario reciente no se entra; ventana de ±15 min alrededor de noticias de alto impacto; lunes a viernes de 02:00 a 16:00, hora de Colombia (Londres + cierre de Wall Street) |
| Cuenta | Ensayo solo en demo. En una cuenta real no opera nada sin `MT5_ALLOW_REAL`. En netting no divide los planes |
| Un solo motor | Bloqueo de instancia antes de conectar con MT5 |
| Telegram y web | Solo consultar y (solo el administrador) pausar. Ninguna orden se abre ni se cierra desde fuera del PC |
| Cuentas y claves | Clave exclusiva del motor (`MT5_SYNC_TOKEN`) para escribir; cuentas con contraseña cifrada (`scrypt`) en Neon y rol administrador separado de lectores. `motor.env` y `*.local` fuera de git |

Todo en [Riesgo y seguridad](docs/riesgo-y-seguridad.md).

## 📱 La app en el celular y en la web

Abre **[mt5-signals.vercel.app](https://mt5-signals.vercel.app)** e inicia sesión o crea tu cuenta con correo y contraseña (incluye ojito para mostrar/ocultar la clave).

- **📊 Resumen** *(funciona aunque el PC esté apagado: muestra lo último sincronizado en Neon)*:
  - una frase con el estado del bot («Operando solo en demo», «En pausa», «Kill switch activo»…) y el horario de sesión (`02:00–16:00 COL`);
  - saldo y **curva de equidad** interactiva (**24 h / 7 días / 30 días**) con la variación en dinero y `%`, y cuánto falta para el límite de pérdida del día;
  - posiciones abiertas y últimas operaciones (las dos patas de un plan cuentan como una, con su resultado en R);
  - estrategias con su etapa y los días para el próximo rebalanceo de H-B;
  - estado del sistema (PC, MetaTrader, Guardián) y avisos recientes, plegados;
  - botón **Pausar entradas o Quitar la pausa** (exclusivo para el administrador; el PC lo aplica en menos de un minuto).
- **📈 Mercado**: las señales de los 5 activos (`XAUUSD`, `EURUSD`, `GBPUSD`, `US100`, `USDJPY`) y el copiloto; el gráfico de velas aparece en el panel local, donde está el motor.
- **🔬 Análisis**: la prueba a futuro de cada estrategia, con una barra de cuántas operaciones faltan para poder decidir (85 del Motor, 30 de H-B) y cómo leer la R y la fiabilidad.
- **🛡️ Usuarios** *(exclusiva del administrador)*:
  - agregar o pre-autorizar correos (con o sin contraseña inicial), bloquear/reactivar o eliminar cuentas (cerrando sus sesiones al instante);
  - alternar con un clic entre **Registro abierto** (visitantes entran en modo lectura para ver el Demo) y **Solo autorizados**.

El panel local (`http://localhost:5180` con `start_terminal.bat`) tiene tres pestañas: **Control** (cuenta, auto-trading, kill switch, posiciones y etapas de las estrategias), **Mercado** (gráfico, señales y copiloto) y **Análisis** (backtest, prueba a futuro y bitácora).

## 🚀 Instalación

**Requisitos:** Windows, MetaTrader 5 con una cuenta **demo de cobertura (hedge)**, Python 3.12 y Node 24.

```powershell
git clone https://github.com/leonardeco/MT5-Signals.git
cd MT5-Signals
pip install -r requirements.txt
start_terminal.bat                 # motor en 127.0.0.1:8765 y panel en localhost:5180
```

Para que opere solo, desatendido:

```powershell
.\servicio_motor.ps1 instalar      # arranca solo al iniciar sesión, con su vigilante
.\mql5\instalar_guardian.ps1       # compila el EA; después, adjúntalo a un gráfico (guía de uso)
copy motor.env.example motor.env   # Telegram y opciones (no se sube a git)
python diagnostico.py              # comprueba todo en un paso
```

En MetaTrader, enciende **Algo Trading**. En el panel local, pon las estrategias en **Ensayo demo** y activa el auto-trading. Paso a paso en la [Guía de uso](docs/guia-de-uso.md). Para no depender del PC, sigue [Motor en un VPS](docs/vps.md).

## 🗓 Uso diario

- **No hace falta mirar nada.** Mantén el PC encendido en horario de mercado (lunes a viernes de 02:00 a 16:00, hora de Colombia) y la víspera de cada rebalanceo de H-B; el aviso llega por Telegram.
- `/estado` en Telegram o la pestaña **Resumen** del celular para ver cómo va.
- `/pausar` o el botón **Pausar** para frenar las entradas nuevas.
- `.\servicio_motor.ps1 estado` o `python diagnostico.py` si algo no cuadra.

## 🗂 Estructura del repositorio

> Los archivos de reglas congeladas (`setups.py`, `signal_engine.py`, `backtest.py`, `costs.py` y
> `research/hipotesis/h_b.py`) se reconocen por su ruta en la prueba a futuro. Por eso viven en la raíz: moverlos la
> invalidaría.

```
MT5-Signals/
├── main.py                 Motor: API FastAPI, escáner, auto-trading, endpoints
├── estrategias.py          Etapas por estrategia (sombra → ensayo → real) y sus puertas
├── hb_executor.py          Ejecutor diario de H-B (rejilla congelada, rebalanceo, avisos)
├── signal_engine.py  ❄    Señal del motor intradía (congelado)
├── setups.py         ❄    Zona, gatillo, SL y TP (congelado)
├── execution.py            Órdenes: validación, llenado, reintentos, dos patas, cierre
├── quant_bot_copilot.py    Gestión de posiciones abiertas: modo PARIDAD, parciales, breakeven y cierre 8 h
├── risk_guardian.py        Kill switch diario del motor
├── news_filter.py          Sesión, noticias y exposición por divisa
├── bot_runtime.py          Latido, instancia única, parada ordenada, cuenta, copias de la BD
├── vigilante.py            Reinicia el motor caído o colgado
├── alertas.py              Telegram: avisos, comandos y resúmenes
├── cloud_sync.py           Copia en la nube para la app del celular
├── guardian.py             Contrato y lógica espejo del EA Guardián
├── database.py · journal.py  Bitácora SQLite, ajustes y R por operación
├── diagnostico.py          ¿Está todo listo? (PC o VPS)
├── backtest.py ❄ · costs.py ❄ · forward.py   Backtest con costes y prueba a futuro
├── mql5/                   EA Guardián y su instalador
├── research/               Laboratorio: datos, registro de hipótesis, robustez, H-A, H-B, H-B2
├── frontend/               App React (Vite) y funciones de Vercel (/api/auth, users, sync, bot, command, view)
├── tests/                  Más de 360 tests (pytest)
├── docs/                   Guía, arquitectura, riesgo, plan, investigación, ADR, constitución
├── servicio_motor.ps1 · start_terminal.bat · vps/   Arranque en el PC y en un VPS
└── forward_config.json · forward_results.json · backtest_results.json · costes.json
```

## 🧪 Desarrollo

```powershell
pip install -r requirements-dev.txt
python -m pytest tests -q                              # motor (Windows, con MetaTrader5)
cd frontend; npm ci; npm run lint; npm run build       # app
```

Cada push a `main` pasa por GitHub Actions (tests en Windows, lint y build) y Vercel publica la app. Toda regla nueva
pasa por la [constitución](docs/constitution.md): por ejemplo, ningún cambio de señales, riesgo u órdenes entra sin
tests.

## 📚 Documentación

| Documento | Contenido |
|---|---|
| [Guía de uso](docs/guia-de-uso.md) | Arranque, motor desatendido, Telegram, EA, etapas, diagnóstico y problemas frecuentes |
| [Plan por fases](docs/plan-bot-automatico.md) | De terminal de señales a bot automático: fases 0-8 y su estado |
| [Arquitectura](docs/arquitectura.md) · [API](docs/api.md) | Módulos, ciclo del escáner y endpoints |
| [Riesgo y seguridad](docs/riesgo-y-seguridad.md) | Qué protege la cuenta y qué protege el motor |
| [Investigación](docs/investigacion.md) | Evidencia, criterio de ventaja, H-B2 y cómo probar una idea |
| [Motor en un VPS](docs/vps.md) · [Despliegue](docs/despliegue.md) | Operar sin depender del PC y la publicación en Vercel |
| [Constitución](docs/constitution.md) · [ADR](docs/adr/) | Reglas permanentes y decisiones de arquitectura |

## ⚠️ Aviso de riesgo

Herramienta personal de análisis y automatización. **Nada de lo que muestra es una recomendación de inversión.** Operar
con apalancamiento puede hacer perder más de lo invertido. El bot está pensado para operar en demo mientras ninguna
estrategia demuestre ventaja con datos, y aun así el pasado no garantiza el futuro.
