# Investigación

## Conclusión actual

| Estrategia | Datos | Neto por operación | t | DSR | Veredicto |
|---|---|---|---|---|---|
| Motor intradía (control C-MOTOR-ACTUAL) | 340 días, 441 ops | −0,04R | −0,72 | 0,005 | No pasa |
| H-A · momentum intradía US100 | M15 2024-2026, 617 ops | −0,060R | −1,70 | 0,001 | Descartada |
| H-B · tendencia 12 meses en D1 | 2000-2026, 1 256 ops | +0,067R | 2,22 | 0,61 | No pasa (falla solo el DSR) |
| H-B2 · la misma regla en 27 mercados nuevos | 2000-2026, 6 144 ops | −0,023R | −1,53 | 0,001 | **No pasa**: ambos tramos negativos |

Con 22 intentos sobre los mismos mercados, el Sharpe deflactado exige más de lo que H-B ofrece: hay un 39 % de probabilidad de que su resultado sea suerte de selección. La vía honesta es la **prueba a futuro**: los datos posteriores a la congelación (15-oct-2026 08:10 UTC) no sufren ese sesgo.

H-B genera una operación al mes por símbolo, así que hacen falta al menos 3 meses (≈ 15 operaciones) para empezar a leer algo.

### H-B2: la prueba fuera de muestra (10-dic-2026)

Se aplicó la regla de H-B, **sin cambiar nada**, a 27 mercados que nunca se usaron para elegirla: 15 divisas, 3 metales y 9 índices de MetaQuotes-Demo, con al menos 1500 sesiones D1 cada uno. La regla, el universo, los costes y el criterio se registraron antes de mirar datos (intento 23).

| Grupo | Operaciones | Neto por operación | t |
|---|---|---|---|
| Divisas | 4 640 | −0,027R | −1,50 |
| Metales | 463 | +0,028R | +0,53 |
| Índices | 1 041 | −0,029R | −0,91 |
| **Total** | **6 144** | **−0,023R** | **−1,53** |

**Lectura:** si H-B tuviera una ventaja general, debería aparecer en mercados nuevos, y no aparece. Lo más probable es que su +0,067R en los 5 mercados originales sea específico de esa muestra o suerte de selección. Esto es coherente con la crítica de Huang et al. (2020): la evidencia por activo del momentum de series temporales es débil.

Qué **no** se hace con este resultado: quedarse con los mercados que salieron positivos (JPN225, GBPJPY, EURCHF…). Eso sería elegir a posteriori, con 27 opciones donde algunas salen bien por azar.

Consecuencias:
- H-B sigue en ensayo en la demo, porque ahí sirve para medir la ejecución sin riesgo.
- Su puerta hacia dinero real no cambia (prueba a futuro con n ≥ 30, t ≥ 2), pero ahora hay que esperar menos de ella.

## Criterios

| Para | Regla |
|---|---|
| Activar auto-trading en un par | Ambos tramos del backtest ≥ +0,05R con ≥ 30 operaciones cada uno y t ≥ 2, tras costes |
| Aceptar una hipótesis nueva | t ≥ 2, DSR ≥ 0,95 con todos los intentos registrados, ambos tramos (60/40) positivos y n ≥ 100 |

## Cómo probar una idea

1. Regístrala con su criterio **antes** de escribir el código (`research/registry.py`). Cuenta como un intento más.
2. Escribe `research/hipotesis/<id>.py` con `run()`.
3. Ejecuta `python -m research.lab <ID>`. Solo se evalúa una vez; un retoque es otra hipótesis.

Detalle de las herramientas en [LABORATORIO.md](../research/LABORATORIO.md).

## Prueba a futuro

```powershell
python forward.py run      # o el panel «Prueba a futuro»
```

Las reglas congeladas son `setups.py`, `signal_engine.py`, `backtest.py`, `costs.py` y `research/hipotesis/h_b.py`. Si cambia una sola línea de ellas, el panel lo marca y la prueba deja de valer. `.gitattributes` fija los fines de línea para que un clon en Windows no altere las huellas.

## Informes

- [Variantes del motor](../research/INFORME_VARIANTES.md): los 20 intentos iniciales.
- [Diagnóstico y hoja de ruta](../research/DIAGNOSTICO_Y_HOJA_DE_RUTA.md): auditoría, fuentes y fases.
- [Fase 2](../research/INFORME_FASE2.md): H-A y H-B en detalle.
- [Auditoría y propuesta de mejora (16-nov-2026)](../research/PROPUESTA_MEJORA.md): defectos corregidos, ficha de decisión de cada señal y cambios pendientes de aprobar.
