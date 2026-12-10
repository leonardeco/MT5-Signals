//+------------------------------------------------------------------+
//| GuardianSenales.mq5 - EA Guardian de MT5 Senales                  |
//|                                                                    |
//| SOLO PROTEGE: nunca abre operaciones. Solo toca posiciones con el  |
//| magic del bot (202605). Ver docs/adr/0001 y guardian.py, que tiene |
//| la misma logica en Python con sus tests.                           |
//|                                                                    |
//| 1. Breakeven de la pata TP2 cuando su pata TP1 ya cerro y la       |
//|    posicion va en beneficio (igual que el motor y el backtest).    |
//| 2. Kill switch diario propio: perdida >= 3 % del balance de inicio |
//|    del dia (hora local) -> cierra las posiciones del bot y cierra  |
//|    tambien las que el bot abra despues, hasta el dia siguiente o   |
//|    hasta que el motor pida el reinicio (/risk/reset).              |
//| 3. Latido del motor: si pasa InpHeartbeatMinutes sin latido, avisa |
//|    y, segun InpSinLatido, protege (stop a breakeven si hay         |
//|    beneficio) o cierra las posiciones del bot.                     |
//|                                                                    |
//| Archivos en la carpeta comun (Archivo > Abrir carpeta de datos     |
//| comun > Files): mt5senales_latido.txt (lo escribe el motor),       |
//| mt5senales_guardian.txt (estado de este EA) y                      |
//| mt5senales_guardian_reset.txt (peticion de reinicio del motor).    |
//+------------------------------------------------------------------+
#property copyright "MT5 Senales"
#property version   "1.00"
#property description "Guardian de MT5 Senales: solo protege, nunca abre operaciones."

#include <Trade\Trade.mqh>

enum ENUM_SIN_LATIDO
  {
   SIN_LATIDO_AVISAR   = 0, // Solo avisar
   SIN_LATIDO_PROTEGER = 1, // Stop a breakeven en las posiciones con beneficio
   SIN_LATIDO_CERRAR   = 2  // Cerrar las posiciones del bot
  };

input long            InpMagic            = 202605;              // Magic del bot (solo estas posiciones)
input double          InpMaxDailyLossPct  = 3.0;                 // Kill switch: perdida diaria maxima (%)
input bool            InpKillSwitch       = true;                // Activar kill switch propio
input bool            InpBreakeven        = true;                // Breakeven de la pata TP2 tras TP1
input int             InpSiblingWindowSec = 60;                  // Segundos entre las dos patas de un plan
input int             InpHeartbeatMinutes = 10;                  // Minutos sin latido del motor para actuar
input ENUM_SIN_LATIDO InpSinLatido        = SIN_LATIDO_AVISAR;   // Que hacer sin latido del motor

const string HB_FILE     = "mt5senales_latido.txt";
const string STATUS_FILE = "mt5senales_guardian.txt";
const string STATUS_TMP  = "mt5senales_guardian.tmp";
const string RESET_FILE  = "mt5senales_guardian_reset.txt";
const string TP1_SUFFIX  = " TP1";
const string TP2_SUFFIX  = " TP2";
const string GV_DAY      = "MT5S_GUARD_DAY";
const string GV_START    = "MT5S_GUARD_START";
const string GV_LOCK     = "MT5S_GUARD_LOCK";

CTrade   g_trade;
string   g_last_action = "arranque";
bool     g_stale       = false;
datetime g_last_log    = 0;
long     g_hb_age      = -1;

//+------------------------------------------------------------------+
int OnInit()
  {
   g_trade.SetExpertMagicNumber(InpMagic);
   g_trade.SetDeviationInPoints(30);
   g_trade.SetAsyncMode(false);
   EventSetTimer(1);
   PrintFormat("Guardian en marcha: magic %I64d, kill switch %s (%.1f%%), breakeven %s, sin latido=%s tras %d min",
               InpMagic, InpKillSwitch ? "si" : "no", InpMaxDailyLossPct, InpBreakeven ? "si" : "no",
               EnumToString(InpSinLatido), InpHeartbeatMinutes);
   Run();
   return(INIT_SUCCEEDED);
  }

void OnDeinit(const int reason)
  {
   EventKillTimer();
   SetAction(StringFormat("detenido (motivo %d)", reason));
   WriteStatus();
  }

void OnTimer() { Run(); }

void OnTradeTransaction(const MqlTradeTransaction &trans, const MqlTradeRequest &request, const MqlTradeResult &result)
  {
   if(trans.type == TRADE_TRANSACTION_DEAL_ADD)
      Run();  // un TP1 recien cerrado o una posicion nueva: reaccionar sin esperar al temporizador
  }

