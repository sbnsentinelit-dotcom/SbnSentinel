import { FlowTable } from './PatientFlowLayout';

export type Evidence = {
  clinic_id: string;
  total: number;
  actions: Array<{ action_id: string; action_type: string; status: string; created_at: string }>;
};

const recordedTime = new Intl.DateTimeFormat('en-GB', {
  day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', timeZone: 'UTC',
});

function displayLabel(code: string) {
  const words = code.replaceAll('_', ' ').toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function statusColor(status: string) {
  if (status === 'COMPLETED' || status === 'SENT') return 'bg-emerald-500/20 text-emerald-300';
  if (status === 'NO_ANSWER') return 'bg-orange-500/20 text-orange-300';
  if (status === 'FAILED') return 'bg-red-500/20 text-red-300';
  return 'bg-white/10 text-white/80';
}

export function VisitAuditView({ data, clinicName }: { data: Evidence; clinicName?: string }) {
  return (
    <div className="animate-in fade-in duration-500 max-w-[1600px] mx-auto space-y-8">
      <div className="flex flex-col md:flex-row md:items-end justify-between gap-4">
        <h2 className="text-3xl font-extrabold text-white mb-1">Patient Flow</h2>
        {clinicName && <p className="text-sm font-semibold text-white/70">{clinicName}</p>}
      </div>
      <dl className="grid grid-cols-2 gap-4">
        {[['Visits in scope', data.total], ['Actions shown', data.actions.length]].map(([label, value]) => (
          <div key={label} className="bg-white/5 border border-white/10 p-4 rounded-[20px]">
            <dt className="text-[10px] text-white/50 uppercase font-bold tracking-wider">{label}</dt>
            <dd className="text-2xl font-black text-white mt-0.5 tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      <FlowTable title="Visit action history">
        <thead>
          <tr className="border-b border-white/10 text-[11px] uppercase text-white/70">
            {['Action', 'Status', 'Recorded (UTC)'].map(label => (
              <th key={label} scope="col" className="pb-4 font-extrabold tracking-wider px-2">{label}</th>
            ))}
          </tr>
        </thead>
        <tbody className="text-sm font-semibold text-white">
          {data.actions.map(action => {
            // Patient Flow stores legacy timezone-less action timestamps in UTC.
            const instant = new Date(/(Z|[+-]\d{2}:\d{2})$/i.test(action.created_at)
              ? action.created_at : action.created_at + 'Z');
            return (
              <tr key={action.action_id} className="border-b border-white/5 last:border-0">
                <td className="py-4 px-2">{displayLabel(action.action_type)}</td>
                <td className="py-4 px-2">
                  <span className={['inline-block whitespace-nowrap rounded-[8px] px-2 py-1 text-xs font-bold', statusColor(action.status)].join(' ')}>
                    {displayLabel(action.status)}
                  </span>
                </td>
                <td className="py-4 px-2 text-white/70 tabular-nums">
                  {Number.isNaN(instant.getTime()) ? 'Unavailable' : <time dateTime={instant.toISOString()}>{recordedTime.format(instant)}</time>}
                </td>
              </tr>
            );
          })}
          {!data.actions.length && (
            <tr><td colSpan={3} className="py-12 text-center text-sm font-bold text-white/50">No visit actions recorded.</td></tr>
          )}
        </tbody>
      </FlowTable>
    </div>
  );
}
