"""Organization preferences, archive protection and ownership checks on tenant writes."""
from alembic import op
import sqlalchemy as sa


revision = "r13_ms003_lifecycle"
down_revision = "r12_ms003_profiles"
branch_labels = None
depends_on = None

GRANTS = {
    "organizations.archive_organization": "organizations.suspend_organization",
    "organizations.update_preferences": "organizations.update_organization",
}

# These pre-FK references use their domain IDs. Values from either side of a move are checked.
CLINIC_PARENTS = {
    "encounter_id": ("encounters", "id"), "signal_id": ("signals", "id"),
    "connector_id": ("connectors", "id"), "claim_id": ("financial_claims", "claim_id"),
    "remittance_id": ("financial_remittances", "remittance_id"), "action_id": ("governed_actions", "action_id"),
    "run_key": ("report_runs", "run_key"), "message_id": ("clinic_messages", "id"),
}
ACCOUNT_TABLES = {"user_sessions", "audit_logs", "audit_scope_archive", "ownership_review"}


def _trigger(conn, table, event, predicate, message, prefix="frozen", owners=None):
    name = f"ms003_{prefix}_{table}_{event.lower()}"
    if conn.dialect.name == "sqlite":
        conn.exec_driver_sql(f'CREATE TRIGGER "{name}" BEFORE {event} ON "{table}" WHEN {predicate} '
                             f"BEGIN SELECT RAISE(ABORT, '{message}'); END")
    else:
        lock = ("PERFORM o.id FROM organizations o WHERE o.id IN (" + " UNION ALL ".join(owners) +
                ") ORDER BY o.id FOR SHARE;") if owners else ""
        conn.exec_driver_sql(f'''CREATE FUNCTION "{name}"() RETURNS trigger LANGUAGE plpgsql AS $$
              BEGIN {lock} IF {predicate} THEN RAISE EXCEPTION '{message}' USING ERRCODE='23514'; END IF;
              IF TG_OP='DELETE' THEN RETURN OLD; END IF; RETURN NEW; END; $$''')
        conn.exec_driver_sql(f'CREATE TRIGGER "{name}" BEFORE {event} ON "{table}" '
                             f'FOR EACH ROW EXECUTE FUNCTION "{name}"()')


def _owners(table, columns, structure, row):
    queries = []
    for field in ("org_id", "organization_id"):
        if field in columns:
            queries.append(f"SELECT {row}.{field}")
    if "clinic_id" in columns:
        queries.append(f"SELECT org_id FROM clinics WHERE id={row}.clinic_id")
    if "user_id" in columns:
        queries.append(f"SELECT org_id FROM users WHERE CAST(id AS VARCHAR)=CAST({row}.user_id AS VARCHAR)")
    for field, (parent, key) in CLINIC_PARENTS.items():
        if field in columns and parent != table and {key, "clinic_id"} <= structure.get(parent, set()):
            queries.append(f'SELECT c.org_id FROM "{parent}" p JOIN clinics c ON c.id=p.clinic_id WHERE p."{key}"={row}."{field}"')
    if "intended_target_reference" in columns:
        for parent in ("signals", "encounters"):
            queries.append(f"SELECT c.org_id FROM {parent} p JOIN clinics c ON c.id=p.clinic_id WHERE p.id={row}.intended_target_reference")
        queries.append(f"SELECT org_id FROM clinics WHERE id={row}.intended_target_reference")
    if "journey_id" in columns and table != "governed_actions":
        queries.append(f"SELECT org_id FROM governed_actions WHERE journey_id={row}.journey_id")
    return queries


