import { Injectable, OnDestroy } from '@angular/core';
import { Subject } from 'rxjs';
import { AuthService } from '../auth/auth.service';
import { Trade } from '../models/trade.model';

export type TradeMonitorEvent =
  | { type: 'TICK'; tradeId: number; ltp: number; pnl: number; pnlPercent: number }
  | { type: 'TRADE_CLOSED'; trade: Trade };

const RECONNECT_DELAY_MS = 3000;

@Injectable({ providedIn: 'root' })
export class PriceSocketService implements OnDestroy {
  private ws: WebSocket | null = null;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private readonly events$ = new Subject<TradeMonitorEvent>();

  constructor(private readonly auth: AuthService) {}

  readonly onEvent = this.events$.asObservable();

  connect(): void {
    const token = this.auth.getToken();
    if (!token) return;

    const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
    this.ws = new WebSocket(`${protocol}//${location.host}/ws?token=${token}`);

    this.ws.onmessage = (event) => {
      try {
        this.events$.next(JSON.parse(event.data) as TradeMonitorEvent);
      } catch {
        // ignore malformed frames
      }
    };

    this.ws.onclose = () => {
      this.reconnectTimer = setTimeout(() => this.connect(), RECONNECT_DELAY_MS);
    };
  }

  disconnect(): void {
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    this.ws?.close();
    this.ws = null;
  }

  ngOnDestroy(): void {
    this.disconnect();
  }
}
