import { Component, EventEmitter, Input, OnChanges, Output, SimpleChanges, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormBuilder, ReactiveFormsModule } from '@angular/forms';
import { ApiService } from '../../../core/services/api.service';
import { ToastService } from '../../../core/services/toast.service';
import { AccountHolder } from '../../../core/models';

/**
 * Add/Edit Account Holder modal — port of #holder-modal + submitHolderForm()
 * from the old account-holders.html / js/account-holders.js.
 */
@Component({
  selector: 'app-holder-modal',
  standalone: true,
  imports: [CommonModule, ReactiveFormsModule],
  templateUrl: './holder-modal.component.html',
})
export class HolderModalComponent implements OnChanges {
  @Input() open = false;
  @Input() holder: AccountHolder | null = null;
  @Output() saved = new EventEmitter<void>();
  @Output() closed = new EventEmitter<void>();

  private fb = inject(FormBuilder);
  private api = inject(ApiService);
  private toast = inject(ToastService);

  form = this.fb.nonNullable.group({
    name: [''],
    accountId: [''],
    broker: ['zerodha'],
  });

  saving = signal(false);

  get isEdit(): boolean {
    return !!this.holder;
  }

  ngOnChanges(changes: SimpleChanges): void {
    if (changes['open'] && this.open) {
      this.form.setValue({
        name: this.holder?.account_holder_name ?? '',
        accountId: this.holder?.account_id ?? '',
        broker: this.holder?.broker ?? 'zerodha',
      });
      this.saving.set(false);
    }
  }

  submit(): void {
    const { name, accountId, broker } = this.form.getRawValue();
    const trimmedName = name.trim();
    const trimmedAccountId = accountId.trim();

    if (!trimmedName || !trimmedAccountId) {
      this.toast.error('Account holder name and account ID are required.');
      return;
    }

    this.saving.set(true);
    const request = this.holder
      ? this.api.updateAccountHolder(this.holder.id, {
          account_holder_name: trimmedName,
          account_id: trimmedAccountId,
          broker,
        })
      : this.api.createAccountHolder(trimmedName, trimmedAccountId, broker);

    request.subscribe({
      next: () => {
        this.toast.success(this.holder ? 'Account holder updated.' : 'Account holder added.');
        this.saving.set(false);
        this.saved.emit();
      },
      error: (err) => {
        this.toast.error(err?.message || 'Failed to save account holder.');
        this.saving.set(false);
      },
    });
  }

  cancel(): void {
    this.closed.emit();
  }
}
