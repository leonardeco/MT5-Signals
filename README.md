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
| **Opera solo** | Dos estrategias: el motor intradía (M15/M5, con zona y gatillo) y H-B (tendencia de 12 meses en D1), cada una en su [etapa](#-estrategias-y-etapas). En una demo operan en *ensayo* para medir la ejecución real. |
| **Se recupera solo** | Un vigilante reinicia el motor si se cae o se cuelga, y la tarea de Windows lo arranca al iniciar sesión. El estado (auto-trading, pausa, etapas) sobrevive a los reinicios. |
| **Se protege dentro de MT5** | El EA Guardián mueve a breakeven la segunda pata del plan y tiene su propio kill switch, aunque Python esté apagado. Nunca abre operaciones. |
| **Te avisa** | Por Telegram: cada orden y su deslizamiento, el kill switch, las caídas, la víspera de cada rebalanceo de H-B, el resumen diario, el informe semanal y el día en que hay datos para decidir. También responde `/estado`, `/posiciones`, `/pausar` y `/reanudar`. |
| **Se ve en el celular** | La app en Vercel muestra estado, posiciones, operaciones, etapas, prueba a futuro y avisos desde la copia en la nube (Neon), así que funciona aunque el PC esté apagado. Desde ahí se puede pausar, pero nunca operar. |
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
        APP["App React<br/>pestañas Bot y Mercado"]
        API["Funciones<br/>/api/sync · /api/bot · /api/command"]
        NEON[("Neon Postgres<br/>copia · plan gratis")]
        BLOB[("Blob<br/>foto en vivo · órdenes")]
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
| Motor intradía | Tendencia H1, estructura M15, zona y gatillo M5, SL por estructura y TP1/TP2 | Ensayo demo |
| H-B | Signo del retorno de 12 meses, rebalanceo cada 21 sesiones, stop de emergencia a 3R | Ensayo demo |

## 🛡 Capas de protección

| Capa | Regla |
|---|---|
| Riesgo por operación | 1 % del balance hasta el SL, spread incluido. El servidor nunca sube el lote |
| Kill switch | −3 % diario. Lo aplican dos veces y de forma independiente: el motor y el EA Guardián |
| Noticias y sesión | Sin calendario reciente no se entra; ventana de ±15 min alrededor de noticias de alto impacto; de 02:00 a 15:00, hora de Colombia |
| Cuenta | Ensayo solo en demo. En una cuenta real no opera nada sin `MT5_ALLOW_REAL`. En netting no divide los planes |
| Un solo motor | Bloqueo de instancia antes de conectar con MT5 |
| Telegram y web | Solo consultar y pausar. Ninguna orden se abre ni se cierra desde fuera del PC |
| Claves | Clave del motor y clave del celular distintas. `motor.env` y los `*.local` están fuera de git |

Todo en [Riesgo y seguridad](docs/riesgo-y-seguridad.md).

## 📱 La app en el celular

Abre **[mt5-signals.vercel.app](https://mt5-signals.vercel.app)** y escribe la clave del celular, que está en el engranaje del panel local.

- **🤖 Bot**:
  - estado y última sincronización, saldo y resultado del día;
  - etapas y días que faltan para cada rebalanceo;
  - posiciones abiertas, últimas operaciones en R, prueba a futuro y avisos;
  - botón **Pausar o Quitar la pausa**, que el PC aplica en menos de un minuto.

  Funciona aunque el PC esté apagado: muestra lo último que sincronizó.
- **📈 Mercado**: las señales y el gráfico en vivo, cuando el PC está encendido.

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

- **No hace falta mirar nada.** Mantén el PC encendido en horario de mercado (de 02:00 a 15:00) y la víspera de cada rebalanceo de H-B; el aviso llega por Telegram.
- `/estado` en Telegram o la pestaña **Bot** del celular para ver cómo va.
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
├── quant_bot_copilot.py    Gestión de posiciones abiertas: parciales y breakeven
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
├── frontend/               App React (Vite) y funciones de Vercel (frontend/api)
├── tests/                  Más de 350 tests (pytest)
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
