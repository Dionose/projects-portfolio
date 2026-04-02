//+------------------------------------------------------------------+
//|                                       FibRetracement_9Pairs.mq5  |
//|                                         MOTION Signal Engine EA   |
//|                                                                    |
//|  Single EA instance trades all 9 pairs simultaneously.            |
//|  Attach to any chart (e.g. EURUSD H1). Symbol/TF of host         |
//|  chart doesn't matter — EA runs on all 9 pairs at the TF set      |
//|  in the input below.                                               |
//|                                                                    |
//|  Pairs: AUDUSD, EURCAD, EURJPY, EURNZD, EURAUD,                  |
//|         CADCHF (inverted), CADJPY, CHFJPY                         |
//|                                                                    |
//|  Logic per pair (mirrors Python signal engine):                    |
//|  - Pivot N detection                                               |
//|  - Swing high/low within lookback window                           |
//|  - 61.8% entry, full swing SL, full swing TP                       |
//|  - Invalidation if price breaks structure > 0.5%                   |
//|  - Played-out detection: entry touched → SL/TP hit → skip          |
//|  - One trade per swing. No new order while position open.          |
//|  - Swing shift → cancel pending, place new one                     |
//|                                                                    |
//|  JOURNAL LOGGING (v2.10)                                           |
//|  All log lines are prefixed [MOTION] — filter by this in the      |
//|  MT5 Journal tab to see only Motion activity.                      |
//|  Every decision point is logged: symbol validation, scan result,  |
//|  skip reasons, order placement, fills, cancels, trade closes.     |
//+------------------------------------------------------------------+
#property copyright "MOTION"
#property version   "2.11"
#property strict

//── Inputs ────────────────────────────────────────────────────────────
input ENUM_TIMEFRAMES TradeTimeframe = PERIOD_H1;
input int    PivotN        = 3;
input int    SwingWindow   = 200;
input double MinSwingPct   = 0.003;
input double FibLevel      = 0.618;
input double InvalidBuffer = 0.005;
input double RiskUSD       = 0.0;       // SET THIS BEFORE RUNNING
input string SymbolSuffix  = "";
input string SymbolPrefix  = "";
input int    MagicNumber   = 20260101;
input string TradeComment  = "MOTION_FIB";
input bool   DrawObjects   = true;
input bool   PlaceOrders   = true;
input string InvertPairs   = "CADCHF";

//── Pair slots ────────────────────────────────────────────────────────
input string Pair_01 = "AUDUSD";
input string Pair_02 = "EURCAD";
input string Pair_03 = "EURJPY";
input string Pair_04 = "EURNZD";
input string Pair_05 = "EURAUD";
input string Pair_06 = "CADCHF";
input string Pair_07 = "CADJPY";
input string Pair_08 = "CHFJPY";
input string Pair_09 = "";
input string Pair_10 = "";
input string Pair_11 = "";
input string Pair_12 = "";
input string Pair_13 = "";
input string Pair_14 = "";
input string Pair_15 = "";
input string Pair_16 = "";
input string Pair_17 = "";
input string Pair_18 = "";
input string Pair_19 = "";
input string Pair_20 = "";
input string Pair_21 = "";
input string Pair_22 = "";
input string Pair_23 = "";
input string Pair_24 = "";
input string Pair_25 = "";
input string Pair_26 = "";
input string Pair_27 = "";
input string Pair_28 = "";
input string Pair_29 = "";
input string Pair_30 = "";
input string Pair_31 = "";
input string Pair_32 = "";
input string Pair_33 = "";
input string Pair_34 = "";
input string Pair_35 = "";
input string Pair_36 = "";
input string Pair_37 = "";
input string Pair_38 = "";
input string Pair_39 = "";
input string Pair_40 = "";
input string Pair_41 = "";
input string Pair_42 = "";
input string Pair_43 = "";
input string Pair_44 = "";
input string Pair_45 = "";
input string Pair_46 = "";
input string Pair_47 = "";
input string Pair_48 = "";
input string Pair_49 = "";
input string Pair_50 = "";
input string Pair_51 = "";
input string Pair_52 = "";
input string Pair_53 = "";
input string Pair_54 = "";
input string Pair_55 = "";
input string Pair_56 = "";
input string Pair_57 = "";
input string Pair_58 = "";
input string Pair_59 = "";
input string Pair_60 = "";
input string Pair_61 = "";
input string Pair_62 = "";
input string Pair_63 = "";
input string Pair_64 = "";
input string Pair_65 = "";
input string Pair_66 = "";
input string Pair_67 = "";
input string Pair_68 = "";
input string Pair_69 = "";
input string Pair_70 = "";

input color  EntryColor   = clrGold;
input color  SLColor      = clrTomato;
input color  TPColor      = clrMediumSeaGreen;
input color  SwingHiColor = clrOrange;
input color  SwingLoColor = clrDodgerBlue;

//+------------------------------------------------------------------+
//| LOG — every journal line starts with [MOTION]                    |
//| Filter the MT5 Journal tab by typing "MOTION" in the search box  |
//+------------------------------------------------------------------+
void LOG(string sym, string msg)
{
   if(StringLen(sym) > 0)
      Print("[MOTION] ", sym, " | ", msg);
   else
      Print("[MOTION] ", msg);
}

//── IsInverted ────────────────────────────────────────────────────────
bool IsInverted(string sym)
{
   string list = InvertPairs;
   StringTrimLeft(list); StringTrimRight(list);
   if(StringLen(list) == 0) return false;
   string parts[];
   int n = StringSplit(list, ',', parts);
   for(int i = 0; i < n; i++)
   {
      string p = parts[i]; StringTrimLeft(p); StringTrimRight(p); StringToUpper(p);
      string s = sym; StringToUpper(s);
      if(p == s) return true;
   }
   return false;
}

//── Broker symbol helpers ─────────────────────────────────────────────
string BrokerSymbol(string cleanSym) { return SymbolPrefix + cleanSym + SymbolSuffix; }

string CleanSymbol(string brokerSym)
{
   string s = brokerSym;
   if(StringLen(SymbolPrefix)>0 && StringFind(s,SymbolPrefix)==0)
      s = StringSubstr(s, StringLen(SymbolPrefix));
   int sufPos = StringFind(s, SymbolSuffix);
   if(StringLen(SymbolSuffix)>0 && sufPos>=0)
      s = StringSubstr(s, 0, sufPos);
   return s;
}

