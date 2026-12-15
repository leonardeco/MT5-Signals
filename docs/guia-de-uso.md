# Guía de uso

## Arranque

1. Abre MetaTrader 5 e inicia sesión. Mientras la prueba a futuro no termine, usa la cuenta demo.
2. Ejecuta `start_terminal.bat`.
3. Se abre [http://localhost:5180](http://localhost:5180). El encabezado debe decir **MT5 CONECTADO**.

| Puerto | Qué es |
|---|---|
| `127.0.0.1:8765` | Motor (FastAPI + MetaTrader 5). Solo escucha en este PC |
| `localhost:5180` | Panel local, el que puede operar |
| `localhost:4180` | `npm run preview` del build |

Estos puertos son propios a propósito: `8000` y `5173` los usa otro proyecto de este PC, y el panel acababa hablando con una API que no era la suya.

Arranque manual, si lo necesitas:

```powershell
python -m uvicorn main:app --host 127.0.0.1 --port 8765
cd frontend; npm run dev
```

## Motor desatendido (sin abrir nada)

El motor puede correr solo, sin el panel ni la consola. Lo lanza `vigilante.py`, que:
- lo relanza si se cae (en unos 10 s) o si se cuelga (sin latido durante 3 min);
- se rinde tras 10 reinicios en una hora y deja el auto-trading **apagado**;
- espera, sin lanzar un segundo motor, si ya hay uno abierto con `start_terminal.bat`.

El auto-trading y el modo del copiloto se guardan en la base de datos: tras un reinicio, el motor vuelve al mismo estado.

```powershell
.\servicio_motor.ps1 instalar   # arranca solo, oculto, cada vez que inicias sesión en Windows
.\servicio_motor.ps1 estado     # si corre, último latido y últimas líneas del log
.\servicio_motor.ps1 detener    # parada ordenada (el escáner termina su vuelta antes de cerrar)
.\servicio_motor.ps1 quitar     # detiene y elimina la tarea
```

Los registros están en `logs\vigilante.log` (reinicios y alertas) y `logs\motor.log` (salida del motor). El panel
local sigue funcionando igual: con el motor ya en marcha, `start_terminal.bat` solo abre el panel.

## ¿Está todo listo? (diagnóstico)

```powershell
python diagnostico.py
```

Revisa en un paso la tarea de Windows, el motor y su latido, MetaTrader, la cuenta (demo o real, cobertura o
netting), Algo Trading, el EA Guardián, Telegram, las estrategias que operan y la copia de la base de datos. Cada
problema trae su solución. Sirve igual en este PC que en un VPS. No abre otra conexión con MetaTrader: lo lee todo
del motor.

El motor hace además una **copia diaria de `quant_terminal.db`** en `copias\` y guarda las 14 más recientes. Esa
carpeta no se sube a git.

> [!WARNING]
> No ejecutes descargas de historia (`python -m research.data`, `python -m research.hb2_datos`) con el motor en
> marcha: acaparan MetaTrader y el escáner se cuelga. Los scripts se niegan si detectan el motor. Detenlo antes con
> `.\servicio_motor.ps1 detener` y vuelve a iniciarlo al terminar.

## Estrategias y etapas

La tarjeta **Estrategias y etapas** del panel local muestra cada estrategia: el motor intradía y H-B (tendencia de
12 meses en D1). Para cada una se ve:
- su etapa;
- si puede enviar órdenes con la cuenta conectada, y si no, por qué;
- su resultado en vivo desde que entró en la etapa.

| Etapa | Qué hace |
|---|---|
| Sombra | Mide sin operar |
| Ensayo en demo | Opera sola **solo en una cuenta demo**, aunque no tenga ventaja demostrada, para medir la ejecución real |
| Real 0,25 % / Real 1 % | Exigen evidencia, 30 planes sin degradación y `MT5_ALLOW_REAL=true` |

Para que una estrategia opere hacen falta su etapa **y** el interruptor de auto-trading encendido. `/pausar` en
Telegram detiene las entradas nuevas de las dos. Si una estrategia rinde en vivo claramente peor que lo esperado,
vuelve sola a sombra y te avisa.

H-B abre una posición por símbolo cada 21 sesiones, a partir de la 01:00 del servidor, con un stop de emergencia a 3R,
y la cierra al empezar el periodo siguiente. Su estado por símbolo aparece en la misma tarjeta.

## EA Guardián (protección dentro de MetaTrader)

Es un asesor experto que vive en MetaTrader y **solo protege**: nunca abre operaciones y solo toca las del bot
(magic 202605). Sigue funcionando aunque el motor de Python esté apagado.

| Qué hace | Cuándo |
|---|---|
| Stop a breakeven de la pata TP2 | En cuanto cierra su pata TP1 y la posición va en beneficio |
| Kill switch propio | Pérdida del día ≥ 3 %: cierra las posiciones del bot, y las que se abran después, hasta el día siguiente o hasta pulsar «reiniciar» en el panel |
| Vigila el latido del motor | Más de 10 min sin latido: por defecto solo avisa. Se puede configurar para proteger (stop a breakeven si hay beneficio) o cerrar |

Instalación (una vez, y cada vez que cambie `mql5/GuardianSenales.mq5`):

```powershell
.\mql5\instalar_guardian.ps1
```

Después, en MetaTrader:
1. *Navigator > Expert Advisors*, clic derecho y *Refresh*.
2. Arrastra **MT5Senales > GuardianSenales** a cualquier gráfico (por ejemplo, EURUSD H1).
3. En la pestaña *Common*, marca **Allow Algo Trading** y pulsa *OK*.
4. Enciende el botón **Algo Trading** de la barra superior. Con él encendido, el motor también puede enviar órdenes
   automáticas, pero solo si el auto-trading está activado y el par pasa su puerta.

Para comprobarlo, `/estado` en Telegram dice «EA Guardián activo». Si el EA lleva **más de 10 minutos caído**, el
motor te avisa por Telegram (y de nuevo cada 6 horas, hasta que vuelva). Un reinicio normal de MetaTrader no avisa.

Al reiniciarse MetaTrader, el EA no siempre se recarga solo. Después de adjuntarlo, guarda el perfil en
*File > Profiles > Save As…* para que se restaure.

**Que el PC no se duerma.** Mientras duerme, el bot no opera. En este PC el sueño y la hibernación enchufado están en
«nunca» (`powercfg /change standby-timeout-ac 0` y `hibernate-timeout-ac 0`). Si el vigilante detecta que el PC estuvo
suspendido, no reinicia el motor por el latido viejo: da dos minutos de margen y lo anota en `logs\vigilante.log`.

## Avisos en el móvil (Telegram)

El motor y el vigilante avisan por Telegram sin spam:
- cuando el bot **ya opera solo**, envía únicamente **entradas y cierres reales** (con deslizamiento), órdenes rechazadas y alertas críticas; solo si el auto-trading está apagado o en pausa envía señales ACTIVADAS operables en horario;
- el kill switch;
- si el motor falla repetidamente (≥ 3 reinicios en una hora o bloqueo del vigilante) o MetaTrader lleva más de 10 minutos desconectado;
- calendario de noticias caducado en horario operativo y reglas congeladas modificadas.

Además, cada día a las 8:00 envían un resumen con saldo, día, R de las últimas 24 h y de 7 días, y la prueba a futuro.

Cada sábado llega el informe de la prueba a futuro. Además, llega **una sola vez** un aviso cuando una estrategia
tiene muestra suficiente para decidir (85 operaciones el motor intradía y 30 H-B), con el veredicto de si pasa la
puerta. También avisa si alguna llega antes a t ≥ 2: es una señal temprana, para confirmar, no para actuar.

| Comando | Qué hace |
|---|---|
| `/estado` | Conexión, saldo, día, auto-trading, pausa y señales activadas |
| `/posiciones` | Posiciones abiertas |
| `/pausar` | El bot deja de abrir posiciones; las abiertas se siguen gestionando |
| `/reanudar` | Quita la pausa. No enciende el auto-trading si estaba apagado |

Desde Telegram **no se abren ni se cierran operaciones**. Solo responde a tu chat; los mensajes de otros chats se
ignoran y quedan en el log.

Configuración (una vez):
1. En Telegram, habla con **@BotFather**, envía `/newbot` y guarda el token que te da.
2. Copia `motor.env.example` a `motor.env` (si no lo tienes) y pega el token en `TELEGRAM_BOT_TOKEN=`.
3. Escribe cualquier mensaje a tu bot nuevo y ejecuta:

   ```powershell
   python alertas.py chat-id
   ```

   Copia la línea `TELEGRAM_CHAT_ID=...` que muestra en `motor.env`.
4. Comprueba que llega un mensaje con `python alertas.py prueba` y reinicia el motor con `.\servicio_motor.ps1 detener`
   y `.\servicio_motor.ps1 iniciar`.

El token es una contraseña: no lo compartas ni lo subas a git (`motor.env` está en `.gitignore`).

## Rutina diaria

1. **Antes de la sesión** (02:00–16:00 hora de Colombia, lunes a viernes): comprueba que la banda roja «MT5 desconectado» no aparece y que el filtro de entorno no dice «Sin calendario».
2. **Durante la sesión**: el radar ordena las señales por estado (activadas, en zona, preparando…). El score describe confluencia técnica, **no** predice resultado. Lo que manda es el estado del plan:

   | Estado | Significado |
   |---|---|
   | PREPARANDO | Hay setup; el precio aún no llega a la zona |
   | EN ZONA | El precio está en la zona; falta el gatillo en M5 |
   | ACTIVADA | Gatillo confirmado: el plan se puede ejecutar durante 2 velas M5 |
   | EXPIRADA / INVALIDADA | Ventana cerrada o nivel de invalidación roto |
   | DESCARTADA | El plan no cumple las reglas de riesgo (stop demasiado corto o largo, poco recorrido) |

3. **Si ejecutas a mano**: el botón «Ejecutar» pide confirmación cuando el par no tiene ventaja demostrada. El motor recalcula el lote y nunca lo sube.
4. **Al cerrar el día**: revisa el diario (R, MAE/MFE) y, una vez por semana, pulsa «Calcular» en la prueba a futuro.

## Paneles

| Panel | Para qué |
|---|---|
| Encabezado | Balance, equidad, flotante, margen libre, PnL del día frente al kill switch, interruptor de auto-trading y dirección del motor (engranaje) |
| Gráfico | Velas M1 a D1 con EMA 21/50/200 y los niveles del plan seleccionado |
| QuantBot Copilot | Desglose del score en cinco pilares, filtros de entorno y bitácora en vivo |
| Radar de señales | Un plan por símbolo, con zona, SL, TP1/TP2, lote al 1 %, dinero en riesgo y a ganar, coste en R, tendencia de 12 meses, lista de verificación con los bloqueos y resultado histórico del par |
| Posiciones | Abiertas en MT5; cierre individual o de todas las del bot |
| Backtest | 180 días con costes, por símbolo, con tramos y embudo de setups |
| Prueba a futuro | Motor y H-B medidos solo después de la congelación de reglas |
| Diario | Últimas 50 operaciones, expectativa en R y comparación con el backtest |

## Panel publicado (Vercel)

[mt5-signals.vercel.app](https://mt5-signals.vercel.app) permite entrar desde el celular o cualquier navegador creando una cuenta con correo y contraseña:

- **Bot**: lee la copia sincronizada en Neon (curva de equidad, radar de 5 activos, estrategias, posiciones y operaciones) aunque el PC esté apagado.
- **Mercado**: lee la vista de señales y, si estás en el mismo PC del motor, conecta con `127.0.0.1:8765` en modo solo lectura.
- **Usuarios**: visible únicamente para el administrador (`ADMIN_EMAIL`), permite agregar, bloquear o eliminar correos y elegir si el registro es abierto (lectores del Demo) o cerrado. Para operar manualmente, usa siempre el panel local (`localhost:5180`).

## Problemas frecuentes

| Lo que ves | Causa | Qué hacer |
|---|---|---|
| «No encuentro el motor en http://127.0.0.1:8765» | El motor no corre | Ejecuta `start_terminal.bat`; revisa la ventana «MT5 Senales - Motor» |
| «En … responde otra aplicación» | Otro programa ocupa el puerto | Cierra ese programa o apunta el engranaje a la dirección correcta |
| Banda roja «MT5 desconectado» | Terminal cerrado o sin sesión | Abre MetaTrader e inicia sesión; el motor se reconecta solo cada 5 s |
| «Sin calendario» en las señales | El feed de noticias no respondió (a veces limita con 429) | Espera: reintenta cada 5 min y guarda la última descarga en `news_cache.json` para no depender de cada arranque |
| «Solo lectura» en Vercel | Comportamiento por defecto | Opera desde `localhost:5180` |
| El backtest no corre | MT5 desconectado o ya hay un cálculo en curso | Conecta MT5 y espera a que termine el anterior |
| `start_terminal.bat` dice «Otro programa ocupa el puerto 8765» | Hay otro servicio en ese puerto | `netstat -ano \| findstr :8765` muestra el PID que lo ocupa |
