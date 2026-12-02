import { useEffect, useRef, useState, type ReactNode } from 'react';
import { ApiError, fetchWithAuth } from '@/utils/fetchWithAuth';
import { FlowSnapshot, isQueueSnapshot } from '@/utils/patientFlow';
import { PatientFlowView } from './PatientFlowView';
import { Evidence, VisitAuditView } from './VisitAuditView';

function isEvidence(value: unknown): value is Evidence {
  if (!value || typeof value !== 'object') return false;
  const row = value as Record<string, unknown>;
  return row.projection === 'audit_summary' && typeof row.total === 'number' && Array.isArray(row.actions)
    && row.actions.every(action => action && ['action_id', 'action_type', 'status', 'created_at']
      .every(field => typeof action[field] === 'string'));
}

export function PatientFlowScreen({ clinic, grants, clinicSelector }: { clinic: string; grants: ReadonlySet<string>; clinicSelector?: ReactNode }) {
  const viewPreference = useRef<"queue" | "directory" | null>(null);
  const [result, setResult] = useState<FlowSnapshot | Evidence | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    async function read() {
      try {
        const response = await fetchWithAuth('/api/v1/patient-flow?clinic_id=' + encodeURIComponent(clinic));
        if (!response.ok) throw new Error();
        const data = await response.json();
        if (data?.clinic_id !== clinic || (!isQueueSnapshot(data) && !isEvidence(data))) throw new Error();
        if (active) { setResult(data); setError(''); }
      } catch (cause) {
        if (active) {
          setResult(null);
          setError(cause instanceof ApiError && cause.status === 403
            ? 'You do not have permission to view Patient Flow for this clinic.'
            : 'Visit data unavailable.');
        }
      }
    }
    void read();
    return () => { active = false; };
  }, [clinic, grants]);
  if (error) return <>{clinicSelector}<p role="alert">{error}</p></>;
  if (!result) return <>{clinicSelector}<p>Loading visits…</p></>;
  return isEvidence(result) ? <VisitAuditView data={result} clinicSelector={clinicSelector} /> : <PatientFlowView key={JSON.stringify([...grants].sort())} grants={grants} initialFlow={result} clinicSelector={clinicSelector} viewPreference={viewPreference} />;
}
