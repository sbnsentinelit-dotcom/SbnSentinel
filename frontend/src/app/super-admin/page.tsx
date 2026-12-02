'use client';
import { authStorage } from '@/utils/authStorage';

import React, { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { SuperAdminPanel } from '@/components/CommandCenter/SuperAdminPanel';
import { AccessDeniedView } from '@/components/CommandCenter/AccessDeniedView';
import { usePermissions } from '@/hooks/usePermissions';
import { signOut } from '@/utils/signOut';
import { startSessionHeartbeat } from '@/utils/sessionActivity';

export default function SuperAdminPage() {
  const router = useRouter();
  const grants = usePermissions();
  const [isLoading, setIsLoading] = useState(true);
  const [user, setUser] = useState<any>(null);

  // Activity on the screen keeps the server session alive; doing nothing still ends it on time.
  useEffect(() => startSessionHeartbeat(), []);

  useEffect(() => {
    const token = authStorage().getItem('token');
    if (grants === null) return;
    const userData = authStorage().getItem('user');

    if (!token) {
      router.replace('/');
    } else {
      setUser(JSON.parse(userData || '{}'));
      setIsLoading(false);
    }
  }, [router, grants]);

  if (isLoading || grants === null) {
    return (
      <div className="h-screen w-screen bg-[#0B1121] flex items-center justify-center">
        <div className="w-10 h-10 border-4 border-slate-700 border-t-[#EEEAFE]0 rounded-full animate-spin"></div>
      </div>
    );
  }

  if (!grants.has('super_admin.get_platform_stats')) {
    return <main className="min-h-screen bg-[#0B1121]"><AccessDeniedView onReturn={() => router.replace('/dashboard')} /></main>;
  }

  return (
    <SuperAdminPanel 
      canReadInvoices={grants.has('billing.get_invoices')}
      user={user} 
      onLogout={async () => {
        await signOut();
        router.push('/');
      }} 
    />
  );
}