def _archive_guards(conn, added_tables=None):
    inspector = sa.inspect(conn)
    structure = {t: {c["name"] for c in inspector.get_columns(t)} for t in inspector.get_table_names()}
    for table, columns in structure.items():
        if (added_tables is not None and table not in added_tables) or table in ACCOUNT_TABLES or table == "organizations":
            continue
        for event in ("INSERT", "UPDATE", "DELETE"):
            rows = ("NEW", "OLD") if event == "UPDATE" else ("OLD",) if event == "DELETE" else ("NEW",)
            owners = [q for row in rows for q in _owners(table, columns, structure, row)]
            if not owners:
                continue
            condition = "EXISTS (SELECT 1 FROM organizations o WHERE o.status='Archived' AND o.id IN (" + " UNION ALL ".join(owners) + "))"
            if table == "users" and event == "UPDATE":
                # Credential maintenance is still necessary for the two archived review roles.
                identity = ("id", "email", "role", "org_id", "clinic_id", "full_name", "phone", "job_title", "is_active")
                condition += " AND (" + " OR ".join(f"OLD.{k} IS DISTINCT FROM NEW.{k}" for k in identity) + ")"
            _trigger(conn, table, event, condition, "Archived organization is read-only", owners=owners)
    if added_tables is not None:
        return
    allowed_restore = "NEW.status='Suspended' AND " + " AND ".join(
        f'NEW."{field}" IS NOT DISTINCT FROM OLD."{field}"' for field in sorted(structure["organizations"] -
                                                                              {"status", "updated_at", "suspended_at", "suspended_reason"}))
    _trigger(conn, "organizations", "UPDATE", "OLD.status='Archived' AND NOT (" + allowed_restore + ")", "Archived organization is read-only")
    _trigger(conn, "organizations", "DELETE", "OLD.status='Archived'", "Archived organization is read-only")


def _ownership(conn):
    # Each new committed clinic/member has a real owner. Preserve unresolved legacy records for review.
    for table in ("clinics", "integrations", "users"):
        required = "1=1" if table != "users" else "NEW.role NOT IN ('System Administrator','Unassigned')"
        invalid = f"({required} AND (NEW.org_id IS NULL OR NOT EXISTS (SELECT 1 FROM organizations o WHERE o.id=NEW.org_id)))"
        for event in ("INSERT", "UPDATE"):
            condition = invalid
            if event == "UPDATE":
                fields = ("org_id",) if table != "users" else ("org_id", "role", "is_active", "clinic_id")
                condition += " AND (" + " OR ".join(f"NEW.{key} IS DISTINCT FROM OLD.{key}" for key in fields) + ")"
            _trigger(conn, table, event, condition, "Tenant organization is required", prefix="owner")
    _trigger(conn, "organizations", "DELETE", "EXISTS (SELECT 1 FROM clinics WHERE org_id=OLD.id) OR "
             "EXISTS (SELECT 1 FROM users WHERE org_id=OLD.id)", "Organization has existing members", prefix="owner")


def _member_foreign_keys(conn, create=True):
    for table in ("clinics", "users"):
        name = f"fk_ms003_{table}_organization"
        inspector = sa.inspect(conn)
        keys = inspector.get_foreign_keys(table)
        if create and any(k["constrained_columns"] == ["org_id"] and k["referred_table"] == "organizations" for k in keys):
            continue
        if not create and not any(k["name"] == name for k in keys):
            continue
        if create:
            invalid = conn.exec_driver_sql(f"SELECT t.id FROM {table} t LEFT JOIN organizations o ON o.id=t.org_id "
                                           "WHERE t.org_id IS NOT NULL AND o.id IS NULL ORDER BY t.id LIMIT 1").first()
            if invalid:
                raise RuntimeError(f"Resolve dangling organization on {table} record {invalid[0]} before upgrade.")
        if conn.dialect.name == "sqlite" and conn.exec_driver_sql("PRAGMA foreign_keys").scalar():
            # A SQLite batch copy with enabled incoming FKs could invoke ON DELETE actions.
            raise RuntimeError("Run the SQLite ownership migration offline using the project's Alembic configuration.")
        with op.batch_alter_table(table) as batch:
            if create:
                batch.create_foreign_key(name, "organizations", ["org_id"], ["id"])
            else:
                batch.drop_constraint(name, type_="foreignkey")


