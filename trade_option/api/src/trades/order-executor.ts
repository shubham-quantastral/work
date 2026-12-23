export interface PlaceOrderParams {
  exchange: string;
  tradingsymbol: string;
  symboltoken: string;
  optionType: 'CE' | 'PE';
  quantity: number;
}

export interface ExecutionResult {
  price: number;
  brokerOrderId?: string;
  executedAt: string;
}

export interface OrderExecutor {
  placeOrder(params: PlaceOrderParams): Promise<ExecutionResult>;
  exitOrder(params: PlaceOrderParams): Promise<ExecutionResult>;
}

/** DI token — a future LiveOrderExecutor would bind to this same token in TradesModule. */
export const ORDER_EXECUTOR = 'ORDER_EXECUTOR';
