# ADR 0001 · Bot automático: cerebro en Python y EA Guardián en MQL5

- **Estado:** aceptada
- **Fecha:** 10-dic-2026
- **Contexto del plan:** [Plan del bot automático](../plan-bot-automatico.md)

## Contexto

Queremos que el motor opere solo y desatendido. Hoy existen:

- El escáner, el riesgo, la ejecución y el backtest en Python (`main.py`, `execution.py`, `backtest.py`). Hay 186 tests, y el backtest usa el mismo código que el escáner.
- `vps/arrancar_motor_vps.bat`, que relanza el motor si **termina**, pero no si se **cuelga**.
- Un límite conocido: mover a breakeven la pata TP2 depende de que Python esté vivo ([riesgo y seguridad](../riesgo-y-seguridad.md)). La auditoría del 16-nov ([PROPUESTA_MEJORA](../../research/PROPUESTA_MEJORA.md), punto 4.5) propone un EA mínimo para cubrirlo.

## Opciones consideradas

| Opción | A favor | En contra |
|---|---|---|
| **A. Todo en MQL5** (un EA completo) | Corre en el VPS de MQL5 y sobrevive a todo menos al terminal | Reescribir motor, riesgo y backtest. Se pierde la paridad con el laboratorio y los 186 tests |
| **B. Todo en Python** con watchdog | Sin código nuevo en otro lenguaje | Si Python cae, nadie protege las posiciones abiertas |
| **C. Python como cerebro más un EA Guardián que solo protege** | Mantiene la paridad y los tests, y la protección vive dentro del terminal | Dos lenguajes. El EA necesita su propia lógica espejo y sus pruebas |

## Decisión

Opción **C**.

1. **Python decide y abre.** Las señales, las puertas por estrategia y las órdenes siguen en Python, con el mismo código que el backtest.
2. **El EA Guardián nunca abre operaciones.** Solo actúa sobre `MAGIC_NUMBER = 202605`:
   - mueve a breakeven la pata TP2 cuando se cierra la TP1;
   - aplica un kill switch diario propio (−3 %) como segunda capa;
   - protege o cierra las posiciones del bot si el latido del motor, escrito en la carpeta común de MT5, pasa N minutos sin actualizarse.
3. **Un watchdog con latido** sustituye el bucle de `arrancar_motor_vps.bat`: reinicia el motor tanto si termina como si se cuelga. Se basa en `worker/watchdog.py` de BOT-IQ.
4. **Se descarta el VPS de MQL5.** No admite Python ni DLL ([reglas](https://www.mql5.com/en/vps/rules)). Para 24/5 se usa un VPS Windows normal, según [docs/vps.md](../vps.md).

## Consecuencias

- La constitución 7 (stack) se amplía con MQL5, **solo para el Guardián** (enmendada el 10-dic-2026).
- La lógica del Guardián se espeja en `guardian.py` y se prueba en `tests/test_guardian.py`, que además comprueba que los parámetros y nombres del `.mq5` coinciden con los de Python. El `.mq5` debe compilar sin errores ni avisos y se prueba en vivo en la demo.
- **Corrección en la fase 3:** Python **sigue** moviendo el breakeven como respaldo. Ambos usan exactamente el mismo objetivo (el precio de entrada) y la misma regla, así que no compiten: el segundo en llegar no cambia nada. Si el EA no está adjunto, la protección no se pierde.
- Si en el futuro una estrategia necesita latencia de milisegundos, esta decisión se revisa con una ADR nueva.
