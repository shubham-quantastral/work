/** Shared API/domain types. */

export interface LoginResponse {
  access: string;
  refresh: string;
}

export interface ProfileAccount {
  account_id: string;
  account_holder_name?: string;
}

export interface UserProfile {
  username: string;
  is_staff: boolean;
  features: string[];
  accounts: ProfileAccount[];
}

export interface AccountHolder {
  id: string;
  account_holder_name: string;
  account_id: string;
  broker: string;
}

export interface Logic {
  id: string;
  logic_id: string;
  logic_name: string;
  description?: string;
  account_ids: string[];
}

export interface TradeReportOptionsAccount {
  account_id: string;
  account_holder_name?: string;
}

export interface TradeReportOptions {
  accounts: TradeReportOptionsAccount[];
  logics: Logic[];
}

/** A generic data row as returned by the report endpoints. */
export type DataRow = Record<string, unknown>;

export interface ClosedTradesResponse {
  closed_trades: DataRow[];
}

export interface HoldingPeriodSummary {
  average_holding_days?: number | string;
  median_holding_days?: number | string;
  quantity_weighted_avg_holding_days?: number | string;
  min_holding_days?: number | string;
  max_holding_days?: number | string;
  count?: number | string;
}

export interface HoldingPeriodResponse {
  closed_trades: DataRow[];
  holding_period_summary?: HoldingPeriodSummary;
}

export interface PeriodPnlResponse {
  by_symbol: Array<DataRow & { unrealized_pnl_to?: number }>;
  period_pnl?: { realized_pnl?: number; unrealized_pnl?: number; total_pnl?: number };
  symbol_count?: number;
  squared_off_symbols?: string[];
}

export interface CashHoldingsResponse {
  date: string;
  brokers: string[];
  total_cash: number;
  total_holding_amount: number;
  client_count: number;
  missing_balance_files: number;
  missing_holding_files: number;
  rows: DataRow[];
}

export interface AllocationResponse {
  rows: DataRow[];
  total_allocation?: number;
  as_of_date?: string;
}
