import { ConflictException, Inject, Injectable, NotFoundException } from '@nestjs/common';
import { TradesDao, Trade, OptionType, ExitReason } from '../database/dao/trades.dao';
import { InstrumentsService } from '../instruments/instruments.service';
import { ORDER_EXECUTOR, OrderExecutor } from './order-executor';
import { TradeCsvLoggerService } from './trade-csv-logger.service';
import { AngelOneSocketService } from '../angelone/angelone-socket.service';

export interface PlaceTradeInput {
  optionType: OptionType;
  strikePrice: number;
  lots: number;
  targetPoints: number;
  stopLossPoints: number;
}

export interface UpdateTargetStopLossInput {
  targetPoints?: number;
  stopLossPoints?: number;
}

function computePnl(entryPrice: number, exitPrice: number, quantity: number) {
  const pnl = (exitPrice - entryPrice) * quantity;
  const pnlPercent = ((exitPrice - entryPrice) / entryPrice) * 100;
  return { pnl, pnlPercent };
}

@Injectable()
export class TradesService {
  // Serializes placeTrade/exitTrade/autoCloseTrade: the open-trade check and the
  // final DB write are separated by an `await` on a network call, so without this
  // two near-simultaneous requests (double-click, a monitor tick racing a manual
  // exit) could both pass their check and both mutate the same/a new trade.
  private mutex: Promise<unknown> = Promise.resolve();

  constructor(
    private readonly tradesDao: TradesDao,
    private readonly instrumentsService: InstrumentsService,
    private readonly tradeCsvLogger: TradeCsvLoggerService,
    private readonly angelOneSocket: AngelOneSocketService,
    @Inject(ORDER_EXECUTOR) private readonly executor: OrderExecutor
  ) {}

  private lock<T>(fn: () => Promise<T> | T): Promise<T> {
    const run = this.mutex.then(fn, fn);
    this.mutex = run.then(
      () => undefined,
      () => undefined
    );
    return run;
  }

  getCurrent(): Trade | undefined {
    return this.tradesDao.getOneOpen();
  }

  getHistory(limit: number, offset: number): Trade[] {
    return this.tradesDao.getHistory(limit, offset);
  }

  getByDate(date: string): Trade[] {
    return this.tradesDao.getByDate(date);
  }

  /** Deletes CLOSED trades for the given date; OPEN trades are never touched. */
  deleteClosedByDate(date: string): number {
    return this.tradesDao.deleteClosedByDate(date);
  }

  placeTrade(input: PlaceTradeInput): Promise<Trade> {
    return this.lock(() => this.placeTradeLocked(input));
  }

  private async placeTradeLocked(input: PlaceTradeInput): Promise<Trade> {
    if (this.tradesDao.getOneOpen()) {
      throw new ConflictException('A trade is already open — exit it before placing a new one');
    }

    const defaultConfig = this.instrumentsService.getDefaultConfig();
    const instrumentRow = this.instrumentsService.resolveToken(
      defaultConfig.instrument,
      input.optionType,
      input.strikePrice,
      defaultConfig.expiry
    );

    const quantity = input.lots * defaultConfig.lotSize;

    const fill = await this.executor.placeOrder({
      exchange: instrumentRow.exch_seg,
      tradingsymbol: instrumentRow.symbol,
      symboltoken: instrumentRow.token,
      optionType: input.optionType,
      quantity,
    });

    const targetPrice = fill.price + input.targetPoints;
    const stopLossPrice = fill.price - input.stopLossPoints;

    const trade = this.tradesDao.insert({
      instrument: defaultConfig.instrument,
      exchange: instrumentRow.exch_seg,
      tradingsymbol: instrumentRow.symbol,
      symboltoken: instrumentRow.token,
      option_type: input.optionType,
      strike_price: input.strikePrice,
      expiry: defaultConfig.expiry,
      lots: input.lots,
      lot_size: defaultConfig.lotSize,
      quantity,
      target_points: input.targetPoints,
      stop_loss_points: input.stopLossPoints,
      target_price: targetPrice,
      stop_loss_price: stopLossPrice,
      entry_price: fill.price,
      entry_time: fill.executedAt,
    });

    this.tradeCsvLogger.logOpen(trade);
    this.angelOneSocket.subscribe(trade.exchange, trade.symboltoken);

    return trade;
  }

  exitTrade(id: number): Promise<Trade> {
    return this.lock(() => this.exitTradeLocked(id));
  }

  private async exitTradeLocked(id: number): Promise<Trade> {
    const trade = this.tradesDao.getById(id);
    if (!trade || trade.status !== 'OPEN') {
      throw new NotFoundException(`No open trade with id ${id}`);
    }

    const fill = await this.executor.exitOrder({
      exchange: trade.exchange,
      tradingsymbol: trade.tradingsymbol,
      symboltoken: trade.symboltoken,
      optionType: trade.option_type,
      quantity: trade.quantity,
    });

    return this.finalizeClose(trade, fill.price, 'MANUAL', fill.executedAt);
  }

  updateTargetStopLoss(id: number, input: UpdateTargetStopLossInput): Promise<Trade> {
    return this.lock(() => {
      const trade = this.tradesDao.getById(id);
      if (!trade || trade.status !== 'OPEN') {
        throw new NotFoundException(`No open trade with id ${id}`);
      }

      const targetPoints = input.targetPoints ?? trade.target_points;
      const stopLossPoints = input.stopLossPoints ?? trade.stop_loss_points;
      const targetPrice = trade.entry_price + targetPoints;
      const stopLossPrice = trade.entry_price - stopLossPoints;

      return this.tradesDao.updateTargetStopLoss(
        id,
        targetPoints,
        stopLossPoints,
        targetPrice,
        stopLossPrice
      );
    });
  }

  /** Called by TradeMonitorService when a live tick crosses target/stop-loss. */
  autoCloseTrade(trade: Trade, exitPrice: number, reason: ExitReason): Promise<Trade> {
    return this.lock(() => {
      // Re-check under the lock: a manual exit may have already closed this
      // trade while we were waiting our turn.
      const fresh = this.tradesDao.getById(trade.id);
      if (!fresh || fresh.status !== 'OPEN') return fresh ?? trade;
      return this.finalizeClose(fresh, exitPrice, reason, new Date().toISOString());
    });
  }

  private finalizeClose(
    trade: Trade,
    exitPrice: number,
    reason: ExitReason,
    exitTime: string
  ): Trade {
    const { pnl, pnlPercent } = computePnl(trade.entry_price, exitPrice, trade.quantity);
    const closed = this.tradesDao.close(trade.id, exitPrice, pnl, pnlPercent, reason, exitTime);
    this.tradeCsvLogger.logClose(closed);
    this.angelOneSocket.unsubscribe(closed.exchange, closed.symboltoken);
    return closed;
  }
}