//── Per-pair state ────────────────────────────────────────────────────
struct PairState
{
   string sym;
   bool   hasSetup, orderPlaced;
   long   ticket;
   string swingKey, swingType;
   double swingHi, swingLo, entry, sl, tp;
};

//── Globals ───────────────────────────────────────────────────────────
#define MAX_PAIRS 70
int       g_numPairs   = 0;
PairState g_pairs[MAX_PAIRS];
int       g_totalWins  = 0, g_totalLosses = 0, g_totalOrders = 0;
int       g_pairWins[MAX_PAIRS], g_pairLosses[MAX_PAIRS];
double    g_pairNetPnL[MAX_PAIRS];
double    g_dailyPnL = 0.0, g_peakBalance = 0.0;

//+------------------------------------------------------------------+
//| OnInit                                                           |
//+------------------------------------------------------------------+
int OnInit()
{
   if(RiskUSD <= 0)
   {
      Alert("MOTION: RiskUSD is 0. Set your dollar risk per trade before running.");
      LOG("", "STARTUP FAILED — RiskUSD=0. Please set a dollar risk per trade in the inputs.");
      return INIT_FAILED;
   }

   string rawSlots[MAX_PAIRS] = {
      Pair_01,Pair_02,Pair_03,Pair_04,Pair_05,Pair_06,Pair_07,Pair_08,Pair_09,Pair_10,
      Pair_11,Pair_12,Pair_13,Pair_14,Pair_15,Pair_16,Pair_17,Pair_18,Pair_19,Pair_20,
      Pair_21,Pair_22,Pair_23,Pair_24,Pair_25,Pair_26,Pair_27,Pair_28,Pair_29,Pair_30,
      Pair_31,Pair_32,Pair_33,Pair_34,Pair_35,Pair_36,Pair_37,Pair_38,Pair_39,Pair_40,
      Pair_41,Pair_42,Pair_43,Pair_44,Pair_45,Pair_46,Pair_47,Pair_48,Pair_49,Pair_50,
      Pair_51,Pair_52,Pair_53,Pair_54,Pair_55,Pair_56,Pair_57,Pair_58,Pair_59,Pair_60,
      Pair_61,Pair_62,Pair_63,Pair_64,Pair_65,Pair_66,Pair_67,Pair_68,Pair_69,Pair_70
   };

   LOG("","━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
   LOG("","MOTION FibRetracement EA  v2.10  — INITIALISING");
   LOG("","━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
   LOG("","Settings | TF:"+EnumToString(TradeTimeframe)+
       "  PivotN:"+IntegerToString(PivotN)+
       "  Window:"+IntegerToString(SwingWindow)+
       "  Fib:"+DoubleToString(FibLevel,3)+
       "  InvalidBuffer:"+DoubleToString(InvalidBuffer*100,1)+"%"+
       "  Risk:$"+DoubleToString(RiskUSD,0)+"/trade");
   LOG("","Inverted pairs: "+(StringLen(InvertPairs)>0?InvertPairs:"none"));
   if(StringLen(SymbolPrefix)>0||StringLen(SymbolSuffix)>0)
      LOG("","Broker symbol format: "+SymbolPrefix+"SYMBOL"+SymbolSuffix);

   LOG("","Checking symbols with broker...");
   g_numPairs = 0;
   int skipped = 0;

   for(int s = 0; s < MAX_PAIRS; s++)
   {
      string sym = rawSlots[s];
      StringTrimLeft(sym); StringTrimRight(sym);
      if(StringLen(sym)==0) continue;

      string bSym = BrokerSymbol(sym);

      if(!SymbolSelect(bSym, true))
      {
         LOG(bSym, "✗ NOT FOUND on broker — skipping this pair. "
             "Check the symbol name, any suffix/prefix settings, "
             "or your broker's symbol list.");
         skipped++;
         continue;
      }

      double bid = SymbolInfoDouble(bSym, SYMBOL_BID);
      if(bid <= 0)
         LOG(bSym, "⚠ Added to Market Watch but no price data yet. "
             "Will still attempt to trade — check back after 1 candle.");
      else
         LOG(bSym, "✓ OK | Bid:"+DoubleToString(bid,(int)SymbolInfoInteger(bSym,SYMBOL_DIGITS))+
             (IsInverted(sym)||IsInverted(bSym)?"  [INVERTED — direction will be flipped]":""));

      g_pairs[g_numPairs].sym        = bSym;
      g_pairs[g_numPairs].hasSetup   = false;
      g_pairs[g_numPairs].orderPlaced= false;
      g_pairs[g_numPairs].ticket     = -1;
      g_pairs[g_numPairs].swingKey   = "";
      g_pairs[g_numPairs].swingType  = "";
      g_pairs[g_numPairs].swingHi    = 0;
      g_pairs[g_numPairs].swingLo    = 0;
      g_pairs[g_numPairs].entry      = 0;
      g_pairs[g_numPairs].sl         = 0;
      g_pairs[g_numPairs].tp         = 0;
      g_pairWins[g_numPairs]         = 0;
      g_pairLosses[g_numPairs]       = 0;
      g_pairNetPnL[g_numPairs]       = 0.0;
      g_numPairs++;
   }

   if(g_numPairs==0)
   {
      Alert("MOTION: No valid pairs found. Check Pair_01..Pair_70 inputs.");
      LOG("","STARTUP FAILED — no valid pairs loaded.");
      return INIT_FAILED;
   }

   LOG("",IntegerToString(g_numPairs)+" pair(s) loaded"+
       (skipped>0?", "+IntegerToString(skipped)+" skipped (not on this broker)":"")+
       " | Waiting for next H1 candle to begin scanning...");
   LOG("","━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");

   g_totalWins=0; g_totalLosses=0; g_totalOrders=0;
   g_dailyPnL=0.0;
   g_peakBalance=AccountInfoDouble(ACCOUNT_BALANCE);

   EventSetTimer(60);
   return INIT_SUCCEEDED;
}

//+------------------------------------------------------------------+
//| OnDeinit                                                         |
//+------------------------------------------------------------------+
void OnDeinit(const int reason)
{
   EventKillTimer();
   for(int i=ObjectsTotal(0)-1;i>=0;i--)
   { string n=ObjectName(0,i); if(StringFind(n,"HUD_")==0) ObjectDelete(0,n); }
   DeleteAllObjects();
   LOG("","━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
   LOG("","MOTION EA STOPPED | Wins:"+IntegerToString(g_totalWins)+
       "  Losses:"+IntegerToString(g_totalLosses)+
       "  Total orders placed:"+IntegerToString(g_totalOrders));
   LOG("","━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
}

//+------------------------------------------------------------------+
//| OnTick                                                           |
//+------------------------------------------------------------------+
void OnTick()
{
   for(int i=0;i<g_numPairs;i++) ProcessPair(i);
}

//+------------------------------------------------------------------+
//| ProcessPair — gate on new H1 bar                                 |
//+------------------------------------------------------------------+
void ProcessPair(int idx)
{
   static datetime lastBar[MAX_PAIRS];
   datetime curBar = iTime(g_pairs[idx].sym, TradeTimeframe, 0);
   if(curBar==lastBar[idx]) return;
   lastBar[idx]=curBar;
   LOG(g_pairs[idx].sym,"── New H1 candle | Scanning for setup...");
   ScanPair(idx);
}

//+------------------------------------------------------------------+
//| ScanPair — full logic, fully logged                              |
//+------------------------------------------------------------------+
void ScanPair(int idx)
{
   string sym    = g_pairs[idx].sym;
   int    digits = (int)SymbolInfoInteger(sym,SYMBOL_DIGITS);
   int    bars   = iBars(sym,TradeTimeframe);

   if(bars < SwingWindow+10)
   {
      LOG(sym,"SKIP — not enough bars ("+IntegerToString(bars)+
          " available, need "+IntegerToString(SwingWindow+10)+")");
      return;
   }

   double cur = iClose(sym,TradeTimeframe,1);

   int hiIdx[],loIdx[]; double hiPrice[],loPrice[];
   GetPivots(sym,hiIdx,hiPrice,loIdx,loPrice,SwingWindow,PivotN);

   if(ArraySize(hiIdx)==0||ArraySize(loIdx)==0)
   {
      LOG(sym,"SKIP — no pivot structures found in last "+IntegerToString(SwingWindow)+" candles");
      return;
   }

   LOG(sym,"Pivots: "+IntegerToString(ArraySize(hiIdx))+" highs / "+
       IntegerToString(ArraySize(loIdx))+" lows | Price: "+DoubleToString(cur,digits));

   bool   foundSwing=false;
   string newType="",newKey="";
   double newHi=0,newLo=0,newEntry=0,newSL=0,newTP=0;

   //── BULL candidates ───────────────────────────────────────────
   for(int hi=0;hi<ArraySize(hiIdx);hi++)
   {
      double shP=hiPrice[hi]; int shB=hiIdx[hi];
      double slP=DBL_MAX;    int slB=-1;
      for(int li=0;li<ArraySize(loIdx);li++)
         if(loIdx[li]>shB&&loPrice[li]<slP){slP=loPrice[li];slB=loIdx[li];}
      if(slB<0) continue;

      double pct=(shP-slP)/slP;
      if(pct<MinSwingPct)
      {
         LOG(sym,"  Bull H:"+DoubleToString(shP,digits)+" L:"+DoubleToString(slP,digits)+
             " — skip: swing too small ("+DoubleToString(pct*100,2)+"%)");
         continue;
      }
      if(cur<slP*(1.0-InvalidBuffer))
      {
         LOG(sym,"  Bull H:"+DoubleToString(shP,digits)+" L:"+DoubleToString(slP,digits)+
             " — skip: price broke below swing low (invalidated)"+
             " | price:"+DoubleToString(cur,digits)+
             " floor:"+DoubleToString(slP*(1.0-InvalidBuffer),digits));
         continue;
      }
      if(cur>shP*(1.0+InvalidBuffer))
      {
         LOG(sym,"  Bull H:"+DoubleToString(shP,digits)+" L:"+DoubleToString(slP,digits)+
             " — skip: price broke above swing high (invalidated)"+
             " | price:"+DoubleToString(cur,digits)+
             " ceiling:"+DoubleToString(shP*(1.0+InvalidBuffer),digits));
         continue;
      }

      double rng=shP-slP;
      double entry=shP-FibLevel*rng, sl=slP, tp=shP;

      if(SetupPlayedOut(sym,shB,slB,entry,sl,tp,true))
      {
         LOG(sym,"  Bull H:"+DoubleToString(shP,digits)+" L:"+DoubleToString(slP,digits)+
             " Entry:"+DoubleToString(entry,digits)+
             " — skip: already played out (entry touched + SL/TP already hit on this swing)");
         continue;
      }

      newType="bull"; newHi=shP; newLo=slP; newEntry=entry; newSL=sl; newTP=tp;
      foundSwing=true;
      LOG(sym,"  ✓ BULL setup | H:"+DoubleToString(shP,digits)+
          "  L:"+DoubleToString(slP,digits)+
          "  Entry(61.8%):"+DoubleToString(entry,digits)+
          "  SL:"+DoubleToString(sl,digits)+
          "  TP:"+DoubleToString(tp,digits));
      break;
   }

   //── BEAR candidates ───────────────────────────────────────────
   if(!foundSwing)
   {
      for(int li=0;li<ArraySize(loIdx);li++)
      {
         double slP=loPrice[li]; int slB=loIdx[li];
         double shP=-DBL_MAX;   int shB=-1;
         for(int hi=0;hi<ArraySize(hiIdx);hi++)
            if(hiIdx[hi]>slB&&hiPrice[hi]>shP){shP=hiPrice[hi];shB=hiIdx[hi];}
         if(shB<0) continue;

         double pct=(shP-slP)/shP;
         if(pct<MinSwingPct)
         {
            LOG(sym,"  Bear H:"+DoubleToString(shP,digits)+" L:"+DoubleToString(slP,digits)+
                " — skip: swing too small ("+DoubleToString(pct*100,2)+"%)");
            continue;
         }
         if(cur>shP*(1.0+InvalidBuffer))
         {
            LOG(sym,"  Bear H:"+DoubleToString(shP,digits)+" L:"+DoubleToString(slP,digits)+
                " — skip: price broke above swing high (invalidated)"+
                " | price:"+DoubleToString(cur,digits));
            continue;
         }
         if(cur<slP*(1.0-InvalidBuffer))
         {
            LOG(sym,"  Bear H:"+DoubleToString(shP,digits)+" L:"+DoubleToString(slP,digits)+
                " — skip: price broke below swing low (invalidated)"+
                " | price:"+DoubleToString(cur,digits));
            continue;
         }

         double rng=shP-slP;
         double entry=slP+FibLevel*rng, sl=shP, tp=slP;

         if(SetupPlayedOut(sym,shB,slB,entry,sl,tp,false))
         {
            LOG(sym,"  Bear H:"+DoubleToString(shP,digits)+" L:"+DoubleToString(slP,digits)+
                " Entry:"+DoubleToString(entry,digits)+
                " — skip: already played out");
            continue;
         }

         newType="bear"; newHi=shP; newLo=slP; newEntry=entry; newSL=sl; newTP=tp;
         foundSwing=true;
         LOG(sym,"  ✓ BEAR setup | H:"+DoubleToString(shP,digits)+
             "  L:"+DoubleToString(slP,digits)+
             "  Entry(61.8%):"+DoubleToString(entry,digits)+
             "  SL:"+DoubleToString(sl,digits)+
             "  TP:"+DoubleToString(tp,digits));
         break;
      }
   }

   //── No setup ──────────────────────────────────────────────────
   if(!foundSwing)
   {
      if(g_pairs[idx].hasSetup)
      {
         LOG(sym,"No valid setup this candle — clearing previous setup and cancelling pending order");
         CancelOrder(idx);
         DeletePairObjects(sym);
         g_pairs[idx].hasSetup=false; g_pairs[idx].orderPlaced=false; g_pairs[idx].swingKey="";
      }
      else
         LOG(sym,"No valid setup — watching");
      return;
   }

   //── Inversion ─────────────────────────────────────────────────
   if(IsInverted(sym)||IsInverted(CleanSymbol(sym)))
   {
      string orig=newType;
      if(newType=="bull"){newType="bear"; double t=newSL;newSL=newTP;newTP=t;}
      else               {newType="bull"; double t=newSL;newSL=newTP;newTP=t;}
      LOG(sym,"Inversion applied — "+StringToUpper(orig)+" flipped to "+StringToUpper(newType));
   }

   newKey=newType+"_"+
          DoubleToString(NormalizeDouble(newHi,digits),3)+"_"+
          DoubleToString(NormalizeDouble(newLo,digits),3);

   //── Swing changed / new setup ─────────────────────────────────
   if(newKey!=g_pairs[idx].swingKey)
   {
      if(HasOpenPosition(sym))
      {
         LOG(sym,"Swing updated but position is LIVE — keeping position, updating swing key");
         g_pairs[idx].swingKey=newKey;
         return;
      }
      if(g_pairs[idx].orderPlaced)
      {
         LOG(sym,"Swing shifted — cancelling old order and placing new one");
         CancelOrder(idx);
      }
      else
         LOG(sym,"New setup — preparing order");

      g_pairs[idx].swingType=newType; g_pairs[idx].swingHi=newHi; g_pairs[idx].swingLo=newLo;
      g_pairs[idx].entry=newEntry;    g_pairs[idx].sl=newSL;       g_pairs[idx].tp=newTP;
      g_pairs[idx].swingKey=newKey;   g_pairs[idx].hasSetup=true;  g_pairs[idx].orderPlaced=false;

      if(DrawObjects&&sym==Symbol()) DrawFibLevels(idx);
      if(PlaceOrders) PlaceOrder(idx);
      else LOG(sym,"PlaceOrders=false — setup ready but no order placed (dry-run mode)");
   }
   else
   {
      //── Same swing ────────────────────────────────────────────
      if(g_pairs[idx].orderPlaced&&!OrderExists(g_pairs[idx].ticket))
      {
         if(HasOpenPosition(sym))
            LOG(sym,"Limit order filled — position is LIVE. MT5 managing SL/TP.");
         else
         {
            LOG(sym,"Order #"+IntegerToString(g_pairs[idx].ticket)+" is gone with no open position. "
                "Likely cancelled manually. Resetting — will re-place on next candle if setup still valid.");
            g_pairs[idx].orderPlaced=false; g_pairs[idx].swingKey="";
         }
      }
      else if(g_pairs[idx].orderPlaced)
         LOG(sym,"Same swing — pending order #"+IntegerToString(g_pairs[idx].ticket)+" still active");
      else if(HasOpenPosition(sym))
         LOG(sym,"Same swing — position LIVE");
   }
}

//+------------------------------------------------------------------+
//| SetupPlayedOut                                                   |
//+------------------------------------------------------------------+
bool SetupPlayedOut(string sym,int shBar,int slBar,
                    double entry,double sl,double tp,bool isBull)
{
   int  startBar=MathMin(shBar,slBar);
   bool touched=false;
   for(int b=startBar-1;b>=1;b--)
   {
      double hi=iHigh(sym,TradeTimeframe,b);
      double lo=iLow(sym, TradeTimeframe,b);
      if(!touched)
      {
         if( isBull&&lo<=entry*1.001) touched=true;
         if(!isBull&&hi>=entry*0.999) touched=true;
      }
      else
      {
         if( isBull&&(lo<=sl||hi>=tp)) return true;
         if(!isBull&&(hi>=sl||lo<=tp)) return true;
      }
   }
   return false;
}

//+------------------------------------------------------------------+
//| GetPivots                                                        |
//+------------------------------------------------------------------+
void GetPivots(string sym,int &hiIdx[],double &hiPrice[],
               int &loIdx[],double &loPrice[],int window,int n)
{
   ArrayResize(hiIdx,0);ArrayResize(hiPrice,0);
   ArrayResize(loIdx,0);ArrayResize(loPrice,0);
   for(int i=n+1;i<=window-n;i++)
   {
      bool isHi=true,isLo=true;
      double mh=iHigh(sym,TradeTimeframe,i);
      double ml=iLow(sym, TradeTimeframe,i);
      for(int j=1;j<=n;j++)
      {
         if(iHigh(sym,TradeTimeframe,i-j)>=mh)isHi=false;
         if(iHigh(sym,TradeTimeframe,i+j)>=mh)isHi=false;
         if(iLow(sym, TradeTimeframe,i-j)<=ml)isLo=false;
         if(iLow(sym, TradeTimeframe,i+j)<=ml)isLo=false;
      }
      if(isHi){int s=ArraySize(hiIdx);ArrayResize(hiIdx,s+1);ArrayResize(hiPrice,s+1);hiIdx[s]=i;hiPrice[s]=mh;}
      if(isLo){int s=ArraySize(loIdx);ArrayResize(loIdx,s+1);ArrayResize(loPrice,s+1);loIdx[s]=i;loPrice[s]=ml;}
   }
}

//+------------------------------------------------------------------+
//| CalcLotSize                                                      |
//| Retries up to 3 times if tick data not yet loaded for symbol.   |
//| Returns -1 if data never loads — caller must skip the order.    |
//+------------------------------------------------------------------+
double CalcLotSize(string sym,double entry,double sl)
{
   double dist=MathAbs(entry-sl);
   if(dist==0)
   {
      LOG(sym,"CalcLotSize: entry==sl, distance is 0 — cannot size lot");
      return -1;
   }

   double tickVal=0, tickSz=0;

   // Retry up to 3 times — tick data sometimes not loaded on first request
   for(int attempt=1; attempt<=3; attempt++)
   {
      tickVal = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE);
      tickSz  = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_SIZE);

      if(tickVal > 0 && tickSz > 0) break;

      LOG(sym,"CalcLotSize: tick data not ready (attempt "+IntegerToString(attempt)+
          "/3) | tickVal:"+DoubleToString(tickVal,8)+
          " tickSz:"+DoubleToString(tickSz,8)+
          " — refreshing symbol info...");

      // Force a refresh of the symbol's contract spec
      SymbolSelect(sym, false);
      SymbolSelect(sym, true);
      Sleep(200); // wait 200ms for data to populate
   }

   if(tickVal <= 0 || tickSz <= 0)
   {
      LOG(sym,"CalcLotSize: FAILED — tick value or tick size still 0 after 3 attempts. "
          "Order will NOT be placed to avoid 0.01 minimum lot. "
          "Will retry on next H1 candle when data should be fully loaded.");
      return -1;
   }

   double valPLot=(dist/tickSz)*tickVal;
   if(valPLot<=0)
   {
      LOG(sym,"CalcLotSize: FAILED — value per lot calculated as 0. "
          "tickVal:"+DoubleToString(tickVal,8)+
          " tickSz:"+DoubleToString(tickSz,8)+
          " dist:"+DoubleToString(dist,8));
      return -1;
   }

   double step=SymbolInfoDouble(sym,SYMBOL_VOLUME_STEP);
   double minL=SymbolInfoDouble(sym,SYMBOL_VOLUME_MIN);
   double maxL=SymbolInfoDouble(sym,SYMBOL_VOLUME_MAX);
   double lot =MathFloor((RiskUSD/valPLot)/step)*step;
   lot = MathMax(minL, MathMin(maxL, lot));

   LOG(sym,"CalcLotSize: $"+DoubleToString(RiskUSD,0)+
       " risk | dist:"+DoubleToString(dist,5)+
       " tickVal:"+DoubleToString(tickVal,5)+
       " tickSz:"+DoubleToString(tickSz,5)+
       " → "+DoubleToString(lot,2)+" lots");

   return lot;
}

//+------------------------------------------------------------------+
//| PlaceOrder                                                       |
//+------------------------------------------------------------------+
void PlaceOrder(int idx)
{
   if(!PlaceOrders) return;
   string sym=g_pairs[idx].sym;

   if(HasOpenPosition(sym)){LOG(sym,"Order NOT placed — position already open");return;}
   if(HasPendingOrder(sym)){LOG(sym,"Order NOT placed — pending order already exists");return;}

   bool   isBull=(g_pairs[idx].swingType=="bull");
   int    digits=(int)SymbolInfoInteger(sym,SYMBOL_DIGITS);
   double entry=NormalizeDouble(g_pairs[idx].entry,digits);
   double sl   =NormalizeDouble(g_pairs[idx].sl,   digits);
   double tp   =NormalizeDouble(g_pairs[idx].tp,   digits);
   double lot  =CalcLotSize(sym,entry,sl);
   double ask  =SymbolInfoDouble(sym,SYMBOL_ASK);
   double bid  =SymbolInfoDouble(sym,SYMBOL_BID);

   if(lot < 0)
   {
      LOG(sym,"Order NOT placed — lot size calculation failed (tick data not ready). "
          "Setup is saved and will retry on next H1 candle.");
      return;
   }

   if(isBull&&entry>=ask)
   {
      LOG(sym,"Order NOT placed — BUY LIMIT entry "+DoubleToString(entry,digits)+
          " >= current Ask "+DoubleToString(ask,digits)+
          ". Price already through zone. Will retry next candle.");
      return;
   }
   if(!isBull&&entry<=bid)
   {
      LOG(sym,"Order NOT placed — SELL LIMIT entry "+DoubleToString(entry,digits)+
          " <= current Bid "+DoubleToString(bid,digits)+
          ". Price already through zone. Will retry next candle.");
      return;
   }

   LOG(sym,"Sending "+(isBull?"BUY LIMIT":"SELL LIMIT")+
       " | Entry:"+DoubleToString(entry,digits)+
       "  SL:"+DoubleToString(sl,digits)+
       "  TP:"+DoubleToString(tp,digits)+
       "  Lots:"+DoubleToString(lot,2)+
       "  Risk:$"+DoubleToString(RiskUSD,0));

   MqlTradeRequest req={}; MqlTradeResult res={};
   req.action      =TRADE_ACTION_PENDING;
   req.symbol      =sym;
   req.volume      =lot;
   req.type        =isBull?ORDER_TYPE_BUY_LIMIT:ORDER_TYPE_SELL_LIMIT;
   req.price       =entry;
   req.sl          =sl;
   req.tp          =tp;
   req.magic       =MagicNumber;
   req.comment     =TradeComment+"_"+sym;
   req.type_time   =ORDER_TIME_GTC;
   req.type_filling=ORDER_FILLING_IOC;

   if(OrderSend(req,res))
   {
      g_pairs[idx].ticket=     (long)res.order;
      g_pairs[idx].orderPlaced=true;
      g_totalOrders++;
      LOG(sym,"✓ ORDER PLACED | #"+IntegerToString(g_pairs[idx].ticket)+
          "  "+(isBull?"BUY LIMIT":"SELL LIMIT")+
          "  @ "+DoubleToString(entry,digits)+
          "  SL:"+DoubleToString(sl,digits)+
          "  TP:"+DoubleToString(tp,digits)+
          "  "+DoubleToString(lot,2)+" lots");
   }
   else
      LOG(sym,"✗ ORDER FAILED | "+res.comment+
          "  Code:"+IntegerToString(res.retcode)+
          "  (Entry:"+DoubleToString(entry,digits)+
          " Ask:"+DoubleToString(ask,digits)+
          " Bid:"+DoubleToString(bid,digits)+
          " Lots:"+DoubleToString(lot,2)+")");
}

//+------------------------------------------------------------------+
//| CancelOrder                                                      |
//+------------------------------------------------------------------+
void CancelOrder(int idx)
{
   if(g_pairs[idx].ticket<=0){g_pairs[idx].orderPlaced=false;return;}
   if(!OrderExists(g_pairs[idx].ticket))
   {
      LOG(g_pairs[idx].sym,"Cancel: order #"+IntegerToString(g_pairs[idx].ticket)+" already gone");
      g_pairs[idx].ticket=-1; g_pairs[idx].orderPlaced=false; return;
   }
   MqlTradeRequest req={}; MqlTradeResult res={};
   req.action=TRADE_ACTION_REMOVE; req.order=(ulong)g_pairs[idx].ticket;
   if(OrderSend(req,res))
      LOG(g_pairs[idx].sym,"✓ Cancelled order #"+IntegerToString(g_pairs[idx].ticket));
   else
      LOG(g_pairs[idx].sym,"✗ Cancel FAILED #"+IntegerToString(g_pairs[idx].ticket)+
          " | "+res.comment+" Code:"+IntegerToString(res.retcode));
   g_pairs[idx].ticket=-1; g_pairs[idx].orderPlaced=false;
}

//── Position/order helpers ────────────────────────────────────────────
bool HasOpenPosition(string sym)
{
   for(int i=0;i<PositionsTotal();i++)
   {
      ulong t=PositionGetTicket(i);
      if(!PositionSelectByTicket(t)) continue;
      if(PositionGetString(POSITION_SYMBOL)==sym&&
         PositionGetInteger(POSITION_MAGIC)==MagicNumber) return true;
   }
   return false;
}
bool HasPendingOrder(string sym)
{
   for(int i=0;i<OrdersTotal();i++)
   {
      ulong t=OrderGetTicket(i);
      if(!OrderSelect(t)) continue;
      if(OrderGetString(ORDER_SYMBOL)==sym&&
         OrderGetInteger(ORDER_MAGIC)==MagicNumber) return true;
   }
   return false;
}
bool OrderExists(long ticket)
{
   for(int i=0;i<OrdersTotal();i++)
      if(OrderGetTicket(i)==ticket) return true;
   return false;
}
bool PositionExistsFromTicket(long ticket)
{
   for(int i=0;i<PositionsTotal();i++)
   {
      ulong t=PositionGetTicket(i);
      if(PositionSelectByTicket(t))
         if(PositionGetInteger(POSITION_IDENTIFIER)==ticket) return true;
   }
   return false;
}

//+------------------------------------------------------------------+
//| DrawFibLevels                                                    |
//+------------------------------------------------------------------+
void DrawFibLevels(int idx)
{
   string sym=g_pairs[idx].sym; DeletePairObjects(sym);
   string pfx="MOTION_"+sym+"_";
   DrawHLine(pfx+"ENTRY",g_pairs[idx].entry,EntryColor, STYLE_SOLID,2,
             "61.8% ENTRY "+DoubleToString(g_pairs[idx].entry,_Digits));
   DrawHLine(pfx+"SL",   g_pairs[idx].sl,   SLColor,    STYLE_DOT,  1,
             "SL "+DoubleToString(g_pairs[idx].sl,_Digits));
   DrawHLine(pfx+"TP",   g_pairs[idx].tp,   TPColor,    STYLE_DOT,  1,
             "TP "+DoubleToString(g_pairs[idx].tp,_Digits));
   datetime t=iTime(sym,TradeTimeframe,1);
   DrawArrow(pfx+"SWINGHI",g_pairs[idx].swingHi,t,SwingHiColor,
             "Swing High "+DoubleToString(g_pairs[idx].swingHi,_Digits),true);
   DrawArrow(pfx+"SWINGLO",g_pairs[idx].swingLo,t,SwingLoColor,
             "Swing Low " +DoubleToString(g_pairs[idx].swingLo,_Digits),false);
   ChartRedraw();
}

void DrawHLine(string name,double price,color clr,ENUM_LINE_STYLE style,int width,string label)
{
   if(ObjectFind(0,name)>=0) ObjectDelete(0,name);
   ObjectCreate(0,name,OBJ_HLINE,0,0,price);
   ObjectSetInteger(0,name,OBJPROP_COLOR,clr);
   ObjectSetInteger(0,name,OBJPROP_STYLE,style);
   ObjectSetInteger(0,name,OBJPROP_WIDTH,width);
   ObjectSetString(0,name,OBJPROP_TEXT,label);
   ObjectSetInteger(0,name,OBJPROP_SELECTABLE,false);
}

void DrawArrow(string name,double price,datetime t,color clr,string label,bool isHigh)
{
   if(ObjectFind(0,name)>=0) ObjectDelete(0,name);
   ObjectCreate(0,name,OBJ_ARROW,0,t,price);
   ObjectSetInteger(0,name,OBJPROP_ARROWCODE,isHigh?218:217);
   ObjectSetInteger(0,name,OBJPROP_COLOR,clr);
   ObjectSetInteger(0,name,OBJPROP_WIDTH,2);
   ObjectSetString(0,name,OBJPROP_TEXT,label);
   ObjectSetInteger(0,name,OBJPROP_SELECTABLE,false);
}

void DeletePairObjects(string sym)
{
   string pfx="MOTION_"+sym+"_";
   for(int i=ObjectsTotal(0)-1;i>=0;i--)
   { string n=ObjectName(0,i); if(StringFind(n,pfx)==0) ObjectDelete(0,n); }
}

void DeleteAllObjects()
{
   for(int i=ObjectsTotal(0)-1;i>=0;i--)
   { string n=ObjectName(0,i); if(StringFind(n,"MOTION_")==0) ObjectDelete(0,n); }
}

//+------------------------------------------------------------------+
//| OnTimer                                                          |
//+------------------------------------------------------------------+
void OnTimer()
{
   CheckClosedTrades();
   DrawHUD();
   if(!DrawObjects) return;
   for(int i=0;i<g_numPairs;i++)
      if(g_pairs[i].hasSetup&&g_pairs[i].sym==Symbol()) DrawFibLevels(i);
}

//+------------------------------------------------------------------+
//| CheckClosedTrades                                                |
//+------------------------------------------------------------------+
void CheckClosedTrades()
{
   static datetime lastCheck=0; static ulong lastTicket=0;
   datetime now=TimeCurrent();
   if(now-lastCheck<5) return;
   lastCheck=now;

   HistorySelect(0,now);
   int deals=HistoryDealsTotal();
   if(deals==0) return;

   for(int i=0;i<deals;i++)
   {
      ulong ticket=HistoryDealGetTicket(i);
      if(ticket==0||ticket<=lastTicket) continue;
      long entry=HistoryDealGetInteger(ticket,DEAL_ENTRY);
      if(entry!=DEAL_ENTRY_OUT&&entry!=DEAL_ENTRY_INOUT) continue;
      if(HistoryDealGetInteger(ticket,DEAL_MAGIC)!=MagicNumber) continue;
      if(HistoryDealGetInteger(ticket,DEAL_TYPE)==DEAL_TYPE_BALANCE) continue;

      string sym   =HistoryDealGetString(ticket,DEAL_SYMBOL);
      double profit=HistoryDealGetDouble(ticket,DEAL_PROFIT)
                   +HistoryDealGetDouble(ticket,DEAL_SWAP)
                   +HistoryDealGetDouble(ticket,DEAL_COMMISSION);
      lastTicket=ticket;

      for(int p=0;p<g_numPairs;p++)
      {
         if(g_pairs[p].sym!=sym) continue;
         g_pairNetPnL[p]+=profit;
         if(profit>0){g_pairWins[p]++;  g_totalWins++;  }
         else        {g_pairLosses[p]++;g_totalLosses++;}
         g_dailyPnL+=profit;
         double bal=AccountInfoDouble(ACCOUNT_BALANCE);
         if(bal>g_peakBalance) g_peakBalance=bal;

         LOG(sym,"Trade CLOSED | "+(profit>0?"WIN ":"LOSS")+
             "  P&L:"+(profit>=0?"+":"")+DoubleToString(profit,2)+
             "  Pair total:"+(g_pairNetPnL[p]>=0?"+":"")+DoubleToString(g_pairNetPnL[p],2)+
             "  Record: W"+IntegerToString(g_pairWins[p])+
             " L"+IntegerToString(g_pairLosses[p]));
         break;
      }
   }
}

//+------------------------------------------------------------------+
//| DrawHUD                                                          |
//+------------------------------------------------------------------+
void DrawHUD()
{
   string pfx="HUD_";
   color C_OUTER=C'255,208,0',C_GRID=C'30,44,66',C_TITLEBG=C'13,16,32';
   color C_HDRBG=C'13,16,32', C_ROWBG=C'15,18,32',C_ROWINV=C'13,12,28';
   color C_FOOTBG=C'13,16,32',C_GOLD=C'255,208,0',C_GREEN=C'0,212,114';
   color C_RED=C'255,65,85',  C_DIM=C'46,62,90',  C_WHITE=C'188,200,220';
   color C_ORANGE=C'255,152,0';

   int colW[7]; colW[0]=130;colW[1]=80;colW[2]=70;colW[3]=60;colW[4]=60;colW[5]=180;colW[6]=100;
   int titleH=38,hdrH=24,rowH=46,footerH=52,padX=10,padY=8;
   int panelW=0; for(int c=0;c<7;c++) panelW+=colW[c];
   int panelX=2,panelY=38;
   int colX[7]; colX[0]=panelX; for(int c=1;c<7;c++) colX[c]=colX[c-1]+colW[c-1];
   int totalH=titleH+hdrH+g_numPairs*rowH+footerH;

   CreateRect(pfx+"BORDER", panelX-1,panelY-1,panelW+2,totalH+2,C_TITLEBG,C_OUTER);
   CreateRect(pfx+"TITLEBG",panelX,  panelY,  panelW,  titleH,  C_TITLEBG,C_GOLD);
   CreateLabel(pfx+"TITLE","MOTION BY DION",panelX+padX,panelY+8,C_GOLD,11,true);

   string rStr=RiskUSD>0
               ?"RISK $"+DoubleToString(RiskUSD,0)+"/TRADE  H1  "+
                (StringLen(SymbolSuffix)>0?"SFX:"+SymbolSuffix:"")
               :"!  SET RISK IN INPUTS BEFORE RUNNING";
   CreateLabel(pfx+"RISKLBL",rStr,panelX+padX,panelY+22,RiskUSD>0?C_DIM:C_RED,7,false);

   int hy=panelY+titleH;
   string hdrTxt[7]={"PAIR","WIN %","TRADES","WINS","LOSSES","P & L","STATUS"};
   for(int c=0;c<7;c++)
   {
      CreateRect(pfx+"HDR"+c,colX[c],hy,colW[c],hdrH,C_HDRBG,C_GRID);
      CreateLabel(pfx+"HTXT"+c,hdrTxt[c],colX[c]+padX,hy+padY,C_DIM,7,false);
   }

   int ry=hy+hdrH;
   for(int i=0;i<g_numPairs;i++)
   {
      string sym=g_pairs[i].sym,disp=CleanSymbol(sym);
      bool   inv=IsInverted(sym)||IsInverted(disp);
      int    w=g_pairWins[i],l=g_pairLosses[i],tr=w+l;
      double wr=tr>0?(double)w/tr*100.0:0.0, pnl=g_pairNetPnL[i];

      color rowBg =inv?C_ROWINV:C_ROWBG;
      color wrCol =tr==0?C_DIM:wr>=60?C_GREEN:wr>=45?C_GOLD:C_RED;
      color pnlCol=pnl>0?C_GREEN:pnl<0?C_RED:C_DIM;
      color nmCol =inv?C_ORANGE:C_WHITE;
      color wnCol =tr==0?C_DIM:wr>=60?C_GREEN:wr>=45?C_GOLD:C_RED;

      string rid=pfx+"ROW"+i+"_";
      for(int c=0;c<7;c++) CreateRect(rid+"C"+c,colX[c],ry,colW[c],rowH,rowBg,C_GRID);
      int ty=ry+14;

      if(inv){CreateLabel(rid+"NAME",disp,colX[0]+padX,ry+8, nmCol, 9,true);
              CreateLabel(rid+"ITAG","INVERTED",colX[0]+padX,ry+26,C_ORANGE,7,false);}
      else    CreateLabel(rid+"NAME",disp,colX[0]+padX,ry+14,nmCol,10,true);

      CreateLabel(rid+"WR", tr==0?"--%" :DoubleToString(wr,1)+"%", colX[1]+padX,ty,wrCol, 10,true);
      CreateLabel(rid+"TR", tr==0?"--":(string)tr,                 colX[2]+padX,ty,C_WHITE,9,false);
      CreateLabel(rid+"WN", tr==0?"--":(string)w,                  colX[3]+padX,ty,wnCol,  9,false);
      CreateLabel(rid+"LS", tr==0?"--":(string)l,                  colX[4]+padX,ty,C_RED,  9,false);

      string pStr=tr==0?"--":pnl>=0?"WON  $"+DoubleToString(pnl,2)
                                    :"LOST $"+DoubleToString(MathAbs(pnl),2);
      CreateLabel(rid+"PNL",pStr,colX[5]+padX,ty,pnlCol,9,false);

      string stStr; color stCol;
      if(HasOpenPosition(sym))      {stStr="● LIVE";   stCol=C_GREEN;}
      else if(HasPendingOrder(sym)) {stStr="◌ PENDING";stCol=C_GOLD; }
      else                          {stStr="○ --";     stCol=C_DIM;  }
      CreateLabel(rid+"ST",stStr,colX[6]+padX,ty,stCol,8,false);
      ry+=rowH;
   }

   int tw=0,tl=0; double tn=0;
   for(int i=0;i<g_numPairs;i++){tw+=g_pairWins[i];tl+=g_pairLosses[i];tn+=g_pairNetPnL[i];}
   int ttr=tw+tl; double twr=ttr>0?(double)tw/ttr*100.0:0.0;
   color tWRc=twr>=60?C_GREEN:twr>=45?C_GOLD:C_RED;
   color tPnc=tn>=0?C_GREEN:C_RED;
   double bal=AccountInfoDouble(ACCOUNT_BALANCE);
   double dd=g_peakBalance>0?(g_peakBalance-bal)/g_peakBalance*100.0:0.0;
   color ddc=dd<3.0?C_GREEN:dd<7.0?C_GOLD:C_RED;

   for(int c=0;c<7;c++) CreateRect(pfx+"FTC"+c,colX[c],ry,colW[c],footerH,C_FOOTBG,C_GOLD);
   int fty=ry+6,fty2=ry+30;
   CreateLabel(pfx+"FT0", "TOTAL",                          colX[0]+padX,fty, C_GOLD, 10,true);
   CreateLabel(pfx+"FT1A",DoubleToString(twr,1)+"%",        colX[1]+padX,fty, tWRc,  10,true);
   CreateLabel(pfx+"FT1B","WIN RATE",                       colX[1]+padX,fty2,C_DIM,  7,false);
   CreateLabel(pfx+"FT2A",(string)ttr,                      colX[2]+padX,fty, C_WHITE,10,true);
   CreateLabel(pfx+"FT2B","TRADES",                         colX[2]+padX,fty2,C_DIM,  7,false);
   CreateLabel(pfx+"FT3A",(string)tw,                       colX[3]+padX,fty, C_GREEN,10,true);
   CreateLabel(pfx+"FT3B","WINS",                           colX[3]+padX,fty2,C_DIM,  7,false);
   CreateLabel(pfx+"FT4A",(string)tl,                       colX[4]+padX,fty, C_RED,  10,true);
   CreateLabel(pfx+"FT4B","LOSSES",                         colX[4]+padX,fty2,C_DIM,  7,false);
   string fp=tn>=0?"WON  $"+DoubleToString(tn,2):"LOST $"+DoubleToString(MathAbs(tn),2);
   CreateLabel(pfx+"FT5A",fp,                               colX[5]+padX,fty, tPnc,   9,false);
   string ds="DD:"+DoubleToString(dd,2)+"%  DAY:"+(g_dailyPnL>=0?"+":"")+DoubleToString(g_dailyPnL,2);
   CreateLabel(pfx+"FT5B",ds,                               colX[5]+padX,fty2,ddc,    7,false);
   CreateLabel(pfx+"FT6A",(string)g_numPairs+" PAIRS",      colX[6]+padX,fty, C_DIM,  8,false);
   CreateLabel(pfx+"FT6B","ACTIVE",                         colX[6]+padX,fty2,C_DIM,  7,false);
   ChartRedraw();
}

//+------------------------------------------------------------------+
//| CreateLabel                                                      |
//+------------------------------------------------------------------+
void CreateLabel(string name,string text,int x,int y,
                 color clr,int fontSize,bool bold)
{
   if(ObjectFind(0,name)<0) ObjectCreate(0,name,OBJ_LABEL,0,0,0);
   string font=bold?"Franklin Gothic Medium":"Consolas";
   ObjectSetInteger(0,name,OBJPROP_XDISTANCE, x);
   ObjectSetInteger(0,name,OBJPROP_YDISTANCE, y);
   ObjectSetInteger(0,name,OBJPROP_CORNER,    CORNER_LEFT_UPPER);
   ObjectSetInteger(0,name,OBJPROP_ANCHOR,    ANCHOR_LEFT_UPPER);
   ObjectSetString( 0,name,OBJPROP_TEXT,      text);
   ObjectSetString( 0,name,OBJPROP_FONT,      font);
   ObjectSetInteger(0,name,OBJPROP_FONTSIZE,  fontSize);
   ObjectSetInteger(0,name,OBJPROP_COLOR,     clr);
   ObjectSetInteger(0,name,OBJPROP_SELECTABLE,false);
   ObjectSetInteger(0,name,OBJPROP_HIDDEN,    true);
}

//+------------------------------------------------------------------+
//| CreateRect                                                       |
//+------------------------------------------------------------------+
void CreateRect(string name,int x,int y,int w,int h,
                color bgCol,color borderCol)
{
   if(ObjectFind(0,name)<0) ObjectCreate(0,name,OBJ_RECTANGLE_LABEL,0,0,0);
   ObjectSetInteger(0,name,OBJPROP_XDISTANCE,  x);
   ObjectSetInteger(0,name,OBJPROP_YDISTANCE,  y);
   ObjectSetInteger(0,name,OBJPROP_XSIZE,      w);
   ObjectSetInteger(0,name,OBJPROP_YSIZE,      h);
   ObjectSetInteger(0,name,OBJPROP_CORNER,     CORNER_LEFT_UPPER);
   ObjectSetInteger(0,name,OBJPROP_BGCOLOR,    bgCol);
   ObjectSetInteger(0,name,OBJPROP_BORDER_COLOR,borderCol);
   ObjectSetInteger(0,name,OBJPROP_BORDER_TYPE,BORDER_FLAT);
   ObjectSetInteger(0,name,OBJPROP_SELECTABLE, false);
   ObjectSetInteger(0,name,OBJPROP_HIDDEN,     true);
   ObjectSetInteger(0,name,OBJPROP_ZORDER,     0);
}
//+------------------------------------------------------------------+