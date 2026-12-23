import { Component, EventEmitter, Input, Output, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormBuilder, ReactiveFormsModule } from '@angular/forms';
import { AuthService } from '../../../core/services/auth.service';
import { ToastService } from '../../../core/services/toast.service';

/**
 * Change-password modal — port of the "Settings" modal that lived inline
 * in dashboard.html, driven by submitChangePassword()/validatePasswordMatch()
 * in the old js/auth.js.
 */
@Component({
  selector: 'app-settings-modal',
  standalone: true,
  imports: [CommonModule, ReactiveFormsModule],
  templateUrl: './settings-modal.component.html',
  styleUrl: './settings-modal.component.css',
})
export class SettingsModalComponent {
  @Input() open = false;
  @Output() closed = new EventEmitter<void>();

  private fb = inject(FormBuilder);
  private auth = inject(AuthService);
  private toast = inject(ToastService);

  form = this.fb.nonNullable.group({
    oldPassword: [''],
    newPassword: [''],
    confirmPassword: [''],
  });

  saving = signal(false);
  oldPasswordError = signal('');

  get newHint(): { text: string; ok: boolean } | null {
    const val = this.form.controls.newPassword.value;
    if (!val) return null;
    if (val.length < 8) return { text: 'Password must be at least 8 characters', ok: false };
    return { text: '✓ Good password length', ok: true };
  }

  get confirmHint(): { text: string; ok: boolean } | null {
    const confirm = this.form.controls.confirmPassword.value;
    if (!confirm) return null;
    const match = confirm === this.form.controls.newPassword.value;
    return match ? { text: '✓ Passwords match', ok: true } : { text: 'Passwords do not match', ok: false };
  }

  close(): void {
    this.form.reset({ oldPassword: '', newPassword: '', confirmPassword: '' });
    this.oldPasswordError.set('');
    this.saving.set(false);
    this.closed.emit();
  }

  submit(): void {
    const { oldPassword, newPassword, confirmPassword } = this.form.getRawValue();
    this.oldPasswordError.set('');

    if (!oldPassword) {
      this.oldPasswordError.set('Please enter your current password');
      return;
    }
    if (newPassword.length < 8) {
      this.toast.error('New password must be at least 8 characters.');
      return;
    }
    if (newPassword !== confirmPassword) {
      this.toast.error('New passwords do not match.');
      return;
    }

    this.saving.set(true);
    this.auth.changePassword(oldPassword, newPassword, confirmPassword).subscribe({
      next: () => {
        this.toast.success('✓ Password changed successfully! Please log in again.');
        this.close();
        // New password invalidates the old JWT — log out after a moment.
        setTimeout(() => this.auth.logout(), 2500);
      },
      error: (err) => {
        const message = err?.message || 'Failed to change password.';
        if (message.toLowerCase().includes('current')) {
          this.oldPasswordError.set(message);
        } else {
          this.toast.error(message);
        }
        this.saving.set(false);
      },
    });
  }
}
