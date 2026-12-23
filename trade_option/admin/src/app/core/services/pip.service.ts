import { Injectable, signal } from '@angular/core';

interface DocumentPictureInPicture {
  requestWindow(options?: { width?: number; height?: number }): Promise<Window>;
  window: Window | null;
}

declare global {
  interface Window {
    documentPictureInPicture?: DocumentPictureInPicture;
  }
}

/**
 * Wraps the Document Picture-in-Picture API so a DOM node can be popped out
 * into a small always-on-top OS window that stays visible across browser
 * tabs and other apps. The PiP window shares the same JS realm as the main
 * page (unlike window.open), so Angular change detection, zone.js and RxJS
 * subscriptions on the moved node keep working untouched.
 */
@Injectable({ providedIn: 'root' })
export class PipService {
  readonly active = signal(false);

  private pipWindow: Window | null = null;
  private hostElement: HTMLElement | null = null;
  private placeholder: Comment | null = null;

  get isSupported(): boolean {
    return 'documentPictureInPicture' in window;
  }

  async open(element: HTMLElement, options: { width?: number; height?: number } = {}): Promise<void> {
    if (!this.isSupported || this.active()) return;

    const pipWindow = await window.documentPictureInPicture!.requestWindow({
      width: options.width ?? 340,
      height: options.height ?? 480,
    });

    this.copyStyles(pipWindow);

    this.placeholder = document.createComment('float-trade-placeholder');
    element.replaceWith(this.placeholder);
    pipWindow.document.body.append(element);

    this.hostElement = element;
    this.pipWindow = pipWindow;
    this.active.set(true);

    pipWindow.addEventListener('pagehide', () => this.close(), { once: true });
  }

  close(): void {
    if (!this.active()) return;

    this.placeholder?.replaceWith(this.hostElement!);
    this.pipWindow?.close();

    this.pipWindow = null;
    this.hostElement = null;
    this.placeholder = null;
    this.active.set(false);
  }

  private copyStyles(pipWindow: Window): void {
    for (const styleSheet of Array.from(document.styleSheets)) {
      try {
        const rules = Array.from(styleSheet.cssRules)
          .map((rule) => rule.cssText)
          .join('\n');
        const style = pipWindow.document.createElement('style');
        style.textContent = rules;
        pipWindow.document.head.appendChild(style);
      } catch {
        // Cross-origin stylesheets throw on cssRules access — link them instead.
        if (styleSheet.href) {
          const link = pipWindow.document.createElement('link');
          link.rel = 'stylesheet';
          link.href = styleSheet.href;
          pipWindow.document.head.appendChild(link);
        }
      }
    }
    pipWindow.document.body.style.margin = '0';
  }
}
