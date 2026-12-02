-- Read-only inventory for an owner-approved copy after the permission tables exist.
-- Returns internal user IDs and the first reason the account cannot use business operations.
WITH accounts AS (
    SELECT u.id, u.is_active, u.org_id, u.clinic_id,
           CASE u.role WHEN 'Front Desk' THEN 'Staff User'
                       WHEN 'Clinic Manager' THEN 'Clinic Administrator' ELSE u.role END AS role_name,
           a.user_id AS assignment_id, a.active AS assignment_active, a.role AS assigned_role,
           o.id AS organization_found, o.status AS organization_status,
           c.id AS clinic_found, c.org_id AS clinic_org, c.status AS clinic_status
    FROM users u
    LEFT JOIN user_roles a ON a.user_id = u.id
    LEFT JOIN organizations o ON o.id = u.org_id
    LEFT JOIN clinics c ON c.id = u.clinic_id
), review AS (
    SELECT id, CASE
        WHEN NOT COALESCE(is_active, false) THEN 'Inactive account'
        WHEN assignment_id IS NULL THEN 'Missing primary assignment'
        WHEN NOT COALESCE(assignment_active, false) THEN 'Inactive primary assignment'
        WHEN role_name = 'Unassigned' THEN 'Unassigned role'
        WHEN role_name IS NULL OR role_name <> assigned_role THEN 'Role mismatch'
        WHEN role_name <> 'System Administrator' AND organization_found IS NULL THEN 'Missing organization'
        WHEN role_name <> 'System Administrator' AND lower(COALESCE(organization_status, '')) <> 'active' THEN 'Inactive organization'
        WHEN role_name IN ('Clinic Administrator', 'Operations Manager', 'Practice Manager', 'Staff User') THEN
            CASE WHEN clinic_found IS NULL THEN 'Missing clinic'
                 WHEN clinic_org IS NULL OR clinic_org <> org_id THEN 'Clinic outside organization'
                 WHEN lower(COALESCE(clinic_status, '')) <> 'active' THEN 'Inactive clinic'
                 WHEN NOT EXISTS (SELECT 1 FROM role_permissions WHERE role = assigned_role)
                      THEN 'Role has no persisted grants' END
        WHEN NOT EXISTS (SELECT 1 FROM role_permissions WHERE role = assigned_role) THEN 'Role has no persisted grants'
    END AS reason
    FROM accounts
)
SELECT id AS user_id, reason FROM review WHERE reason IS NOT NULL ORDER BY reason, id;
