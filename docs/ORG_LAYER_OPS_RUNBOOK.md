# Jinvexa Organisation Layer — Operations Runbook

## 1. Create an Organisation & Share Onboarding URL
1. Sign in to `/admin` as Platform Admin (`jinvexa-admin`).
2. Open the **Organisations** tab.
3. Under **Onboard New Organisation**, enter name, type (`company`, `sme`, `institute`, `college`), domain, contact email, plan, and **User / Course quotas**.
4. Click **Create Organisation** and copy the generated one-time URL (`/setup/org/{token}`).
5. **If lost or expired:** Click **Setup Link** on the org row (status `invited`) to issue a fresh expiring link. Old links are immediately invalidated.

## 2. Suspend, Reactivate, or Expire an Organisation (`PA-013..015`)
- **Via UI:** In **Organisations** registry, click **Suspend** (blocks logins & API calls immediately) or **Reactivate** (restores full access with all data intact).
- **Via API:**
  ```bash
  POST /api/v2/org/platform/organisations/{org_id}/status
  Authorization: Bearer <platform_admin_jwt>
  {"status": "suspended"}   # or "active" | "expired"
  ```

## 3. Rotate or Revoke Org Access Tokens (`TOK-001..013`)
1. Org Main Admin opens `/admin` → **Access Tokens** tab.
2. Click **Create Token** with label, scopes, and expiry hours. The raw `orgtok_...` value is displayed **once** and stored SHA-256 hashed.
3. To rotate: create the new token, share it with Platform Admin, then click **Revoke** on the old token. Revocation takes effect immediately on all subsequent requests.
4. Never paste raw tokens into tickets, logs, or chat.

## 4. Audit Logs
- **UI:** Org Admin Console → **Audit Logs** tab (org-scoped only).
- **API:** `GET /api/v2/org/audit-logs` (main admin sees org trail; Copilot actions carry `source: "copilot"`).
- **Database table:** `org_audit_logs` in PostgreSQL (`db:5432`). Raw access tokens and passwords are never written to audit payloads.

## 5. Admin AI Copilot Failure & Safety-Net Behavior
- If the LLM provider is temporarily unavailable, the UI returns a graceful error and **100% of manual UI flows remain fully operational** (full parity).
- **Destructive Action Safety Net (`_fallback_destructive_intent`):** Explicit requests referencing `mem_*`, `otk_*`, or `inv_*` with destructive verbs (`remove`, `delete`, `revoke`, `cancel`, `disable`) always trigger the inline **Confirm Action / Cancel** gate — even if the LLM responds in prose or partial JSON.
- **Non-Main-Admin Token Guardrail:** Any `create_token` attempt by a sub-admin or viewer is deterministically blocked with `Blocked: Action 'create_token' requires Organisation Main Admin role`.
- **Kill Switch:** Set `ORG_LAYER_ENABLED=false` in the `app` environment to disable all `/api/v2/org` routes without affecting personal v1 learners.