//+------------------------------------------------------------------+
void Run()
  {
   DailyState();
   if(InpKillSwitch)
      KillSwitch();
   if(InpBreakeven)
      Breakeven();
   Heartbeat();
   WriteStatus();
  }

void SetAction(const string text)
  {
   g_last_action = text;
   Print(text);
  }

//--- dia local AAAAMMDD, igual que el kill switch del motor (date.today())
long TodayKey()
  {
   MqlDateTime t;
   TimeToStruct(TimeLocal(), t);
   return (long)t.year * 10000 + t.mon * 100 + t.day;
  }

void DailyState()
  {
   long today = TodayKey();
   if(!GlobalVariableCheck(GV_DAY) || (long)GlobalVariableGet(GV_DAY) != today)
     {
      GlobalVariableSet(GV_DAY, (double)today);
      GlobalVariableSet(GV_START, AccountInfoDouble(ACCOUNT_BALANCE));
      GlobalVariableSet(GV_LOCK, 0);
      SetAction(StringFormat("nuevo dia %I64d: balance de inicio %.2f", today, AccountInfoDouble(ACCOUNT_BALANCE)));
     }
   //--- el motor pide quitar el kill switch (boton de reinicio del panel)
   if(FileIsExist(RESET_FILE, FILE_COMMON))
     {
      string stamp = ReadCommonText(RESET_FILE);
      if(StringToInteger(stamp) == today && GlobalVariableGet(GV_LOCK) != 0)
        {
         GlobalVariableSet(GV_LOCK, 0);
         GlobalVariableSet(GV_START, AccountInfoDouble(ACCOUNT_BALANCE));
         SetAction("kill switch reiniciado a peticion del motor");
        }
      FileDelete(RESET_FILE, FILE_COMMON);
     }
  }

//+------------------------------------------------------------------+
void KillSwitch()
  {
   double start  = GlobalVariableGet(GV_START);
   double equity = AccountInfoDouble(ACCOUNT_EQUITY);
   if(GlobalVariableGet(GV_LOCK) == 0 && start > 0 && (equity - start) / start * 100.0 <= -MathAbs(InpMaxDailyLossPct))
     {
      GlobalVariableSet(GV_LOCK, 1);
      SetAction(StringFormat("KILL SWITCH: equidad %.2f sobre inicio %.2f (%.2f%%). Se cierran las posiciones del bot.",
                             equity, start, (equity - start) / start * 100.0));
     }
   if(GlobalVariableGet(GV_LOCK) != 0)
      CloseBotPositions("kill switch del Guardian");  // tambien las que se abran mientras siga bloqueado
  }

void CloseBotPositions(const string reason)
  {
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0 || PositionGetInteger(POSITION_MAGIC) != InpMagic)
         continue;
      if(g_trade.PositionClose(ticket))
         SetAction(StringFormat("#%I64u cerrada: %s", ticket, reason));
      else
         LogThrottled(StringFormat("#%I64u no se pudo cerrar (%s): retcode %u", ticket, reason, g_trade.ResultRetcode()));
     }
  }

//+------------------------------------------------------------------+
bool EndsWith(const string text, const string suffix)
  {
   int n = StringLen(text), m = StringLen(suffix);
   return n >= m && StringSubstr(text, n - m) == suffix;
  }

bool InProfit(const long type, const double open, const double current)
  {
   return type == POSITION_TYPE_BUY ? current > open : current < open;
  }

bool AtOrBeyondBreakeven(const long type, const double open, const double sl)
  {
   return type == POSITION_TYPE_BUY ? sl >= open : (sl > 0 && sl <= open);
  }

//--- la pata TP1 del mismo plan sigue abierta: mismo magic, simbolo y sentido, "... TP1", abierta a <= N s
bool Tp1SiblingOpen(const ulong ticket, const string symbol, const long type, const datetime opened)
  {
   for(int j = PositionsTotal() - 1; j >= 0; j--)
     {
      ulong other = PositionGetTicket(j);
      if(other == 0 || other == ticket)
         continue;
      if(PositionGetInteger(POSITION_MAGIC) != InpMagic || PositionGetString(POSITION_SYMBOL) != symbol
         || PositionGetInteger(POSITION_TYPE) != type || !EndsWith(PositionGetString(POSITION_COMMENT), TP1_SUFFIX))
         continue;
      if(MathAbs((long)PositionGetInteger(POSITION_TIME) - (long)opened) <= InpSiblingWindowSec)
         return true;
     }
   return false;
  }

