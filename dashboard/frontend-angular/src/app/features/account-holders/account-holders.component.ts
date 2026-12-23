import { Component, OnInit, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ApiService } from '../../core/services/api.service';
import { ToastService } from '../../core/services/toast.service';
import { AccountHolder } from '../../core/models';
import { HolderModalComponent } from './holder-modal/holder-modal.component';

/**
 * Route: /account-holders (admin only) — port of account-holders.html /
 * js/account-holders.js. Rendered inside DashboardLayoutComponent, so the
 * sidebar (nav + logout) is already present; this page only owns its own
 * table + add/edit modal.
 */
@Component({
  selector: 'app-account-holders',
  standalone: true,
  imports: [CommonModule, HolderModalComponent],
  templateUrl: './account-holders.component.html',
  styleUrl: './account-holders.component.css',
})
export class AccountHoldersComponent implements OnInit {
  private api = inject(ApiService);
  private toast = inject(ToastService);

  holders: AccountHolder[] = [];
  loading = true;
  loadError = '';

  modalOpen = false;
  editingHolder: AccountHolder | null = null;

  ngOnInit(): void {
    this.loadHolders();
  }

  loadHolders(): void {
    this.loading = true;
    this.loadError = '';
    this.api.getAccountHolders().subscribe({
      next: (res) => {
        this.loading = false;
        this.holders = res.account_holders || [];
      },
      error: (err) => {
        this.loading = false;
        this.loadError = err?.message || 'Failed to load account holders.';
      },
    });
  }

  openAdd(): void {
    this.editingHolder = null;
    this.modalOpen = true;
  }

  openEdit(holder: AccountHolder): void {
    this.editingHolder = holder;
    this.modalOpen = true;
  }

  onSaved(): void {
    this.modalOpen = false;
    this.loadHolders();
  }

  deleteHolder(holder: AccountHolder): void {
    if (!confirm(`Delete account holder "${holder.account_holder_name}"? This cannot be undone.`)) return;

    this.api.deleteAccountHolder(holder.id).subscribe({
      next: () => {
        this.toast.success('Account holder deleted.');
        this.loadHolders();
      },
      error: (err) => this.toast.error(err?.message || 'Failed to delete account holder.'),
    });
  }
}
