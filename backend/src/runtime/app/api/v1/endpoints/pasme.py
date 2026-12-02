import asyncio
import time
import os

try:
    import psutil
except ImportError:
    psutil = None
from app.api.permissions import PermissionRouter
from app.api.deps import RoleChecker, get_current_user
from app.core.config import settings
from app.db.database import get_db
from app.models.rule import RuleModel
from app.models.user import User, UserRole
from app.schemas.audit import AuditLogCreate
from app.services.data_audit_engine import data_audit_engine
from fastapi import (Depends, HTTPException, WebSocket,
                     WebSocketDisconnect)
from sqlalchemy.orm import Session

router = PermissionRouter()

# Global maintenance mode flag (in-memory for V1)
MAINTENANCE_MODE = False

# WebSocket Connection Manager for PASME Real-Time Chat


def room_clinic(db, user, room_id):
    from app.api.permissions import effective_permissions
    from app.core.access import visible_clinic_ids
    if "pasme.websocket_chat" not in effective_permissions(db, user) or not room_id.startswith("clinic_"):
        return None
    clinic_id = room_id[len("clinic_"):]
    from app.models.clinic import ClinicModel
    clinic = db.get(ClinicModel, clinic_id)
    if not clinic or (clinic.status or "").lower() != "active" or clinic_id not in (visible_clinic_ids(db, user) or []):
        return None
    return clinic_id


