import { OnGatewayConnection, WebSocketGateway, WebSocketServer } from '@nestjs/websockets';
import { OnEvent } from '@nestjs/event-emitter';
import { JwtService } from '@nestjs/jwt';
import WebSocket, { Server } from 'ws';
import { IncomingMessage } from 'http';
import { URL } from 'url';
import { TradeMonitorEvent } from '../trades/trade-monitor.service';

type MarketEvent = TradeMonitorEvent;

@WebSocketGateway({ path: '/ws' })
export class TradesGateway implements OnGatewayConnection {
  @WebSocketServer()
  private readonly server!: Server;

  constructor(private readonly jwtService: JwtService) {}

  handleConnection(client: WebSocket, request: IncomingMessage): void {
    const { searchParams } = new URL(request.url ?? '', 'http://localhost');
    const token = searchParams.get('token');

    if (!token) {
      client.close(4401, 'Unauthorized');
      return;
    }
    try {
      this.jwtService.verify(token);
    } catch {
      client.close(4401, 'Unauthorized');
    }
  }

  // Two stacked decorators rather than @OnEvent(['trade.tick', 'trade.closed']):
  // this app's EventEmitterModule uses the default (non-wildcard) emitter, and
  // without wildcard mode eventemitter2's .on() doesn't treat an array as
  // "subscribe to each of these events" — it coerces the array to the string
  // "trade.tick,trade.closed" and registers under that single bogus key, so
  // the listener silently never matches anything actually emitted.
  @OnEvent('trade.tick')
  @OnEvent('trade.closed')
  broadcast(event: MarketEvent): void {
    const payload = JSON.stringify(event);
    for (const client of this.server.clients) {
      if (client.readyState === WebSocket.OPEN) client.send(payload);
    }
  }
}
