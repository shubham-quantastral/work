//+------------------------------------------------------------------+
//| TickBridge.mq5                                                   |
//| Streams live ticks for the chart's symbol to a local HTTP        |
//| backend, which buckets them into 5-second OHLC bars.             |
//|                                                                    |
//| Setup:                                                            |
//|   1. Copy this file into your MT5 "MQL5/Experts" folder.          |
//|   2. In MT5: Tools > Options > Expert Advisors > check            |
//|      "Allow WebRequest for listed URL" and add:                   |
//|          http://127.0.0.1:8765                                    |
//|   3. Attach this EA to the chart of the symbol you want to        |
//|      stream (e.g. EURUSD), with "Allow Algo Trading" enabled.     |
//+------------------------------------------------------------------+
#property strict

input string BridgeUrl = "http://127.0.0.1:8765/tick";

//+------------------------------------------------------------------+
int OnInit()
  {
   return(INIT_SUCCEEDED);
  }

//+------------------------------------------------------------------+
void OnTick()
  {
   MqlTick last_tick;
   if(!SymbolInfoTick(_Symbol, last_tick))
      return;

   string json = StringFormat(
      "{\"symbol\":\"%s\",\"time\":%.3f,\"bid\":%.5f,\"ask\":%.5f}",
      _Symbol,
      (double)last_tick.time_msc / 1000.0,
      last_tick.bid,
      last_tick.ask
   );

   uchar data[];
   int data_len = StringToCharArray(json, data, 0, StringLen(json)) - 1;
   ArrayResize(data, data_len);

   uchar result[];
   string result_headers;

   int status = WebRequest(
      "POST",
      BridgeUrl,
      "Content-Type: application/json\r\n",
      1000,
      data,
      result,
      result_headers
   );

   if(status == -1)
     {
      int err = GetLastError();
      if(err == 4060)
         Print("TickBridge: WebRequest blocked. Add ", BridgeUrl, " to Tools > Options > Expert Advisors > allowed URLs.");
      else
         Print("TickBridge: WebRequest failed, error ", err);
     }
  }
//+------------------------------------------------------------------+
