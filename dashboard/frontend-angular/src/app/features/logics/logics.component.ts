import { Component, OnInit, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ApiService } from '../../core/services/api.service';
import { ToastService } from '../../core/services/toast.service';
import { Logic } from '../../core/models';
import { LogicModalComponent } from './logic-modal/logic-modal.component';

/**
 * Route: /logics (admin only) — port of logics.html / js/logics.js.
 */
@Component({
  selector: 'app-logics',
  standalone: true,
  imports: [CommonModule, LogicModalComponent],
  templateUrl: './logics.component.html',
  styleUrl: './logics.component.css',
})
export class LogicsComponent implements OnInit {
  private api = inject(ApiService);
  private toast = inject(ToastService);

  logics: Logic[] = [];
  loading = true;
  loadError = '';

  modalOpen = false;
  editingLogic: Logic | null = null;

  ngOnInit(): void {
    this.loadLogics();
  }

  loadLogics(): void {
    this.loading = true;
    this.loadError = '';
    this.api.getLogics().subscribe({
      next: (res) => {
        this.loading = false;
        this.logics = res.logics || [];
      },
      error: (err) => {
        this.loading = false;
        this.loadError = err?.message || 'Failed to load logics.';
      },
    });
  }

  openAdd(): void {
    this.editingLogic = null;
    this.modalOpen = true;
  }

  openEdit(logic: Logic): void {
    this.editingLogic = logic;
    this.modalOpen = true;
  }

  onSaved(): void {
    this.modalOpen = false;
    this.loadLogics();
  }

  deleteLogic(logic: Logic): void {
    if (!confirm(`Delete logic "${logic.logic_name}"? This cannot be undone.`)) return;

    this.api.deleteLogic(logic.id).subscribe({
      next: () => {
        this.toast.success('Logic deleted.');
        this.loadLogics();
      },
      error: (err) => this.toast.error(err?.message || 'Failed to delete logic.'),
    });
  }
}
