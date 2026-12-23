export type OptionType = 'CE' | 'PE';
export type TradeStatus = 'OPEN' | 'CLOSED';
export type ExitReason = 'MANUAL' | 'TARGET_HIT' | 'STOP_LOSS_HIT';

export interface Trade {
  id: number;
  instrument: string;
  exchange: string;
  tradingsymbol: string;
  symboltoken: string;
  option_type: OptionType;
  strike_price: number;
  expiry: string;
  lots: number;
  lot_size: number;
  quantity: number;
  target_points: number;
  stop_loss_points: number;
  target_price: number;
  stop_loss_price: number;
  entry_price: number;
  exit_price: number | null;
  ltp: number | null;
  status: TradeStatus;
  pnl: number | null;
  pnl_percent: number | null;
  entry_time: string;
  exit_time: string | null;
  exit_reason: ExitReason | null;
}

export interface PlaceTradeRequest {
  optionType: OptionType;
  strikePrice: number;
  lots: number;
  targetPoints: number;
  stopLossPoints: number;
}
