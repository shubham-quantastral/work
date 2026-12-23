import { Injectable, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';
import { AppConfigService } from '../config/app-config.service';
import {
  AccountHolder,
  AllocationResponse,
  CashHoldingsResponse,
  ClosedTradesResponse,
  DataRow,
  HoldingPeriodResponse,
  Logic,
  PeriodPnlResponse,
  TradeReportOptions,
  UserProfile,
} from '../models';

/**
 * One-to-one port of the old js/api.js `ApiService` — every method here
 * maps to the same backend endpoint. Auth headers / 401 handling now live
 * in core/interceptors/auth.interceptor.ts instead of being inlined here.
 */
@Injectable({ providedIn: 'root' })
export class ApiService {
  private http = inject(HttpClient);
  private config = inject(AppConfigService);

  private get base(): string {
    return this.config.apiBaseUrl;
  }

  getProfile(): Observable<UserProfile> {
    return this.http.get<UserProfile>(`${this.base}/auth/me/`);
  }

  getFeatureData(featureKey: string, accountId: string, dateStr: string): Observable<{ data: DataRow[] }> {
    return this.http.get<{ data: DataRow[] }>(
      `${this.base}/data/${featureKey}/?accounts=${accountId}&date=${dateStr}`,
    );
  }

  // ---------------------------------------------------------------
  // Admin API — Account Holders / Logics CRUD
  // ---------------------------------------------------------------

  getAccountHolders(): Observable<{ account_holders: AccountHolder[] }> {
    return this.http.get<{ account_holders: AccountHolder[] }>(`${this.base}/data/admin/account-holders/`);
  }

  createAccountHolder(accountHolderName: string, accountId: string, broker: string): Observable<AccountHolder> {
    return this.http.post<AccountHolder>(`${this.base}/data/admin/account-holders/`, {
      account_holder_name: accountHolderName,
      account_id: accountId,
      broker,
    });
  }

  updateAccountHolder(holderId: string, fields: Partial<AccountHolder>): Observable<AccountHolder> {
    return this.http.put<AccountHolder>(
      `${this.base}/data/admin/account-holders/${encodeURIComponent(holderId)}/`,
      fields,
    );
  }

  deleteAccountHolder(holderId: string): Observable<void> {
    return this.http.delete<void>(`${this.base}/data/admin/account-holders/${encodeURIComponent(holderId)}/`);
  }

  getLogics(): Observable<{ logics: Logic[] }> {
    return this.http.get<{ logics: Logic[] }>(`${this.base}/data/admin/logics/`);
  }

  createLogic(logicId: string, logicName: string, description: string, accountIds: string[]): Observable<Logic> {
    return this.http.post<Logic>(`${this.base}/data/admin/logics/`, {
      logic_id: logicId,
      logic_name: logicName,
      description,
      account_ids: accountIds,
    });
  }

  updateLogic(docId: string, fields: Partial<Logic>): Observable<Logic> {
    return this.http.put<Logic>(`${this.base}/data/admin/logics/${encodeURIComponent(docId)}/`, fields);
  }

  deleteLogic(docId: string): Observable<void> {
    return this.http.delete<void>(`${this.base}/data/admin/logics/${encodeURIComponent(docId)}/`);
  }

  // ---------------------------------------------------------------
  // Trade Reports
  // ---------------------------------------------------------------

  getTradeReportOptions(): Observable<TradeReportOptions> {
    return this.http.get<TradeReportOptions>(`${this.base}/data/trade-reports/options/`);
  }

  getClosedTrades(accountId: string, logicId: string, fromDate: string, toDate: string): Observable<ClosedTradesResponse> {
    return this.http.get<ClosedTradesResponse>(
      `${this.base}/data/trade-reports/closed-trades/${encodeURIComponent(accountId)}/${encodeURIComponent(logicId)}/${fromDate}/${toDate}/`,
    );
  }

  getHoldingPeriod(accountId: string, logicId: string, fromDate: string, toDate: string): Observable<HoldingPeriodResponse> {
    return this.http.get<HoldingPeriodResponse>(
      `${this.base}/data/trade-reports/holding-period/${encodeURIComponent(accountId)}/${encodeURIComponent(logicId)}/${fromDate}/${toDate}/`,
    );
  }

  getPnlRange(accountId: string, logicId: string, fromDate: string, toDate: string): Observable<PeriodPnlResponse> {
    return this.http.get<PeriodPnlResponse>(
      `${this.base}/data/trade-reports/period-pnl/${encodeURIComponent(accountId)}/${encodeURIComponent(logicId)}/${fromDate}/${toDate}/`,
    );
  }

  getAllocationByLogic(logicId: string): Observable<AllocationResponse> {
    return this.http.get<AllocationResponse>(
      `${this.base}/data/trade-reports/allocation/by-logic/${encodeURIComponent(logicId)}/`,
    );
  }

  getAllocationByAccount(accountId: string): Observable<AllocationResponse> {
    return this.http.get<AllocationResponse>(
      `${this.base}/data/trade-reports/allocation/by-account/${encodeURIComponent(accountId)}/`,
    );
  }

  getCashHoldings(date: string): Observable<CashHoldingsResponse> {
    return this.http.get<CashHoldingsResponse>(`${this.base}/data/trade-reports/cash-holdings/${date}/`);
  }
}
