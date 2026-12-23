import { Component, EventEmitter, Input, OnChanges, Output, SimpleChanges, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormBuilder, ReactiveFormsModule } from '@angular/forms';
import { ApiService } from '../../../core/services/api.service';
import { ToastService } from '../../../core/services/toast.service';
import { AccountHolder, Logic } from '../../../core/models';

/**
 * Add/Edit Logic modal — port of #logic-modal + submitLogicForm() /
 * the accounts multi-select dropdown from the old logics.html / js/logics.js.
 */
@Component({
  selector: 'app-logic-modal',
  standalone: true,
  imports: [CommonModule, ReactiveFormsModule],
  templateUrl: './logic-modal.component.html',
  styleUrl: './logic-modal.component.css',
})
export class LogicModalComponent implements OnChanges {
  @Input() open = false;
  @Input() logic: Logic | null = null;
  @Output() saved = new EventEmitter<void>();
  @Output() closed = new EventEmitter<void>();

  private fb = inject(FormBuilder);
  private api = inject(ApiService);
  private toast = inject(ToastService);

  form = this.fb.nonNullable.group({
    logicId: [''],
    logicName: [''],
    description: [''],
  });

  saving = signal(false);
  accountsMenuOpen = signal(false);
  accountHolders: AccountHolder[] = [];
  accountHoldersLoading = signal(false);
  selectedAccountIds: string[] = [];

  get isEdit(): boolean {
    return !!this.logic;
  }

  ngOnChanges(changes: SimpleChanges): void {
    if (changes['open'] && this.open) {
      this.form.setValue({
        logicId: this.logic?.logic_id ?? '',
        logicName: this.logic?.logic_name ?? '',
        description: this.logic?.description ?? '',
      });
      this.selectedAccountIds = [...(this.logic?.account_ids ?? [])];
      this.accountsMenuOpen.set(false);
      this.saving.set(false);
      this.loadAccountHolders();
    }
  }

  private loadAccountHolders(): void {
    if (this.accountHolders.length > 0) return;
    this.accountHoldersLoading.set(true);
    this.api.getAccountHolders().subscribe({
      next: (res) => {
        this.accountHoldersLoading.set(false);
        this.accountHolders = res.account_holders || [];
      },
      error: (err) => {
        this.accountHoldersLoading.set(false);
        this.toast.error(err?.message || 'Failed to load account holders.');
      },
    });
  }

  toggleMenu(): void {
    this.accountsMenuOpen.update((v) => !v);
  }

  isAccountSelected(accountId: string): boolean {
    return this.selectedAccountIds.includes(accountId);
  }

  toggleAccount(accountId: string): void {
    this.selectedAccountIds = this.isAccountSelected(accountId)
      ? this.selectedAccountIds.filter((id) => id !== accountId)
      : [...this.selectedAccountIds, accountId];
  }

  selectAllAccounts(): void {
    this.selectedAccountIds = this.accountHolders.map((h) => h.account_id);
  }

  clearAllAccounts(): void {
    this.selectedAccountIds = [];
  }

  submit(): void {
    const { logicId, logicName, description } = this.form.getRawValue();
    const trimmedId = logicId.trim();
    const trimmedName = logicName.trim();
    const accountIds = [...this.selectedAccountIds];

    if (!trimmedId || !trimmedName) {
      this.toast.error('Logic ID and Logic Name are required.');
      return;
    }
    if (accountIds.length === 0) {
      this.toast.error('Select at least one account.');
      return;
    }

    this.saving.set(true);
    const request = this.logic
      ? this.api.updateLogic(this.logic.id, {
          logic_id: trimmedId,
          logic_name: trimmedName,
          description,
          account_ids: accountIds,
        })
      : this.api.createLogic(trimmedId, trimmedName, description, accountIds);

    request.subscribe({
      next: () => {
        this.toast.success(this.logic ? 'Logic updated.' : 'Logic added.');
        this.saving.set(false);
        this.saved.emit();
      },
      error: (err) => {
        this.toast.error(err?.message || 'Failed to save logic.');
        this.saving.set(false);
      },
    });
  }

  cancel(): void {
    this.closed.emit();
  }
}
