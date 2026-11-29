"""Persistent catalog and single primary role assignment for MS-002."""
from sqlalchemy import Boolean, Column, ForeignKey, Integer, String, event, inspect

from app.core.permission_catalog import GROUPS
from app.db.database import Base
from app.models.user import User, UserRole, canonical_role


class Role(Base):
    __tablename__ = "roles"
    name = Column(String, primary_key=True)


class Permission(Base):
    __tablename__ = "permissions"
    code = Column(String, primary_key=True)


class UserRoleAssignment(Base):
    __tablename__ = "user_roles"
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role = Column(String, ForeignKey("roles.name"), nullable=False)
    active = Column(Boolean, nullable=False, default=True, server_default="true")


class RolePermission(Base):
    __tablename__ = "role_permissions"
    role = Column(String, ForeignKey("roles.name"), primary_key=True)
    permission = Column(String, ForeignKey("permissions.code"), primary_key=True)


@event.listens_for(RolePermission.__table__, "after_create")
def seed_catalog(table, connection, **kwargs):
    connection.execute(Role.__table__.insert(), [{"name": r.value} for r in UserRole])
    codes = [code for _, operations in GROUPS for code in operations]
    connection.execute(Permission.__table__.insert(), [{"code": code} for code in codes])
    connection.execute(table.insert(), [{"role": role, "permission": code}
                       for roles, operations in GROUPS for role in roles for code in operations])


@event.listens_for(User, "after_insert")
@event.listens_for(User, "after_update")
def sync_primary_role(mapper, connection, actor):
    state = inspect(actor)
    if not state.pending and not state.attrs.role.history.has_changes():
        return
    assignments = UserRoleAssignment.__table__
    connection.execute(assignments.delete().where(assignments.c.user_id == actor.id))
    role = canonical_role(actor.role)
    if role in {r.value for r in UserRole}:
        connection.execute(assignments.insert().values(user_id=actor.id, role=role, active=True))