void MoveStopToBreakeven(const ulong ticket, const string why)
  {
   if(!PositionSelectByTicket(ticket))
      return;
   string symbol = PositionGetString(POSITION_SYMBOL);
   int digits = (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS);
   double be = NormalizeDouble(PositionGetDouble(POSITION_PRICE_OPEN), digits);
   if(g_trade.PositionModify(ticket, be, PositionGetDouble(POSITION_TP)))
      SetAction(StringFormat("#%I64u stop a breakeven %s (%s)", ticket, DoubleToString(be, digits), why));
   else
      LogThrottled(StringFormat("#%I64u breakeven pendiente (%s): retcode %u", ticket, why, g_trade.ResultRetcode()));
  }

void Breakeven()
  {
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0 || PositionGetInteger(POSITION_MAGIC) != InpMagic)
         continue;
      if(!EndsWith(PositionGetString(POSITION_COMMENT), TP2_SUFFIX))
         continue;
      string   symbol = PositionGetString(POSITION_SYMBOL);
      long     type   = PositionGetInteger(POSITION_TYPE);
      datetime opened = (datetime)PositionGetInteger(POSITION_TIME);
      double   open   = PositionGetDouble(POSITION_PRICE_OPEN);
      double   cur    = PositionGetDouble(POSITION_PRICE_CURRENT);
      double   sl     = PositionGetDouble(POSITION_SL);
      if(Tp1SiblingOpen(ticket, symbol, type, opened))
         continue;
      if(InProfit(type, open, cur) && !AtOrBeyondBreakeven(type, open, sl))
         MoveStopToBreakeven(ticket, "la pata TP1 ya cerro");
     }
  }

//+------------------------------------------------------------------+
string ReadCommonText(const string name)
  {
   int h = FileOpen(name, FILE_READ | FILE_TXT | FILE_ANSI | FILE_COMMON | FILE_SHARE_READ | FILE_SHARE_WRITE);
   if(h == INVALID_HANDLE)
      return "";
   string text = FileReadString(h);
   FileClose(h);
   return text;
  }

void Heartbeat()
  {
   if(!FileIsExist(HB_FILE, FILE_COMMON))
     {
      g_hb_age = -1;  // el motor nunca escribio en este PC: no se actua
      return;
     }
   long ts = StringToInteger(ReadCommonText(HB_FILE));
   if(ts <= 0)
      return;  // archivo a medio escribir: se ignora esta lectura
   g_hb_age = (long)TimeGMT() - ts;
   bool stale = g_hb_age > (long)InpHeartbeatMinutes * 60;
   if(stale && !g_stale)
      SetAction(StringFormat("SIN LATIDO del motor desde hace %I64d s (modo %s)", g_hb_age, EnumToString(InpSinLatido)));
   if(!stale && g_stale)
      SetAction("el motor vuelve a dar latido");
   g_stale = stale;
   if(!stale)
      return;
   if(InpSinLatido == SIN_LATIDO_CERRAR)
      CloseBotPositions("sin latido del motor");
   else if(InpSinLatido == SIN_LATIDO_PROTEGER)
     {
      for(int i = PositionsTotal() - 1; i >= 0; i--)
        {
         ulong ticket = PositionGetTicket(i);
         if(ticket == 0 || PositionGetInteger(POSITION_MAGIC) != InpMagic)
            continue;
         long type = PositionGetInteger(POSITION_TYPE);
         double open = PositionGetDouble(POSITION_PRICE_OPEN);
         if(InProfit(type, open, PositionGetDouble(POSITION_PRICE_CURRENT))
            && !AtOrBeyondBreakeven(type, open, PositionGetDouble(POSITION_SL)))
            MoveStopToBreakeven(ticket, "sin latido del motor");
        }
     }
  }

//--- estado para el motor: JSON de una linea, ASCII
void WriteStatus()
  {
   int h = FileOpen(STATUS_TMP, FILE_WRITE | FILE_TXT | FILE_ANSI | FILE_COMMON);
   if(h == INVALID_HANDLE)
      return;
   string action = g_last_action;
   StringReplace(action, "\"", "'");
   FileWriteString(h, StringFormat("{\"ts\": %I64d, \"lock\": %d, \"start\": %.2f, \"magic\": %I64d, \"latido_motor_s\": %I64d, \"ultima_accion\": \"%s\"}",
                                   (long)TimeGMT(), (int)GlobalVariableGet(GV_LOCK), GlobalVariableGet(GV_START),
                                   InpMagic, g_hb_age, action));
   FileClose(h);
   FileMove(STATUS_TMP, FILE_COMMON, STATUS_FILE, FILE_COMMON | FILE_REWRITE);
  }

void LogThrottled(const string text)
  {
   if(TimeCurrent() - g_last_log >= 60)
     {
      Print(text);
      g_last_log = TimeCurrent();
     }
  }
//+------------------------------------------------------------------+
