import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { firstValueFrom } from 'rxjs';
import { PlaceTradeRequest, Trade } from '../models/trade.model';
import { InstrumentConfig } from '../models/instrument-config.model';

@Injectable({ providedIn: 'root' })
export class TradeService {
  constructor(private readonly http: HttpClient) {}

  getDefaultInstrument(): Promise<InstrumentConfig> {
    return firstValueFrom(this.http.get<InstrumentConfig>('/api/instruments/default'));
  }

  getCurrent(): Promise<Trade | null> {
    return firstValueFrom(this.http.get<Trade | null>('/api/trades/current'));
  }

  place(order: PlaceTradeRequest): Promise<Trade> {
    return firstValueFrom(this.http.post<Trade>('/api/trades', order));
  }

  exit(id: number): Promise<Trade> {
    return firstValueFrom(this.http.post<Trade>(`/api/trades/${id}/exit`, {}));
  }

  updateTargetStopLoss(
    id: number,
    input: { targetPoints?: number; stopLossPoints?: number }
  ): Promise<Trade> {
    return firstValueFrom(this.http.patch<Trade>(`/api/trades/${id}`, input));
  }

  exportByDate(date: string): Promise<Blob> {
    return firstValueFrom(
      this.http.get(`/api/trades/export`, { params: { date }, responseType: 'blob' })
    );
  }

  deleteClosedByDate(date: string): Promise<{ deleted: number }> {
    return firstValueFrom(
      this.http.delete<{ deleted: number }>('/api/trades', { params: { date } })
    );
  }
}
