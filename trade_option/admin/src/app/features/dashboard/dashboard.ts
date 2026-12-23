import { Component, ElementRef, OnDestroy, OnInit, ViewChild, signal } from '@angular/core';
import { NewOrder } from './new-order/new-order';
import { CurrentTrade, TargetStopLossUpdate } from './current-trade/current-trade';
import { TradeService } from '../../core/services/trade.service';
import { PriceSocketService } from '../../core/services/price-socket.service';
import { PipService } from '../../core/services/pip.service';
import { InstrumentConfig } from '../../core/models/instrument-config.model';
import { PlaceTradeRequest, Trade } from '../../core/models/trade.model';

@Component({
  selector: 'app-dashboard',
  standalone: true,
  imports: [NewOrder, CurrentTrade],
  templateUrl: './dashboard.html',
  styleUrl: './dashboard.scss',
})
export class Dashboard implements OnInit, OnDestroy {
  readonly instrument = signal<InstrumentConfig | null>(null);
  readonly currentTrade = signal<Trade | null>(null);
  readonly submitting = signal(false);
  readonly exiting = signal(false);
  readonly errorMessage = signal<string | null>(null);
  readonly exportDate = signal(new Date().toISOString().slice(0, 10));
  readonly exporting = signal(false);
  readonly deleting = signal(false);
  readonly statusMessage = signal<string | null>(null);

  @ViewChild('panelsContainer') private panelsContainer!: ElementRef<HTMLElement>;

  private unsubscribeSocket: (() => void) | null = null;

  constructor(
    private readonly tradeService: TradeService,
    private readonly priceSocket: PriceSocketService,
    readonly pip: PipService
  ) {}

  async ngOnInit(): Promise<void> {
    // Connect first and independently of the REST calls below — live pricing
    // must keep working even if the initial instrument/current-trade fetch
    // fails (expired token, transient network error, backend not ready yet).
    this.priceSocket.connect();

    try {
      const [instrument, current] = await Promise.all([
        this.tradeService.getDefaultInstrument(),
        this.tradeService.getCurrent(),
      ]);
      this.instrument.set(instrument);
      this.currentTrade.set(current);
    } catch (err) {
      this.errorMessage.set(this.extractError(err));
    }

    const sub = this.priceSocket.onEvent.subscribe((event) => {
      if (event.type === 'TICK') {
        const trade = this.currentTrade();
        if (trade && trade.id === event.tradeId) {
          this.currentTrade.set({ ...trade, ltp: event.ltp, pnl: event.pnl, pnl_percent: event.pnlPercent });
        }
      } else if (event.type === 'TRADE_CLOSED') {
        const trade = this.currentTrade();
        if (trade && trade.id === event.trade?.id) {
          this.currentTrade.set(null);
        }
      }
    });
    this.unsubscribeSocket = () => sub.unsubscribe();
  }

  ngOnDestroy(): void {
    this.pip.close();
    this.unsubscribeSocket?.();
    this.priceSocket.disconnect();
  }

  toggleFloat(): void {
    if (this.pip.active()) {
      this.pip.close();
    } else {
      this.pip.open(this.panelsContainer.nativeElement, { width: 1530, height: 100 });
    }
  }

  async placeOrder(order: PlaceTradeRequest): Promise<void> {
    this.errorMessage.set(null);
    this.submitting.set(true);
    try {
      const trade = await this.tradeService.place(order);
      this.currentTrade.set(trade);
    } catch (err) {
      this.errorMessage.set(this.extractError(err));
    } finally {
      this.submitting.set(false);
    }
  }

  onExportDateChange(event: Event): void {
    this.exportDate.set((event.target as HTMLInputElement).value);
  }

  async exportTradeLog(): Promise<void> {
    const date = this.exportDate();
    if (!date) return;

    this.errorMessage.set(null);
    this.exporting.set(true);
    try {
      const blob = await this.tradeService.exportByDate(date);
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `trades-${date}.csv`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      this.errorMessage.set(this.extractError(err));
    } finally {
      this.exporting.set(false);
    }
  }

  async deleteTradeLog(): Promise<void> {
    const date = this.exportDate();
    if (!date) return;

    const confirmed = window.confirm(
      `Delete all closed trades from ${date}? This cannot be undone. Open/active trades are never deleted.`
    );
    if (!confirmed) return;

    this.errorMessage.set(null);
    this.statusMessage.set(null);
    this.deleting.set(true);
    try {
      const { deleted } = await this.tradeService.deleteClosedByDate(date);
      this.statusMessage.set(
        deleted === 0 ? `No closed trades found for ${date}.` : `Deleted ${deleted} trade(s) from ${date}.`
      );
    } catch (err) {
      this.errorMessage.set(this.extractError(err));
    } finally {
      this.deleting.set(false);
    }
  }

  async saveTargetSl(update: TargetStopLossUpdate): Promise<void> {
    this.errorMessage.set(null);
    try {
      const updated = await this.tradeService.updateTargetStopLoss(update.id, {
        targetPoints: update.targetPoints,
        stopLossPoints: update.stopLossPoints,
      });
      const current = this.currentTrade();
      if (current && current.id === updated.id) {
        this.currentTrade.set(updated);
      }
    } catch (err) {
      this.errorMessage.set(this.extractError(err));
    }
  }

  async exitTrade(id: number): Promise<void> {
    this.errorMessage.set(null);
    this.exiting.set(true);
    try {
      await this.tradeService.exit(id);
      this.currentTrade.set(null);
    } catch (err) {
      this.errorMessage.set(this.extractError(err));
    } finally {
      this.exiting.set(false);
    }
  }

  private extractError(err: unknown): string {
    if (err && typeof err === 'object' && 'error' in err) {
      const inner = (err as { error?: { error?: string } }).error;
      if (inner?.error) return inner.error;
    }
    return 'Something went wrong';
  }
}
