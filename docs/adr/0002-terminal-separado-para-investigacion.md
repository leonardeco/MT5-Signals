# ADR 0002 · Un MetaTrader solo para investigar

- **Estado:** aceptada
- **Fecha:** 10-dic-2026

## Contexto

El 10-dic, al preparar los datos de H-B2 (D1 desde el año 2000 de 28 símbolos nuevos), el escáner del motor se colgó
varias veces. El vigilante lo reinició 3 veces en 15 minutos y después el motor ni siquiera podía arrancar.

La causa: MetaTrader 5 guarda la historia en velas de 1 minuto y construye las demás temporalidades a partir de
ellas ([fxnx](https://fxnx.com/en/blog/missing-xauusd-history-mt5-load-full-bars-real-ticks)). Pedir D1 desde el
2000 obliga al terminal a descargar unos 25 años de velas M1 por símbolo, unos 4 minutos cada uno. Mientras lo hace,
no atiende a otros clientes. Además, `symbol_select` dejó los símbolos en la lista del terminal, que seguía
recibiendo sus cotizaciones.

## Opciones

| Opción | Problema |
|---|---|
| Investigar solo en fin de semana, con el motor parado | Lento, manual y frena la investigación |
| Datos externos (Dukascopy, Yahoo) | No son los precios del broker: cambiaría una hipótesis ya registrada (H-B2) y gastaría otro intento |
| **Segundo terminal en modo `/portable`** | Ocupa 342 MB y pide iniciar sesión una vez |

## Decisión

Un segundo MetaTrader, copia de la instalación, en `C:\Users\MI PC\MT5-Investigacion`, que se ejecuta con
`/portable`: sus datos viven en su propia carpeta. Es la práctica habitual para varias instancias
([ayuda de MT5](https://www.metatrader5.com/en/terminal/help/start_advanced/start),
[StackOverflow](https://stackoverflow.com/questions/63975284)).

`research.data.connect()`:
- usa ese terminal si existe (`MT5_RESEARCH_PATH` lo cambia);
- si no está abierto, lo abre **ese** ejecutable, porque `initialize(path=)` abre un terminal nuevo cuando no
  encuentra uno en marcha ([LinuxThai](https://www.linuxthai.org/en/article/mt5-python-attach-not-launch));
- comprueba con `terminal_info().path` que se conectó al terminal correcto y que tiene sesión;
- sin terminal de investigación, vuelve al del bot y entonces exige el motor parado (`ensure_motor_stopped`).

## Consecuencias

- La investigación (`research.data`, `hb2_datos` y `python forward.py run`) nunca bloquea al bot.
- El terminal de investigación inicia sesión en la misma demo y no tiene EAs ni Algo Trading: no opera.
- Al pasar al VPS (fase 6), el reparto será natural: el VPS opera y este PC investiga.
- Lección registrada: nunca añadir símbolos con `symbol_select` en el terminal del bot.
