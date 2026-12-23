import { Component, EventEmitter, Input, OnInit, Output, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { AuthService } from '../../../core/services/auth.service';
import { Logic, TradeReportOptionsAccount } from '../../../core/models';
import { TradeReportsService } from '../trade-reports.service';

export type ControlNeed = 'account' | 'logic' | 'dates' | 'date';

export interface TradeReportParams {
  valid: boolean;
  message: string;
  accountId: string;
  logicId: string;
  /** YYYYMMDD, ready to drop straight into the API path segments. */
  fromDate: string;
  toDate: string;
  /** Single as-of date (YYYYMMDD) for reports that need `date`. */
  date: string;
}

interface SavedSettings {
  account?: string;
  logic?: string;
  fromDate?: string;
  toDate?: string;
  date?: string;
}

/**
 * Shared account / logic / date-range toolbar for every Trade Reports page
 * — port of the `#trade-lifecycle-wrapper` controls + header.js's
 * load()/onControlsChange()/populateLogicDropdown(). Each report declares
 * which of the three pickers it needs (Allocation by Logic only needs
 * `logic`, Allocation by Account only needs `account`, the rest need all
 * three) and gets a fully-formed, YYYYMMDD-ready `TradeReportParams` any
 * time the selection changes or "Refresh" is clicked.
 */
@Component({
  selector: 'app-trade-report-controls',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './trade-report-controls.component.html',
  styleUrl: './trade-report-controls.component.css',
})
export class TradeReportControlsComponent implements OnInit {
  @Input() needs: ControlNeed[] = ['account', 'logic', 'dates'];
  @Output() paramsChange = new EventEmitter<TradeReportParams>();

  private tradeReports = inject(TradeReportsService);
  private auth = inject(AuthService);

  loading = true;
  loadError = '';

  accounts: TradeReportOptionsAccount[] = [];
  allLogics: Logic[] = [];
  logicsForAccount: Logic[] = [];

  accountId = '';
  logicId = '';
  fromDate = '';
  toDate = '';
  date = '';

  get needsAccount(): boolean {
    return this.needs.includes('account');
  }
  get needsLogic(): boolean {
    return this.needs.includes('logic');
  }
  get needsDates(): boolean {
    return this.needs.includes('dates');
  }
  get needsDate(): boolean {
    return this.needs.includes('date');
  }

  ngOnInit(): void {
    this.tradeReports.getOptions().subscribe({
      next: (opts) => {
        this.loading = false;
        this.accounts = opts.accounts || [];
        this.allLogics = opts.logics || [];

        if (this.accounts.length === 0) {
          this.emitInvalid('No account holders configured.');
          return;
        }

        const saved = this.loadSettings();
        this.accountId = saved.account && this.accounts.some((a) => a.account_id === saved.account)
          ? saved.account
          : this.accounts[0].account_id;

        this.refreshLogicsForAccount(saved.logic);

        if (saved.fromDate) this.fromDate = saved.fromDate;
        if (saved.toDate) this.toDate = saved.toDate;
        if (!this.fromDate || !this.toDate) {
          const t1 = new Date();
          t1.setDate(t1.getDate() - 1);
          const from30 = new Date(t1);
          from30.setDate(from30.getDate() - 30);
          this.toDate = t1.toISOString().split('T')[0];
          this.fromDate = from30.toISOString().split('T')[0];
        }

        this.date = saved.date || this.toDate;

        this.emitCurrent();
      },
      error: (err) => {
        this.loading = false;
        this.loadError = err?.message || 'Failed to load accounts/logics.';
      },
    });
  }

  private refreshLogicsForAccount(preferredLogicId?: string): void {
    const allMode = !this.needsAccount; // Allocation by Logic: list every logic
    this.logicsForAccount = allMode
      ? this.allLogics.slice()
      : this.allLogics.filter((l) => (l.account_ids || []).includes(this.accountId));

    if (preferredLogicId && this.logicsForAccount.some((l) => l.logic_id === preferredLogicId)) {
      this.logicId = preferredLogicId;
    } else {
      this.logicId = this.logicsForAccount[0]?.logic_id ?? '';
    }
  }

  onAccountChange(): void {
    this.refreshLogicsForAccount();
    this.onControlsChange();
  }

  onControlsChange(): void {
    this.saveSettings();
    this.emitCurrent();
  }

  refresh(): void {
    this.emitCurrent();
  }

  private emitCurrent(): void {
    if (this.needsAccount && !this.accountId) {
      this.emitInvalid('No account holders configured.');
      return;
    }
    if (this.needsLogic && !this.logicId) {
      const message = this.needsAccount ? 'This account has no logic mapped to it.' : 'No logics configured.';
      this.emitInvalid(message);
      return;
    }
    if (this.needsDates && (!this.fromDate || !this.toDate)) {
      this.emitInvalid('Select a date range.');
      return;
    }
    if (this.needsDate && !this.date) {
      this.emitInvalid('Select a date.');
      return;
    }

    this.paramsChange.emit({
      valid: true,
      message: '',
      accountId: this.accountId,
      logicId: this.logicId,
      fromDate: (this.fromDate || '').replace(/-/g, ''),
      toDate: (this.toDate || '').replace(/-/g, ''),
      date: (this.date || '').replace(/-/g, ''),
    });
  }

  private emitInvalid(message: string): void {
    this.paramsChange.emit({ valid: false, message, accountId: '', logicId: '', fromDate: '', toDate: '', date: '' });
  }

  private settingsKey(): string {
    return `qa_tl_${this.auth.username}`;
  }

  private saveSettings(): void {
    const settings: SavedSettings = {
      account: this.accountId,
      logic: this.logicId,
      fromDate: this.fromDate,
      toDate: this.toDate,
      date: this.date,
    };
    localStorage.setItem(this.settingsKey(), JSON.stringify(settings));
  }

  private loadSettings(): SavedSettings {
    try {
      return JSON.parse(localStorage.getItem(this.settingsKey()) || '{}');
    } catch {
      return {};
    }
  }
}
