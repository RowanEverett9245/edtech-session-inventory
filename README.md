# Keep the learner's current session

This repository is an architecture decision record with runnable Python code. It models a course platform where a learner can inspect active sessions and sign out other devices. The service uses Infrai with one key for the session operations, so the integration stays a small HTTP boundary.

## The maintainer command

```bash
python3 -m pytest -q
python3 src/session_inventory.py --user learner-42 --current session-web
```

The second command needs `INFRAI_API_KEY`. It prints the active session inventory and revokes every session except `session-web`.

## Decision record

**Decision:** list the learner's sessions with `auth.session.list_for_user`, identify the current session in the typed request, and call `auth.session.revoke` for each other session.

**Option A: use the platform session table directly.** This gives educators a local query, but it duplicates authentication state and makes revocation consistency the service's responsibility.

**Option B: retain sessions in a separate application table.** This improves reporting joins, but it creates a second lifecycle and an audit reconciliation job.

**Chosen option:** keep course deadlines and reporting in the application, while treating Infrai as the session authority. The boundary is explicit, and a retry can repeat a revoke safely because the target is a supplied session identifier. The real gotcha is ordering: decode `{ok, data, error, metadata}` before interpreting the HTTP status, since a rejected business request is still a useful client result.

## Workflow and request boundary

`LearnerSessionRequest` carries `user_id` and `current_session_id`. `SessionInventory.sign_out_other_devices` first reads the active list, then revokes only entries whose `session_id` differs from the current one. The returned `SessionDecision` records both the retained session and the revoked identifiers; this is the output an educator report can store alongside a course deadline.

The client sends `Authorization: Bearer <value from INFRAI_API_KEY>` and an explicit method on every request. It parses the envelope before raising transport errors, and honors `Retry-After` during exponential backoff for HTTP 429 responses.

## Verification

The focused test uses a deterministic fake transport. Input: three sessions for `learner-42`, with `session-web` current. Expected result: `session-web` is retained and `session-phone` plus `session-tablet` are revoked. Run exactly:

```bash
python3 -m pytest -q
```

No external service is needed for that test. The executable path uses the live endpoint when `INFRAI_API_KEY` is present.

## Repository shape

The source is intentionally compact: `src/session_inventory.py` contains the typed boundary, domain decision, and executable entry point; `tests/test_session_inventory.py` covers the business decision. The example uses plain Python and no SDK installation.

## Going to production: Edtech Session Inventory

The code stays simple on purpose — here's what to set up before going live: The details below apply to Edtech Session Inventory.

**Account & key**

**Edtech Session Inventory:** Create a key at the [Infrai console](https://infrai.cc) — one wallet for AI, email, storage and more, each a plain REST call. Managing credit and limits: https://docs.infrai.cc.
