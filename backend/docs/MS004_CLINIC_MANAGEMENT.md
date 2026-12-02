# Clinic registration and operations

A clinic has one stable ID and one owning organization. Platform and Organization Administrators may create a clinic under an active organization within their scope. A Clinic Administrator may edit their assigned clinic. Drafts are available to Platform Administrators and the owning Organization Administrator. Active Clinic Administrator assignment is restricted to an active eligible member of the same organization who is unassigned to a clinic or already belongs to the target clinic.

## Profile and directory

Use `GET /api/v1/clinics/registration-options` for eligible parents, supported country and zone combinations, and operational defaults. Submit `POST /api/v1/clinics/` with name, code, org_id, email, phone, address, city, state, zip_code, country, time_zone and status. Include the postal verification attestation. The operator must verify the postal code against the clinic's actual address. Record who verified it. The name is 3–100 characters, with case and repeated whitespace ignored for uniqueness within the organization. The code is globally unique, at most 20 uppercase letters, digits or hyphens. Use an international telephone number. Supported countries are AE, GB and US.

`GET /api/v1/clinics/` supports search by name/code, city and status filters, sort, offset and limit. The response includes X-Total-Count. Open details by stable ID. PATCH the clinic with its expected_version to detect edits made in another session. Code and owner are immutable. A change to the postal code or country requires a fresh attestation.

Create in Draft or Active. Draft may activate. Active may deactivate. Inactive may activate. Only Platform Administrators may suspend an Active or Inactive clinic and release a Suspended clinic into Inactive. Use the status endpoint for transitions. Administrative review remains available to authorized users. Operations and new assignments require an Active clinic and parent at the point of execution.

The administrator assignment endpoint accepts the selected user ID. Retrying the same assignment is idempotent. Every successful business change and its audit event commit together. A missing or out-of-scope clinic returns 404, a forbidden role returns 403, invalid input returns 422 and conflicts such as duplicate code, stale version or incompatible state return 409.

## Operational settings

Each clinic can store seven local weekday shifts with explicit closed days. A closing time earlier than opening crosses midnight. An unset schedule displays “Hours not configured”. Operating thresholds cover waiting delay, consultation slot and room cleaning. Patient Flow resolves the clinic's zone and settings, including local date boundaries through daylight saving changes.

Notification and connector preferences belong to the clinic, with organization notification defaults inherited until overridden. A preferred connector type is a configuration choice. Provider verification and imported-record counts come from separate, clinic-bound records.

External operational alerts require an assigned active Clinic Administrator and a personal preference for the channel, as well as the clinic channel setting. The delivery worker rechecks eligibility when dispatching. Patient delay messages require a verified EHR encounter-to-patient link, verified mobile, explicit purpose-specific opt-in, current source and unexpired evidence. A withdrawn or missing consent blocks the SMS. An unverified workbook mobile supplies no SMS authority.

Use deployment secrets for TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and TWILIO_PHONE_NUMBER. Use the company's approved sender and account. Keep EHR consent mappings unset until the vendor confirms the live API representation and purpose. A synthetic contract example exercises the integration in tests. It is not a vendor certification. Review the provider's field types, revocation semantics and sandbox response before enabling patient delivery. No live patient contact data belongs in test fixtures.

The worker uses the Twilio message SID to poll provider state. SUBMITTED means the provider accepted the message. DELIVERED requires provider delivery evidence. A timeout or interrupted submission with an unknown result requires reconciliation before any new send. Email submission requires the configured SMTP or Brevo transport. Clinic delivery rows preserve clinic ID, source event, recipient identity or patient reference, channel and outcome. Messages sent externally use generic text.

## Upgrade and replay

1. Back up the target database. Upgrade through `alembic upgrade r14_ms004_clinic_profiles` using the deployment backend environment.
2. From the backend directory run `python scripts/ms004_clinic_review.py`. It reports stable clinic IDs and missing or conflicting fields.
3. At the r14 checkpoint, the Platform Administrator must verify missing profile values, postal code and verifier, and any conflicting legacy ID, name, owner or status against the source of record. Apply approved corrections by stable ID in one reviewed transaction. Preserve related records. An unresolved postal code or ambiguous owner blocks rollout.
4. Rerun the review, then `alembic upgrade head`. The release revision enforces uniqueness, immutable owner/code and required profiles. Repeat the clinic review on the resulting database.
5. Replay the synthetic clinic registration, delivery and migration tests. The Chromium replay exercises create, activate, edit, assign and reload, then verifies stored state and audit entries. Final deployment evidence additionally needs the approved vendor mapping, a company-authorized Twilio sandbox/test destination and the release commit's CI checks.
