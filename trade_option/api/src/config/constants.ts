export const ANGEL_ONE_BASE_URL = 'https://apiconnect.angelone.in';
export const ANGEL_ONE_WS_URL = 'wss://smartapisocket.angelone.in/smart-stream';
export const SCRIP_MASTER_URL =
  'https://margincalculator.angelone.in/OpenAPI_File/files/OpenAPIScripMaster.json';

export const ANGEL_ONE_PATHS = {
  loginByPassword: '/rest/auth/angelbroking/user/v1/loginByPassword',
  generateTokens: '/rest/auth/angelbroking/jwt/v1/generateTokens',
  getLtpData: '/rest/secure/angelbroking/order/v1/getLtpData',
};

export const EXCHANGE_TYPE_MAP: Record<string, number> = {
  NSE: 1,
  NFO: 2,
  BSE: 3,
  BFO: 4,
  MCX: 5,
  NCX: 7,
  CDS: 13,
};

export const WS_TICK_MODE = {
  LTP: 1,
  QUOTE: 2,
  SNAP_QUOTE: 3,
};

export const OPTION_INSTRUMENT_TYPE = 'OPTIDX';

// Cron expression for @Cron() — 08:00 IST daily, before market open.
export const SCRIP_MASTER_SYNC_CRON = '0 8 * * *';
// Interval in ms for @Interval() — refresh the Angel One session every 6h.
export const SESSION_REFRESH_INTERVAL_MS = 6 * 60 * 60 * 1000;
