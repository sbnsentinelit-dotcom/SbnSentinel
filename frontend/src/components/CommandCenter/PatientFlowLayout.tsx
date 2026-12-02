import type { ReactNode } from 'react';

export function FlowTable({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="bg-gradient-to-br from-[var(--color-surface-raised)] to-[var(--color-surface)] border border-white/10 rounded-[24px] p-4 sm:p-8 shadow-[0_20px_50px_rgba(46,16,85,0.3)] text-white">
      <div className="flex items-center justify-between mb-6">
        <h3 className="text-base font-bold text-white">{title}</h3>
      </div>
      <div className="overflow-x-auto">
        <table aria-label={title} className="w-full text-left border-collapse">{children}</table>
      </div>
    </section>
  );
}
