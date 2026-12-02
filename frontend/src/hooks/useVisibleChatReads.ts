import { useEffect, useRef, type RefObject } from 'react';
import { fetchWithAuth } from '@/utils/fetchWithAuth';

// Observe incoming bubbles only inside an open thread. Inbox previews never register here.
export function useVisibleChatReads(panel: RefObject<HTMLDivElement | null>, clinic: string,
  peer: number | 'clinic' | null, messages: readonly unknown[], enabled: boolean) {
  const saved = useRef(new Set<number>());
  useEffect(() => {
    const root = panel.current;
    if (!enabled || !root || peer === null || !window.IntersectionObserver) return;
    const visible = new Set<number>();
    let active = true;
    let sending = false;
    const save = async () => {
      if (!active || sending || document.visibilityState !== 'visible') return;
      const modal = document.querySelector('[aria-modal="true"]');
      if (modal && !modal.contains(root)) return;
      const ids = [...visible].filter(id => !saved.current.has(id)).slice(0, 200);
      if (!ids.length) return;
      sending = true;
      try {
        const response = await fetchWithAuth('/api/v1/pasme/chat/read?clinic_id=' + encodeURIComponent(clinic), {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({message_ids: ids, peer_id: peer === 'clinic' ? null : peer}),
        });
        if (!response.ok) return;
        ids.forEach(id => saved.current.add(id));
        window.dispatchEvent(new CustomEvent('clinic-chat-read', {detail: {clinic, ids}}));
      } catch { return; } finally { sending = false; }
      if (active) void save();
    };
    const observer = new IntersectionObserver(entries => {
      for (const entry of entries) {
        const id = Number((entry.target as HTMLElement).dataset.unreadId);
        if (entry.isIntersecting && entry.intersectionRatio > 0) visible.add(id); else visible.delete(id);
      }
      void save();
    }, { threshold: 0.01 });
    root.querySelectorAll('[data-unread-id]').forEach(el => observer.observe(el));
    const retry = window.setInterval(save, 15000);
    document.addEventListener('visibilitychange', save);
    return () => {
      active = false;
      observer.disconnect();
      window.clearInterval(retry);
      document.removeEventListener('visibilitychange', save);
    };
  }, [panel, clinic, peer, messages, enabled]);
}
