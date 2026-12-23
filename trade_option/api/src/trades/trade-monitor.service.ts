import { Injectable, OnModuleInit } from '@nestjs/common';
import { OnEvent, EventEmitter2 } from '@nestjs/event-emitter';
import { Interval } from '@nestjs/schedule';
import { TradesDao, Trade } from '../database/dao/trades.dao';
import { AngelOneSocketService, Tick } from '../angelone/angelone-socket.service';
import { TradesService } from './trades.service';

export type TradeMonitorEvent =
  | { type: 'TICK'; tradeId: number; ltp: number; pnl: number; pnlPercent: number }
  | { type: 'TRADE_CLOSED'; trade: Trade };

const PNL_RECALC_INTERVAL_MS = 2_000;

function computePnl(entryPrice: number, ltp: number, quantity: number) {
  const pnl = (ltp - entryPrice) * quantity;
  const pnlPercent = ((ltp - entryPrice) / entryPrice) * 100;
  return { pnl, pnlPercent };
}

@Injectable()
export class TradeMonitorService implements OnModuleInit {
  // Latest LTP per token, refreshed on every raw tick. Target/stop-loss are
  // checked against this immediately (see handleTick) so exits aren't delayed
  // by the recalc interval below; the interval only governs how often PnL is
  // recomputed/broadcast for display, decoupling it from raw tick frequency.
  private readonly lastLtpByToken = new Map<string, number>();

  constructor(
    private readonly tradesDao: TradesDao,
    private readonly tradesService: TradesService,
    private readonly angelOneSocket: AngelOneSocketService,
    private readonly eventEmitter: EventEmitter2
  ) {}

  onModuleInit(): void {
    // Resubscribe to any trade left OPEN across a backend restart.
    for (const trade of this.tradesDao.getOpen()) {
      this.angelOneSocket.subscribe(trade.exchange, trade.symboltoken);
    }
  }

  @OnEvent('angelone.tick')
  async handleTick(tick: Tick): Promise<void> {
    this.lastLtpByToken.set(tick.token, tick.ltp);

    const open = this.tradesDao.getOpen().filter((t) => t.symboltoken === tick.token);
    for (const trade of open) {
      if (tick.ltp >= trade.target_price) {
        const closed = await this.tradesService.autoCloseTrade(trade, tick.ltp, 'TARGET_HIT');
        this.eventEmitter.emit('trade.closed', { type: 'TRADE_CLOSED', trade: closed });
      } else if (tick.ltp <= trade.stop_loss_price) {
        const closed = await this.tradesService.autoCloseTrade(trade, tick.ltp, 'STOP_LOSS_HIT');
        this.eventEmitter.emit('trade.closed', { type: 'TRADE_CLOSED', trade: closed });
      }
    }
  }

  @Interval(PNL_RECALC_INTERVAL_MS)
  recalcPnl(): void {
    for (const trade of this.tradesDao.getOpen()) {
      const ltp = this.lastLtpByToken.get(trade.symboltoken);
      if (ltp === undefined) continue;

      const { pnl, pnlPercent } = computePnl(trade.entry_price, ltp, trade.quantity);
      this.tradesDao.updateTick(trade.id, ltp, pnl, pnlPercent);
      this.eventEmitter.emit('trade.tick', {
        type: 'TICK',
        tradeId: trade.id,
        ltp,
        pnl,
        pnlPercent,
      });
    }
  }
}