def upgrade():
    conn = op.get_bind()
    _member_foreign_keys(conn)
    inspector = sa.inspect(conn)
    if not any(k["constrained_columns"] == ["org_id"] for k in inspector.get_foreign_keys("integrations")):
        with op.batch_alter_table("integrations") as batch:
            if "org_id" not in {c["name"] for c in inspector.get_columns("integrations")}:
                batch.add_column(sa.Column("org_id", sa.String(), nullable=True))
            batch.create_foreign_key("fk_ms003_integrations_organization", "organizations", ["org_id"], ["id"])
    fields = {c["name"] for c in sa.inspect(conn).get_columns("settings")}
    for name, dtype, default in (("date_format", sa.String(), "YYYY-MM-DD"), ("time_format", sa.String(), "24h"),
                                  ("preferred_connector_types", sa.JSON(), "[]")):
        if name not in fields:
            op.add_column("settings", sa.Column(name, dtype, nullable=False, server_default=default))
    if conn.dialect.name == "postgresql":
        conn.exec_driver_sql("LOCK TABLE settings IN SHARE ROW EXCLUSIVE MODE")
    # A reconciled duplicate keeps its old numeric ID in the archive. Reserve those IDs as well.
    last_id = conn.exec_driver_sql("SELECT COALESCE(MAX(used),0) FROM (SELECT id AS used FROM settings UNION ALL "
                                   "SELECT original_id AS used FROM settings_duplicate_archive) ids").scalar_one()
    conn.execute(sa.text("INSERT INTO settings (id, org_id, practice_name, practice_phone, timezone, language, notify_email, "
                         "notify_sms, notify_desktop, notify_copay) SELECT :last + row_number() OVER (ORDER BY o.id), "
                         "o.id, o.name, COALESCE(o.contact_phone,''), o.time_zone,'en',false,true,true,true "
                         "FROM organizations o WHERE NOT EXISTS "
                         "(SELECT 1 FROM settings s WHERE s.org_id=o.id AND s.clinic_id IS NULL)"), {"last": last_id})
    if conn.dialect.name == "postgresql":
        seq = conn.exec_driver_sql("SELECT pg_get_serial_sequence('settings', 'id')").scalar_one()
        if seq:
            conn.execute(sa.text("SELECT setval(CAST(:seq AS regclass), max(id), true) FROM settings "
                                 "HAVING max(id) >= nextval(CAST(:seq AS regclass))"), {"seq": seq})
    conn.execute(sa.text("UPDATE settings SET language=COALESCE(NULLIF(language,''),'en'), "
                         "notify_email=COALESCE(notify_email,false), notify_sms=COALESCE(notify_sms,true), "
                         "notify_desktop=COALESCE(notify_desktop,true), notify_copay=COALESCE(notify_copay,true) "
                         "WHERE clinic_id IS NULL AND org_id IN (SELECT id FROM organizations)"))
    for code, source in GRANTS.items():
        conn.execute(sa.text("INSERT INTO permissions (code) SELECT :code WHERE NOT EXISTS "
                             "(SELECT 1 FROM permissions WHERE code=:code)"), {"code": code})
        conn.execute(sa.text("INSERT INTO role_permissions (role,permission) SELECT p.role,:code "
                             "FROM role_permissions p WHERE p.permission=:source AND NOT EXISTS "
                             "(SELECT 1 FROM role_permissions r WHERE r.role=p.role AND r.permission=:code)"),
                     {"source": source, "code": code})
    _archive_guards(conn)
    _ownership(conn)


def downgrade():
    conn = op.get_bind()
    if conn.dialect.name == "sqlite":
        triggers = conn.exec_driver_sql("SELECT name FROM sqlite_master WHERE type='trigger'").scalars().all()
        for name in triggers:
            if name.startswith(("ms003_frozen_", "ms003_owner_")):
                conn.exec_driver_sql(f'DROP TRIGGER "{name}"')
    else:
        triggers = conn.exec_driver_sql("SELECT c.relname,t.tgname FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid "
                                        "WHERE c.relnamespace=current_schema()::regnamespace AND NOT t.tgisinternal").all()
        for table, name in triggers:
            if name.startswith(("ms003_frozen_", "ms003_owner_")):
                conn.exec_driver_sql(f'DROP TRIGGER "{name}" ON "{table}"')
                conn.exec_driver_sql(f'DROP FUNCTION "{name}"()')
    _member_foreign_keys(conn, create=False)
    with op.batch_alter_table("integrations") as batch:
        keys = sa.inspect(conn).get_foreign_keys("integrations")
        if any(k["name"] == "fk_ms003_integrations_organization" for k in keys):
            batch.drop_constraint("fk_ms003_integrations_organization", type_="foreignkey")
        batch.drop_column("org_id")
    for code in GRANTS:
        for table, field in (("role_permissions","permission"), ("permissions","code")):
            conn.execute(sa.text(f"DELETE FROM {table} WHERE {field}=:code"), {"code": code})
    for field in ("date_format", "time_format", "preferred_connector_types"):
        op.drop_column("settings", field)
