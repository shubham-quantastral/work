import { Injectable } from '@nestjs/common';
import { AngelOneClientService } from '../angelone/angelone-client.service';
import { AngelOneSessionService } from '../angelone/angelone-session.service';
import { ExecutionResult, OrderExecutor, PlaceOrderParams } from './order-executor';

/**
 * Simulates fills using Angel One's real live LTP as the execution price.
 * No real broker order is placed. See order-executor.ts for the seam a future
 * LiveOrderExecutor (real placeOrder/getOrderBook) would plug into.
 */
@Injectable()
export class PaperOrderExecutorService implements OrderExecutor {
  constructor(
    private readonly angelOneClient: AngelOneClientService,
    private readonly session: AngelOneSessionService
  ) {}

  private async fillAtLtp(params: PlaceOrderParams): Promise<ExecutionResult> {
    const price = await this.angelOneClient.getLtpData(
      this.session.getJwtToken(),
      params.exchange,
      params.tradingsymbol,
      params.symboltoken
    );
    return { price, executedAt: new Date().toISOString() };
  }

  placeOrder(params: PlaceOrderParams): Promise<ExecutionResult> {
    return this.fillAtLtp(params);
  }

  exitOrder(params: PlaceOrderParams): Promise<ExecutionResult> {
    return this.fillAtLtp(params);
  }
}
