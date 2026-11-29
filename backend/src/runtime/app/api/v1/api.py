from app.api.v1.endpoints import outcomes
from fastapi import APIRouter, Depends
# Import subsystem routers here when created
from app.api.v1.endpoints import runtime, history
from app.api.v1.endpoints import organizations, notifications
from app.api.v1.endpoints import reality_connectors, signals, auth, insurance, audit, settings, encounters, super_admin, billing, clinics, pasme, pipeline, health, decisions, actions, decision_basis, action_lifecycle, financial_reports, patients, patient_flow, severity


from app.models.user import UserRole
from app.api.deps import get_current_user, RoleChecker
api_router = APIRouter()
# Register Phase 2 Subsystems
# Auth is public
api_router.include_router(auth.router, prefix="/auth", tags=["00_Authentication"])

# JWKS public endpoint
# All other routes protected by SIAME Default Deny (Must be logged in)
protected = [Depends(get_current_user)]

api_router.include_router(reality_connectors.router,
                          prefix="/reality",
                          tags=["000_Reality_Connectors"],
                          # Connections are managed by administrators, inside their own scope (MS-001).
                          dependencies=[Depends(RoleChecker([UserRole.CLINIC_ADMINISTRATOR.value,
                                                             UserRole.ORGANIZATION_ADMINISTRATOR.value,
                                                             UserRole.SYSTEM_ADMINISTRATOR.value]))])
api_router.include_router(
    signals.router,
    prefix="/signals",
    tags=["001_Signal_Layer"],
    dependencies=protected)
# Live signal stream: authenticated inside the endpoint with the session token (query parameter).
api_router.include_router(
    signals.ws_router,
    prefix="/signals",
    tags=["001_Signal_Layer"])
api_router.include_router(
    insurance.router,
    prefix="/insurance",
    tags=["002_Insurance_Eligibility"],
    dependencies=protected)
api_router.include_router(
    audit.router,
    prefix="/audit",
    tags=["003_Audit_Trails"],
    dependencies=protected)
api_router.include_router(
    settings.router,
    prefix="/settings",
    tags=["Settings"],
    dependencies=protected)
api_router.include_router(
    health.router,
    prefix="/health",
    tags=["Health & Diagnostics"])
api_router.include_router(
    runtime.router,
    prefix="/health",
    tags=["Runtime Status"])

api_router.include_router(
    encounters.router,
    prefix="/encounters",
    tags=["005_Patient_Encounters"],
    dependencies=protected)
api_router.include_router(
    patient_flow.router,
    prefix="/patient-flow",
    tags=["005_Patient_Flow"],
    dependencies=protected)

# Severity checks for the billing dashboard demo (review capacity and payer filing risk)
api_router.include_router(
    severity.router,
    prefix="/severity",
    tags=["021_Severity_Demo"],
    dependencies=protected)

api_router.include_router(
    patients.router,
    prefix="/patients",
    tags=["005_UAE_Patients"],
    dependencies=protected)

# Super Admin requires specific role
api_router.include_router(super_admin.router,
                          prefix="/super-admin",
                          tags=["006_Super_Admin"],
                          dependencies=[Depends(RoleChecker([UserRole.SYSTEM_ADMINISTRATOR.value]))])
api_router.include_router(pasme.router, prefix="/pasme", tags=["009_PASME"])

api_router.include_router(billing.provider_router, prefix="/billing", tags=["007_Billing"])
api_router.include_router(
    billing.router,
    prefix="/billing",
    tags=["007_Billing"],
    dependencies=protected)
api_router.include_router(
    clinics.router,
    prefix="/clinics",
    tags=["008_Clinics"],
    dependencies=protected)
# MS-001: organization lifecycle and the per-user notification inbox
api_router.include_router(
    organizations.router,
    prefix="/organizations",
    tags=["008_Organizations"],
    dependencies=protected)
api_router.include_router(
    notifications.router,
    prefix="/notifications",
    tags=["009_Notifications"],
    dependencies=protected)
api_router.include_router(
    financial_reports.router,
    prefix="/financial-reports",
    tags=["010_Financial_Reports"],
    dependencies=protected)

# SES-002: Event Processing Pipeline
api_router.include_router(
    pipeline.router,
    prefix="/pipeline",
    tags=["010_SES002_Event_Pipeline"],
    dependencies=protected)

# SESR-005: Governed Human Decisions
api_router.include_router(
    decisions.router,
    prefix="/decisions",
    tags=["011_SESR005_Decisions"],
    dependencies=protected)

# SESR-006: Governed Operational Actions
api_router.include_router(
    actions.router,
    prefix="/actions",
    tags=["012_SESR006_Actions"],
    dependencies=protected)

# D6.4: Action Lifecycle Read Contract (additional routes under /actions)
api_router.include_router(
    action_lifecycle.router,
    prefix="/actions",
    tags=["015_D6_ActionLifecycle"],
    dependencies=protected)

# SESR-007: Governed Operational Outcomes
api_router.include_router(
    outcomes.router,
    prefix="/outcomes",
    tags=["013_SESR007_Outcomes"],
    dependencies=protected)


# D4 — Decision Basis Read-Only Projection
api_router.include_router(
    decision_basis.router,
    prefix="/decision-basis",
    tags=["014_D4_DecisionBasis"],
    dependencies=protected)

# D8 - History & Reproducibility Read Contract
api_router.include_router(
    history.router,
    prefix="/history",
    tags=["016_D8_History"],
    dependencies=protected)


@api_router.get("/health")
def health_check():
    return {"status": "SBN Sentinel Core is running", "phase": 2}
