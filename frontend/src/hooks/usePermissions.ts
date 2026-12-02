'use client';
import { useEffect, useState } from 'react';
import { fetchWithAuth } from '@/utils/fetchWithAuth';

export const tabPermissions: Record<string, string> = {
  dashboard: 'dashboard.view', help: 'dashboard.view', profile: 'auth.read_user_me',
  signals: 'signals.get_historical_signals', intelligence: 'signals.get_signal_summary',
  'signals-detail': 'signals.get_historical_signals', 'patient-flow': 'patient_flow.get_patient_flow',
  'clinical-logs': 'encounters.get_all_encounters', schedule: 'patients.get_all_uae_patients',
  'team-messaging': 'pasme.websocket_chat', 'audit-logs': 'audit.get_audit_logs',
  connectors: 'reality_connectors.check_connectors_health', 'revenue-reports': 'financial_reports.get_owner_summary',
  settings: 'settings.update_settings', 'settings-general': 'settings.update_settings',
  'settings-ai': 'settings.update_settings', 'settings-integrations': 'settings.get_integrations',
  'settings-team': 'settings.get_team_members', 'settings-billing': 'billing.get_subscription',
  'settings-security': 'audit.get_audit_logs', 'settings-clinics': 'clinics.update_clinic',
  'settings-notifications': 'notifications.get_preferences',
};

export function useAuthorization() {
  const [access, setAccess] = useState<{grants: Set<string> | null; archivedOrg: string | null}>({grants: null, archivedOrg: null});
  useEffect(() => {
    let active = true;
    let version = 0;
    async function refresh() {
      const current = ++version;
      try {
        const res = await fetchWithAuth('/api/v1/auth/permissions');
        const body = res.ok ? await res.json() : {};
        if (active && current === version) setAccess({grants: new Set(Array.isArray(body.permissions) ? body.permissions : []), archivedOrg: body.archived_org_id || null});
      } catch {
        if (active && current === version) setAccess({grants: new Set(), archivedOrg: null});
      }
    }
    void refresh();
    window.addEventListener('focus', refresh);
    const interval = window.setInterval(refresh, 30000);
    return () => {
      active = false;
      window.removeEventListener('focus', refresh);
      window.clearInterval(interval);
    };
  }, []);
  return access;
}

export function usePermissions() {
  return useAuthorization().grants;
}
