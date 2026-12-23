import { Injectable, inject } from '@angular/core';
import { Observable, shareReplay } from 'rxjs';
import { ApiService } from '../../core/services/api.service';
import { TradeReportOptions } from '../../core/models';

/**
 * Thin wrapper around ApiService for the Trade Reports feature area — just
 * caches the accounts/logics options call (shared by every report's
 * controls) so switching tabs doesn't refetch it every time.
 */
@Injectable({ providedIn: 'root' })
export class TradeReportsService {
  private api = inject(ApiService);
  private options$?: Observable<TradeReportOptions>;

  getOptions(): Observable<TradeReportOptions> {
    if (!this.options$) {
      this.options$ = this.api.getTradeReportOptions().pipe(shareReplay(1));
    }
    return this.options$;
  }
}
