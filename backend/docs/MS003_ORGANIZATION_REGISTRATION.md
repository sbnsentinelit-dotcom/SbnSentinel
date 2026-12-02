# MS-003 organization registration

## Approved policies

| Area | Owner decision |
| --- | --- |
| Profile edits | An Organization Administrator can edit their own organization's name, display name, contact details, address, time zone and preferences. The Platform Administrator controls legal name and country. The organization code is immutable after creation. |
| Duplicate names | Reserve names globally in every lifecycle state. Compare case-folded names after trimming and collapsing whitespace. Preserve the display spelling. A collision on create or rename returns HTTP 409. |
| Draft access | Only the Platform Administrator can access a Draft. Members and pending invitees gain access only when the organization's state permits it. |
| Restore | Only the Platform Administrator can restore an Archived organization. Restore requires a reason and an audit entry and moves the organization to Suspended. Activation is a separate action. |
| Archive | Platform Admin can archive a Draft or Suspended organization. An Active organization must first be suspended. Archive ends existing sessions. Platform Admin can read the archive. Active, assigned Org Admin and Read-Only Auditor accounts can sign in again for their own limited organization record and audit history, subject to their stored read grants. |
| Organization preferences | The profile time zone is the default time zone. The scoped settings row holds English, date format (YYYY-MM-DD, DD/MM/YYYY or MM/DD/YYYY), clock (12h or 24h), notification defaults and preferred connector types. Preferences do not start connectors or replace personal notification choices. |
| Legacy profiles | The Platform Administrator must supply missing mandatory values before rollout. Existing IDs, organization spellings and clinic relationships must survive migration. |
| Launch regions | United Arab Emirates (AE) uses Asia/Dubai. United Kingdom (GB) uses Europe/London. United States (US) uses all 29 US-assigned zones in IANA zone.tab, release 2026f. |

## Review legacy profiles

From the backend directory, set the target database URL through the normal environment and run:

```sh
python scripts/ms003_profile_review.py
```

The check reads organization profiles and reports unresolved ownership on clinics, tenant members, settings and legacy integrations by record ID. Existing platform accounts and unassigned signups can have no organization. Revision r13_ms003_lifecycle adds organization foreign keys and prevents new unowned committed memberships and clinics. Any existing dangling organization reference must be reconciled from evidence before the upgrade. It reports missing columns, organization IDs with missing or invalid fields, and IDs that share a normalized name or organization code. Contact values are omitted from the output. Exit code 1 blocks release verification. For a populated installation, rehearse the upgrade on a copy of the database. Revision `r12_ms003_profiles` adds the profile columns and preserves existing IDs. In the authorized maintenance environment, a Platform Administrator opens the organization in the directory, supplies the reviewed values and saves. A previously missing code can be set once. Run the profile check again before rollout.

The review also reports invalid organization preferences and discrepancies between the organization contact phone and its settings copy. An authorized administrator can open a legacy profile, select English and save preferences. To reconcile an existing settings phone, confirm the organization's number and save it through the scoped settings API. The review itself leaves stored values untouched.

When saving preferences, send the previously read preferences under `previous` alongside the desired values in the existing PUT request. Different fields merge. A conflict on the same field returns 409 and requires a fresh read before retrying. Missing baseline values return 428. Successful invitation and settings requests return the audit correlation ID in `X-Correlation-ID`.

A passing profile review covers these data checks. The full form, API, authority, lifecycle and browser acceptance checks remain separate sign-off criteria.
