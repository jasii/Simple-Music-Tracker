import { toast } from "sonner";

/**
 * Copies text. The clipboard API only exists on HTTPS and localhost, so a
 * plain-HTTP LAN address falls back to the older copy command.
 */
export async function copyText(text: string): Promise<boolean> {
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // Refused (no permission, no focus): try the fallback.
    }
  }
  const before = document.activeElement as HTMLElement | null;
  const area = document.createElement("textarea");
  area.value = text;
  area.readOnly = true;
  area.style.position = "fixed";
  area.style.opacity = "0";
  document.body.appendChild(area);
  area.select();
  try {
    return document.execCommand("copy");
  } catch {
    return false;
  } finally {
    area.remove();
    before?.focus();
  }
}

/** Selects what an element shows, ready to be copied by hand. */
function selectText(el: Element) {
  if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) {
    el.focus();
    el.select();
    return;
  }
  const range = document.createRange();
  range.selectNodeContents(el);
  const selection = window.getSelection();
  selection?.removeAllRanges();
  selection?.addRange(range);
}

/** Copies and says so; on failure selects the visible text and says what to press. */
export async function copyWithToast(text: string, visible: Element | null) {
  if (await copyText(text)) {
    toast.success("Copied");
    return;
  }
  if (visible) selectText(visible);
  const key = /Mac|iPhone|iPad/.test(navigator.platform) ? "Cmd" : "Ctrl";
  toast.error(`Press ${key}+C to copy`);
}
