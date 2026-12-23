import { Injectable, Logger } from '@nestjs/common';
import { ConfigService } from '@nestjs/config';
import { EventEmitter2 } from '@nestjs/event-emitter';
import WebSocket from 'ws';
import { ANGEL_ONE_WS_URL, EXCHANGE_TYPE_MAP, WS_TICK_MODE } from '../config/constants';
import { AngelOneSessionService } from './angelone-session.service';

export interface Tick {
  token: string;
  ltp: number;
  exchangeTimestamp: number;
}

const PING_INTERVAL_MS = 10_000;
const STALE_THRESHOLD_MS = 20_000;
const RECONNECT_DELAY_MS = 3_000;

/**
 * Binary tick layout for LTP mode (verified against Angel One's official
 * smartapi-javascript WebSocketV2 client), little-endian, 47 bytes total:
 *   [0]      int8  subscription_mode
 *   [1]      int8  exchange_type
 *   [2..27)  25B   token (null-padded ascii)
 *   [27..35) int64 sequence_number
 *   [35..43) int64 exchange_timestamp (ms)
 *   [43..47) int32 last_traded_price (paise; divide by 100 for rupees)
 */
function parseLtpTick(buf: Buffer): Tick | null {
  if (buf.length < 47) return null;
  const token = buf.subarray(2, 27).toString('utf-8').replace(/\0/g, '');
  const exchangeTimestamp = Number(buf.readBigInt64LE(35));
  const ltp = buf.readInt32LE(43) / 100;
  return { token, ltp, exchangeTimestamp };
}

@Injectable()
export class AngelOneSocketService {
  private readonly logger = new Logger(AngelOneSocketService.name);
  private ws: WebSocket | null = null;
  private subscribedTokens = new Map<string, string>(); // token -> exchange
  private pingTimer: NodeJS.Timeout | null = null;
  private staleCheckTimer: NodeJS.Timeout | null = null;
  private lastMessageAt = Date.now();
  private connecting = false;

  constructor(
    private readonly config: ConfigService,
    private readonly session: AngelOneSessionService,
    private readonly eventEmitter: EventEmitter2
  ) {}

  connect(): void {
    if (this.connecting || this.ws?.readyState === WebSocket.OPEN) return;
    this.connecting = true;

    this.ws = new WebSocket(ANGEL_ONE_WS_URL, {
      headers: {
        Authorization: this.session.getJwtToken(),
        'x-api-key': this.config.get<string>('angelOne.apiKey')!,
        'x-client-code': this.config.get<string>('angelOne.clientCode')!,
        'x-feed-token': this.session.getFeedToken(),
      },
    });

    this.ws.on('open', () => {
      this.connecting = false;
      this.lastMessageAt = Date.now();
      this.logger.log('connected');
      this.resubscribeAll();

      this.pingTimer = setInterval(() => {
        if (this.ws?.readyState === WebSocket.OPEN) this.ws.send('ping');
      }, PING_INTERVAL_MS);

      this.staleCheckTimer = setInterval(() => {
        if (Date.now() - this.lastMessageAt > STALE_THRESHOLD_MS) {
          this.logger.warn('stale connection, forcing reconnect');
          this.ws?.terminate();
        }
      }, 5000);
    });

    this.ws.on('message', (data: WebSocket.RawData) => {
      this.lastMessageAt = Date.now();
      if (data.toString() === 'pong') return;
      const buf = Buffer.isBuffer(data) ? data : Buffer.from(data as ArrayBuffer);
      const tick = parseLtpTick(buf);
      if (tick) this.eventEmitter.emit('angelone.tick', tick);
    });

    this.ws.on('close', () => {
      this.logger.warn(`closed, reconnecting in ${RECONNECT_DELAY_MS}ms`);
      this.cleanupTimers();
      this.connecting = false;
      setTimeout(() => this.connect(), RECONNECT_DELAY_MS);
    });

    this.ws.on('error', (err) => {
      this.logger.error(`error: ${err.message}`);
    });
  }

  private cleanupTimers(): void {
    if (this.pingTimer) clearInterval(this.pingTimer);
    if (this.staleCheckTimer) clearInterval(this.staleCheckTimer);
  }

  subscribe(exchange: string, token: string): void {
    if (this.subscribedTokens.has(token)) return;
    this.subscribedTokens.set(token, exchange);
    this.sendFrame(exchange, [token], 1);
  }

  unsubscribe(exchange: string, token: string): void {
    if (!this.subscribedTokens.has(token)) return;
    this.subscribedTokens.delete(token);
    this.sendFrame(exchange, [token], 0);
  }

  private resubscribeAll(): void {
    const byExchange = new Map<string, string[]>();
    for (const [token, exchange] of this.subscribedTokens) {
      byExchange.set(exchange, [...(byExchange.get(exchange) ?? []), token]);
    }
    for (const [exchange, tokens] of byExchange) {
      this.sendFrame(exchange, tokens, 1);
    }
  }

  private sendFrame(exchange: string, tokens: string[], action: 0 | 1): void {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return; // re-sent on next (re)connect via resubscribeAll
    const exchangeType = EXCHANGE_TYPE_MAP[exchange];
    const frame = {
      correlationID: `sub-${Date.now()}`,
      action,
      params: {
        mode: WS_TICK_MODE.LTP,
        tokenList: [{ exchangeType, tokens }],
      },
    };
    this.ws.send(JSON.stringify(frame));
  }
}
