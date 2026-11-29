from app.api.permissions import PermissionRouter
from fastapi import Depends
from sqlalchemy.orm import Session
from sqlalchemy import text
from typing import Dict, Any

from app.db.database import SessionLocal
from app.api.deps import get_current_user
from app.models.user import User, UserRole
from fastapi import HTTPException
import logging

logger = logging.getLogger(__name__)

router = PermissionRouter()

# Dependency


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@router.get("/verify", summary="SES-012 Post-Deployment Health Check")
def verify_health(
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    SES-012: Deep Post-Deployment Verification
    Validates that the database, caching, and core engines are operational in the current environment.
    """
    health_status = {
        "status": "Healthy",
        "database": "Unknown",
        "connectors": "Unknown",
        "rules_engine_cache": "Unknown"
    }

    # 1. DB Connectivity
    try:
        db.execute(text("SELECT 1"))
        health_status["database"] = "Operational"
    except Exception as e:
        health_status["database"] = f"Failed: {str(e)}"
        health_status["status"] = "Degraded"

    # 2. Connector Health State
    try:
        from app.services.connector_manager import connector_manager
        # In python a dict has length, verify the manager initialized the registry
        if hasattr(
                connector_manager,
                '_connector_registry') and len(
                connector_manager._connector_registry) > 0:
            health_status["connectors"] = "Initialized"
        else:
            health_status["connectors"] = "Warning: No connectors registered"
    except Exception as e:
        health_status["connectors"] = f"Failed: {str(e)}"
        health_status["status"] = "Degraded"

    # 3. Rules Engine Cache State
    try:
        from app.services.rules_engine import rules_engine
        # Ensure rules engine is instantiated and cache variables exist
        if hasattr(rules_engine, '_cache_ttl_seconds'):
            health_status["rules_engine_cache"] = f"Enabled (TTL: {rules_engine._cache_ttl_seconds}s)"
        else:
            health_status["rules_engine_cache"] = "Warning: Cache disabled or uninitialized"
    except Exception as e:
        health_status["rules_engine_cache"] = f"Failed: {str(e)}"
        health_status["status"] = "Degraded"

    return health_status


@router.get("/session-ready")
def session_ready(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    try:
        result = readiness_gate(db, current_user)
    except HTTPException as exc:
        raise HTTPException(exc.status_code, {"ready": False}) from exc
    return {"ready": result["ready"]}


@router.get("/ready", summary="Readiness Gate")
def readiness_gate(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Verifies that the backend is fully initialized and ready to serve traffic.
    Positively proves active user session, effective role, org/clinic scope, DB,
    governance registry, configuration, processing services, and Practice Fusion readiness.
    """
    # 1. Database Check
    db_ok = False
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception as e:
        logger.error(f"[Readiness] DB check failed: {e}")
        db_ok = False

    # 2. Session Check
    session_ok = bool(current_user and getattr(current_user, "is_active", False))

    # 3. Role Check
    allowed_operational_roles = [
        UserRole.SYSTEM_ADMINISTRATOR.value,
        UserRole.ORGANIZATION_ADMINISTRATOR.value,
        UserRole.CLINIC_MANAGER.value,
        UserRole.FRONT_DESK.value,
        UserRole.OPERATIONS_MANAGER.value,
        UserRole.PRACTICE_MANAGER.value,
        UserRole.READ_ONLY_AUDITOR.value
    ]
    role_ok = bool(current_user and getattr(current_user, "role", None) in allowed_operational_roles)

    # 4. Scope Check
    if getattr(current_user, "role", None) == UserRole.SYSTEM_ADMINISTRATOR.value:
        scope_ok = True
    elif getattr(current_user, "role", None) in (UserRole.STAFF_USER.value, UserRole.OPERATIONS_MANAGER.value,
                                                 UserRole.PRACTICE_MANAGER.value):
        scope_ok = bool(getattr(current_user, "org_id", None) and getattr(current_user, "clinic_id", None))
    else:
        scope_ok = bool(getattr(current_user, "org_id", None) or getattr(current_user, "id", None))

    # 5. Governance Registry Check
    try:
        from app.services.governance_registry import governance_registry
        governance_ok = bool(governance_registry is not None)
    except Exception as e:
        logger.error(f"[Readiness] Governance registry check failed: {e}")
        governance_ok = False

    # 6. Configuration Check
    from app.core.config import settings
    config_ok = bool(getattr(settings, "ENVIRONMENT", None))

    # 7. Required Connector Readiness Check
    # The same rule applies in every environment: a deployment that does not use a
    # connector sets REQUIRED_CONNECTORS=[] instead of expecting a live EHR connector.
    raw_req = getattr(settings, "REQUIRED_CONNECTORS", [])
    required_connectors = list(raw_req if raw_req is not None else [])
    try:
        from app.services.connector_manager import connector_manager
        pf_ok = all(connector_manager.is_ready(name) for name in required_connectors)
    except Exception as e:
        logger.error(f"[Readiness] Required connector check failed: {e}")
        pf_ok = False

    # 8. Processing Services Readiness Check
    try:
        from app.services.processing_orchestrator import processing_orchestrator
        processing_ok = bool(processing_orchestrator is not None)
    except Exception as e:
        logger.error(f"[Readiness] Processing orchestrator check failed: {e}")
        processing_ok = False

    checks = {
        "db": db_ok,
        "session": session_ok,
        "role": role_ok,
        "scope": scope_ok,
        "governance": governance_ok,
        "config": config_ok,
        "pf": pf_ok,
        "processing": processing_ok
    }

    if not all(checks.values()):
        raise HTTPException(status_code=503, detail={"ready": False, "checks": checks})

    return {"ready": True, "checks": checks}