@router.get("/chat/rooms")
def chat_rooms(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    from app.core.access import visible_clinic_ids
    from app.models.clinic import ClinicModel
    ids = visible_clinic_ids(db, user) or []
    return [{"id": c.id, "name": c.name} for c in db.query(ClinicModel).filter(
        ClinicModel.id.in_(ids), ClinicModel.status.ilike("active")).order_by(ClinicModel.name)]


def _chat_identity(token, room_id):
    from app.api.permissions import log_denial
    from app.db.database import SessionLocal
    from app.services.session_service import SessionEnded, validate
    with SessionLocal() as db:
        try:
            user, _ = validate(db, token)
        except SessionEnded:
            return None
        if room_clinic(db, user, room_id):
            return user.id
        log_denial(db, user, "pasme.websocket_chat", "clinic membership")
        return None


class ConnectionManager:
    def __init__(self):
        self.active_connections = {}

    async def connect(self, socket, clinic_id, user_id):
        await socket.accept()
        changes = asyncio.Event()
        self.active_connections.setdefault(clinic_id, {})[socket] = (user_id, asyncio.get_running_loop(), changes)
        return changes

    def disconnect(self, socket, clinic_id):
        room = self.active_connections.get(clinic_id, {})
        room.pop(socket, None)
        if not room:
            self.active_connections.pop(clinic_id, None)

    def notify(self, clinic_id, sender_id, recipient_id):
        for uid, loop, changes in list(self.active_connections.get(clinic_id, {}).values()):
            if recipient_id is None or uid in (sender_id, recipient_id):
                loop.call_soon_threadsafe(changes.set)


manager = ConnectionManager()
CHAT_RECHECK_SECONDS = 15


@router.websocket("/chat/ws/{room_id}")
async def websocket_chat(websocket: WebSocket, room_id: str, token: str, db: Session = Depends(get_db)):
    """
    PASME Real-Time WebSocket for cross-browser Team Messaging.
    Secured as per F-02 requirements.
    """
    origin = websocket.headers.get("origin")
    if not origin or origin not in settings.ALLOWED_WS_ORIGINS:
        await websocket.close(code=1008)
        return

    # Same session validator as HTTP: an ended, idle or suspended session cannot join or stay.
    from app.services.session_service import SessionEnded, validate
    try:
        user, _ = validate(db, token)
    except SessionEnded:
        await websocket.close(code=1008)
        return
    if not room_clinic(db, user, room_id):
        from app.api.permissions import log_denial
        log_denial(db, user, "pasme.websocket_chat", "clinic membership")
        await websocket.close(code=1008)
        return
    uid = user.id
    clinic_id = room_id[len("clinic_"):]
    db.rollback()
    changes = await manager.connect(websocket, clinic_id, uid)
    incoming = asyncio.create_task(websocket.receive_text())
    changed = asyncio.create_task(changes.wait())
    try:
        while True:
            done, _ = await asyncio.wait((incoming, changed), timeout=CHAT_RECHECK_SECONDS,
                                         return_when=asyncio.FIRST_COMPLETED)
            if incoming in done:
                incoming.result()
                incoming = asyncio.create_task(websocket.receive_text())
            if _chat_identity(token, room_id) != uid:
                await websocket.close(code=1008)
                return
            if changed in done:
                changes.clear()
                await websocket.send_json({"event": "messages_changed"})
                changed = asyncio.create_task(changes.wait())
    except WebSocketDisconnect:
        pass
    finally:
        for task in (incoming, changed):
            task.cancel()
        await asyncio.gather(incoming, changed, return_exceptions=True)
        manager.disconnect(websocket, clinic_id)


@router.get("/health")
def get_platform_health(current_user: User = Depends(
        RoleChecker([UserRole.SYSTEM_ADMINISTRATOR.value]))):
    """
    Returns PASME Platform Health monitoring metrics.
    CP-30: Keep liveness, readiness and capability separate.
    """
    if psutil:
        process = psutil.Process(os.getpid())
        memory_info = process.memory_info()
        cpu_pct = psutil.cpu_percent()
        mem_mb = round(memory_info.rss / 1024 / 1024, 2)
        uptime_sec = round(time.time() - process.create_time(), 2)
    else:
        # Nothing measures the process here: report "not measured", never a made-up 0.
        cpu_pct = None
        mem_mb = None
        uptime_sec = None

    from app.services.rules_engine import rules_engine
    readiness = rules_engine.validate_governance_readiness()
    rules_engine_status = "READY" if readiness.get("status") == "READY" else "NOT_READY"

    # CP-30: Storage / DMAE readiness check
    storage_status = "READY"
    try:
        from app.db.database import SessionLocal
        import sqlalchemy
        test_db = SessionLocal()
        test_db.execute(sqlalchemy.text("SELECT 1"))
        test_db.close()
    except Exception:
        storage_status = "NOT_READY"

    # CP-30: Connector readiness / capability check
    connector_status = "READY"
    from app.core.config import settings
    if getattr(settings, "ENVIRONMENT", "").upper() == "PRODUCTION" and not getattr(settings, "EHR_CLIENT_ID", ""):
        connector_status = "UNAVAILABLE"

    return {
        "status": "healthy" if not MAINTENANCE_MODE else "maintenance",
        "maintenance_mode": MAINTENANCE_MODE,
        "metrics": {
            "cpu_percent": cpu_pct,
            "memory_usage_mb": mem_mb,
            "uptime_seconds": uptime_sec
        },
        "modules": {
            "connector_engine": connector_status,
            "rules_engine": rules_engine_status,
            "context_engine": "READY",
            "dmae": storage_status,
            "siame": "READY"
        }
    }


@router.get("/rules")
def get_all_rules(db: Session = Depends(get_db), current_user: User = Depends(
        RoleChecker([UserRole.SYSTEM_ADMINISTRATOR.value]))):
    """
    Retrieve all business rules for PASME administration.
    CP-23: Authoritative projection from GovernanceRegistry.
    """
    from app.services.governance_registry import governance_registry
    gov_rules = list(governance_registry._rules)      # the registry keeps its rule versions in a list
    if not gov_rules:
        rules = db.query(RuleModel).all()
        return [
            {
                "id": r.id,
                "rule_id": r.rule_id,
                "version": "V1",
                "name": r.name,
                "category": r.category,
                "severity": r.severity,
                "is_active": r.is_active,
                "description": r.description
            }
            for r in rules
        ]

    return [
        {
            "id": r.rule_id,
            "rule_id": r.rule_id,
            "version": r.version,
            "name": r.rule_id,
            "category": "Operational",
            "severity": "Normal",
            "is_active": (r.lifecycle_state.value == "ACTIVE"),
            "description": r.logic_description
        }
        for r in gov_rules
    ]


@router.patch("/rules/{rule_id}/toggle")
def toggle_rule(rule_id: str, db: Session = Depends(get_db), current_user: User = Depends(
        RoleChecker([UserRole.SYSTEM_ADMINISTRATOR.value]))):
    """
    Toggle a rule's active state. Audited by DMAE.
    CP-23: Controls authoritative GovernanceRegistry RuleVersion.
    """
    from app.services.governance_registry import governance_registry, LifecycleState
    gov_rule_id = rule_id if rule_id.startswith("RULE-") else f"RULE-{rule_id}"
    gov_rule = governance_registry.get_rule_by_version(gov_rule_id, "V1")
    if not gov_rule:
        for r in governance_registry._rules:
            if r.rule_id == rule_id or r.rule_id == f"RULE-{rule_id}":
                gov_rule = r
                break

    if not gov_rule:
        rule = db.query(RuleModel).filter(RuleModel.rule_id == rule_id).first()
        if not rule:
            raise HTTPException(status_code=404, detail="Rule not found")
        rule.is_active = not rule.is_active
        db.commit()
        return {"rule_id": rule.rule_id, "is_active": rule.is_active}

    new_state = LifecycleState.RETIRED if gov_rule.lifecycle_state == LifecycleState.ACTIVE else LifecycleState.ACTIVE
    object.__setattr__(gov_rule, "lifecycle_state", new_state)

    # Sync to DB RuleModel if present
    rule = db.query(RuleModel).filter(RuleModel.rule_id == rule_id).first()
    if rule:
        rule.is_active = (new_state == LifecycleState.ACTIVE)
        db.commit()

    audit_data = AuditLogCreate(
        user_email=current_user.email,
        action=f"{'Enabled' if new_state == LifecycleState.ACTIVE else 'Disabled'} Governed Rule",
        resource=f"Rule: {gov_rule.rule_id}"
    )
    data_audit_engine.log_audit_event(audit_data)

    return {"rule_id": gov_rule.rule_id, "version": gov_rule.version, "is_active": (new_state == LifecycleState.ACTIVE)}


@router.post("/maintenance/toggle")
def toggle_maintenance_mode(db: Session = Depends(get_db), current_user: User = Depends(
        RoleChecker([UserRole.SYSTEM_ADMINISTRATOR.value]))):
    """
    Toggle global maintenance mode.
    """
    global MAINTENANCE_MODE
    MAINTENANCE_MODE = not MAINTENANCE_MODE

    # Audit log
    audit_data = AuditLogCreate(
        user_email=current_user.email,
        action=f"{'Enabled' if MAINTENANCE_MODE else 'Disabled'} Maintenance Mode",
        resource="Platform System"
    )
    data_audit_engine.log_audit_event(audit_data)

    return {"maintenance_mode": MAINTENANCE_MODE}


def seed_rules(db: Session):
    """Seed initial rules matching the V1 requirements if empty."""
    initial_rules = [
        RuleModel(
            rule_id="SCH-001",
            name="Patient No-Show Detected",
            category="Scheduling",
            severity="High",
            description="Patient did not arrive for scheduled appointment.",
            is_active=True),
        RuleModel(
            rule_id="SCH-002",
            name="Wait Time Threshold Exceeded",
            category="Scheduling",
            severity="Critical",
            description="Patient wait time exceeded threshold (45 mins).",
            is_active=True),
        RuleModel(
            rule_id="SCH-003",
            name="New Appointment Scheduled",
            category="Scheduling",
            severity="Information",
            description="New appointment booked in EHR.",
            is_active=True),
        RuleModel(
            rule_id="OPS-001",
            name="Front Desk Unreachable (Missed Call)",
            category="Operational Capacity",
            severity="Moderate",
            description="Patient couldn't reach the front desk.",
            is_active=True),
        RuleModel(
            rule_id="CLIN-001",
            name="Clinical Documentation Pending Review",
            category="Clinical Workflow",
            severity="Moderate",
            description="Lab results pending review.",
            is_active=True)]
    db.bulk_save_objects(initial_rules)
    db.commit()
