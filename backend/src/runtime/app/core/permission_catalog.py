"""MS-002 approved initial grants. Runtime decisions read persisted assignments and grants."""
from app.models.user import UserRole

PLATFORM = UserRole.SYSTEM_ADMINISTRATOR.value
ORG = UserRole.ORGANIZATION_ADMINISTRATOR.value
CLINIC = UserRole.CLINIC_ADMINISTRATOR.value
OPS = UserRole.OPERATIONS_MANAGER.value
PRACTICE = UserRole.PRACTICE_MANAGER.value
STAFF = UserRole.STAFF_USER.value
AUDITOR = UserRole.READ_ONLY_AUDITOR.value
UNASSIGNED = UserRole.UNASSIGNED.value

# Each mounted operation has its own revocable grant. Identity protocols have separate proofs.
PUBLIC = {
    "api.health_check",
    "auth.accept_invite",
    "auth.forgot_password",
    "auth.initiate_registration",
    "auth.invitation_details",
    "auth.login_access_token",
    "auth.password_policy",
    "auth.register_user",
    "auth.reset_password",
    "billing.razorpay_webhook",
    "jwks.jwks_endpoint",
    "main.root",
}

# Every change here requires a matching Alembic revision for existing deployments.
GROUPS = (
    # Create action for a named target clinic (grant matrix: OA, CA, OM)
    ((ORG, CLINIC, OPS,), (
        "actions.create_operational_action",
    )),
    # Execute a recorded action and record its outcome (grant matrix: OA, CA, OM)
    ((ORG, CLINIC, OPS,), (
        "actions.execute_operational_action",
    )),
    # Record a human decision on a recommendation
    ((ORG, CLINIC,), (
        "decisions.record_human_decision",
    )),
    # Read decision basis, recommendation, lifecycle, outcome and history
    ((PLATFORM, ORG, CLINIC, OPS, AUDITOR,), (
        "action_lifecycle.get_action_lifecycle",
        "decision_basis.get_decision_basis",
        "decisions.get_recommendation_review",
        "history.get_historical_journey",
        "history.get_historical_recommendation",
        "history.get_reproduction",
        "outcomes.get_outcome_by_action",
    )),
    # View revenue, daily receipts and financial reports (PM own clinic, RA own organization)
    ((PLATFORM, ORG, CLINIC, PRACTICE, AUDITOR,), (
        "encounters.get_revenue_overview",
        "financial_reports.get_ageing",
        "financial_reports.get_claim_register",
        "financial_reports.get_completeness",
        "financial_reports.get_daily_receipts",
        "financial_reports.get_denials",
        "financial_reports.get_owner_summary",
        "financial_reports.get_payer_summary",
        "financial_reports.get_reconciliation",
        "financial_reports.get_unpaid_lines",
    )),
    # Create financial report snapshot
    ((ORG, CLINIC, PRACTICE,), (
        "financial_reports.create_report_snapshot",
    )),
    # Export report or encounter billing CSV
    ((ORG, CLINIC, PRACTICE,), (
        "encounters.export_encounters",
        "financial_reports.download_snapshot_csv",
    )),
    # View subscription, invoice history and saved invoice PDF
    ((PLATFORM, ORG,), (
        "billing.download_invoice",
        "billing.get_invoices",
        "billing.get_subscription",
    )),
    # Select plan, create order, verify payment or edit card reference
    ((ORG,), (
        "billing.create_order",
        "billing.select_plan",
        "billing.update_card",
        "billing.verify_payment",
    )),
    # View organization administration record and counts
    ((PLATFORM, ORG, AUDITOR,), (
        "organizations.get_organization",
        "organizations.list_organizations",
    )),
    # Create, suspend or reactivate an organization
    ((PLATFORM,), (
        "organizations.activate_organization",
        "organizations.create_organization",
        "organizations.suspend_organization",
    )),
    # Edit organization profile fields (an Organization Administrator only its own organization)
    ((PLATFORM, ORG,), (
        "organizations.update_organization",
    )),
    # Review unresolved historical ownership
    ((PLATFORM,), (
        "organizations.ownership_review",
    )),
    # Read clinic directory and operational context
    ((PLATFORM, ORG, CLINIC, OPS, PRACTICE, STAFF, AUDITOR,), (
        "clinics.get_clinic",
        "clinics.get_clinics",
    )),
    # Create clinic, deactivate or reactivate clinic
    ((PLATFORM, ORG,), (
        "clinics.create_clinic",
        "clinics.set_clinic_status",
    )),
    # Edit clinic details
    ((PLATFORM, ORG, CLINIC,), (
        "clinics.update_clinic",
    )),
    # View team and assignable roles
    ((PLATFORM, ORG, CLINIC,), (
        "settings.assignable_roles",
        "settings.get_team_members",
    )),
    # Invite, resend invite, change member role or clinic, admin reset, deactivate or reactivate
    ((PLATFORM, ORG, CLINIC,), (
        "settings.admin_reset_password",
        "settings.invite_team_member",
        "settings.reactivate_team_member",
        "settings.resend_invitation",
        "settings.revoke_team_member",
        "settings.update_team_member",
    )),
    # Read display settings needed for an allowed screen
    ((PLATFORM, ORG, CLINIC, OPS, PRACTICE, STAFF, AUDITOR,), (
        "settings.get_settings",
    )),
    # Edit general practice, clinic and supported configuration
    ((PLATFORM, ORG, CLINIC,), (
        "settings.update_settings",
    )),
    # View connector health or sync history; configure, verify and sync connectors
    ((PLATFORM, ORG, CLINIC,), (
        "reality_connectors.check_connectors_health",
        "reality_connectors.clinic_sync_status",
        "reality_connectors.connect_new_system",
        "reality_connectors.sync_clinic",
        "reality_connectors.trigger_connector_sync",
        "reality_connectors.verify_connection",
        "settings.get_integrations",
    )),
    # Disconnect a connector
    ((PLATFORM, ORG, CLINIC,), (
        "reality_connectors.disconnect_system",
    )),
    # Manual connected-state toggle
    ((), (
        "settings.toggle_integration",
    )),
    # Read scoped notification inbox
    ((PLATFORM, ORG, CLINIC, OPS, PRACTICE, STAFF, AUDITOR,), (
        "notifications.inbox",
    )),
    # Mark own notifications and manage personal delivery preferences
    ((PLATFORM, ORG, CLINIC, OPS, PRACTICE, STAFF, AUDITOR,), (
        "notifications.get_preferences",
        "notifications.mark_all_read",
        "notifications.mark_read",
        "notifications.mark_unread",
        "notifications.save_preferences",
    )),
    # Send standalone outbound SMS reminder or executive email from Settings
    ((), (
        "settings.trigger_email_report",
        "settings.trigger_sms_reminder",
    )),
    # Read audit log, including authorization denials
    ((PLATFORM, ORG, CLINIC, AUDITOR,), (
        "audit.get_audit_logs",
    )),
    # Append an attributed administrative UI event
    ((PLATFORM, ORG, CLINIC,), (
        "audit.create_audit_log",
    )),
    # Platform overview, user admin, rules, maintenance and detailed system diagnostics
    ((PLATFORM,), (
        "health.readiness_gate",
        "health.verify_health",
        "pasme.get_all_rules",
        "pasme.get_platform_health",
        "pasme.toggle_maintenance_mode",
        "pasme.toggle_rule",
        "pipeline.get_event_trace",
        "pipeline.list_events",
        "pipeline.pipeline_health",
        "pipeline.pipeline_stats",
        "runtime.get_runtime_status",
        "super_admin.get_all_users",
        "super_admin.get_audit_logs",
        "super_admin.get_pending_approvals",
        "super_admin.get_platform_stats",
        "super_admin.invite_clinic_user",
        "super_admin.toggle_user_status",
    )),
    # Review tenant-specific clinical activity from the platform console
    ((PLATFORM,), (
        "super_admin.get_all_encounters_summary",
    )),
    # Submit a raw event for ingestion
    ((PLATFORM,), (
        "pipeline.submit_event",
    )),
    # Seed a synthetic demonstration dataset
    ((PLATFORM,), (
        "encounters.trigger_seed_dubai",
    )),
    # View signals, intelligence and live signal stream (OM own clinic, RA own organization)
    ((PLATFORM, ORG, CLINIC, OPS, AUDITOR,), (
        "signals.get_daily_signal_stats",
        "signals.get_historical_signals",
        "signals.get_signal_summary",
        "signals.websocket_endpoint",
    )),
    # Acknowledge a signal (grant matrix: OM acknowledge only)
    ((PLATFORM, ORG, CLINIC, OPS,), (
        "signals.acknowledge_signal",
    )),
    # Dismiss signal; request retrieval of linked evidence
    ((PLATFORM, ORG, CLINIC,), (
        "signals.dismiss_signal",
        "signals.retrieve_signal_evidence",
    )),
    # View clinic severity checks
    ((PLATFORM, ORG, CLINIC, OPS, AUDITOR,), (
        "severity.get_checks",
    )),
    # Open dashboard, help and permitted quick actions
    ((PLATFORM, ORG, CLINIC, OPS, PRACTICE, STAFF, AUDITOR,), (
        "dashboard.view",
        "health.session_ready",
    )),
    # Read encounter summary, patient flow and visit action history
    ((PLATFORM, ORG, CLINIC, OPS, PRACTICE, STAFF, AUDITOR,), (
        "encounters.get_encounter_summary_stats",
        "patient_flow.get_patient_flow",
        "patient_flow.get_providers",
        "patient_flow.get_visit_actions",
    )),
    # Read identifiable patient, encounter, insurance and clinical log detail
    ((PLATFORM, ORG, CLINIC, OPS, PRACTICE, STAFF,), (
        "encounters.get_all_encounters",
        "encounters.get_encounter_journey",
        "insurance.get_patient_insurance_by_ref",
        "insurance.get_patient_insurance_details",
        "patients.get_all_uae_patients",
    )),
    # Create/edit encounter, verify eligibility, update visit, call/assign room and handle flow suggestions
    ((PLATFORM, ORG, CLINIC, OPS, PRACTICE, STAFF,), (
        "encounters.create_encounter",
        "encounters.update_encounter",
        "insurance.verify_patient_eligibility",
        "patient_flow.post_room_doctor",
        "patient_flow.post_room_status",
        "patient_flow.post_suggestion_approve",
        "patient_flow.post_suggestion_dismiss",
        "patient_flow.post_visit_call",
        "patient_flow.post_visit_room",
        "patient_flow.post_visit_status",
    )),
    # Permanently delete an encounter
    ((), (
        "encounters.delete_encounter",
    )),
    # Create room, remove empty room, maintain room setup
    ((PLATFORM, ORG, CLINIC,), (
        "patient_flow.delete_room",
        "patient_flow.post_room",
    )),
    # Run synthetic insurance-card simulation
    ((PLATFORM, ORG, CLINIC, OPS, PRACTICE, STAFF,), (
        "insurance.simulate_ocr_scan",
    )),
    # Read/update own profile and manage own sessions or password
    ((PLATFORM, ORG, CLINIC, OPS, PRACTICE, STAFF, AUDITOR,), (
        "auth.change_password",
        "auth.end_session",
        "auth.list_sessions",
        "auth.logout",
        "auth.read_user_me",
        "auth.record_activity",
        "auth.session_status",
        "auth.update_me",
    )),
    # Read own effective capabilities
    ((PLATFORM, ORG, CLINIC, OPS, PRACTICE, STAFF, AUDITOR,), (
        "auth.permissions",
        "billing.finance_access",
    )),
    # Read and post authorized team conversations
    ((ORG, CLINIC, OPS, PRACTICE, STAFF,), (
        "clinic_chat.contacts",
        "clinic_chat.messages",
        "clinic_chat.inbox",
        "clinic_chat.mark_read",
        "clinic_chat.direct_message",
        "pasme.chat_rooms",
        "pasme.websocket_chat",
    )),
    ((ORG, CLINIC), ("clinic_chat.announce",)),
    # Assign a severity reviewer
    ((PLATFORM, ORG, CLINIC,), (
        "severity.assign_reviewer",
    )),
)
