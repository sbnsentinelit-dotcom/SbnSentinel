'use client';
import React, { useEffect, useState } from 'react';
import { fetchWithAuth } from '@/utils/fetchWithAuth';

type Evidence = { clinic_id: string; total: number; actions: Array<{action_id: string; action_type: string; status: string; created_at: string}> };

export function VisitAuditView({ clinic }: { clinic: string }) {
  const [data, setData] = useState<Evidence | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!clinic) return;
    let active = true;
    fetchWithAuth('/api/v1/patient-flow?clinic_id=' + encodeURIComponent(clinic))
      .then(r => r.json()).then(rows => { if (active) setData(rows); })
      .catch(() => { if (active) setFailed(true); });
    return () => { active = false; };
  }, [clinic]);
  return <section className="space-y-3"><h2 className="text-xl font-bold">Visit action history</h2>
    {failed ? <p role="alert">Visit history unavailable.</p> : !clinic ? <p>Select a clinic to review visits.</p> : data ?
      <><p>Visits in scope · {data.total}</p>
        {data.actions.length ? <table><thead><tr><th>Action</th><th>Status</th><th>Recorded</th></tr></thead>
          <tbody>{data.actions.map(a => <tr key={a.action_id}><td>{a.action_type}</td><td>{a.status}</td>
          <td>{new Date(a.created_at).toLocaleString()}</td></tr>)}</tbody></table> : <p>No visit actions recorded.</p>}</> :
      <p>Loading visit history…</p>}
  </section>;
}
