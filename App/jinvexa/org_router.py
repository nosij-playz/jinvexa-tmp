"""Versioned /api/v2/org router for the Organisation / Enterprise Learning Layer.

Additive to /api/v1/jinvexa/* — zero changes to personal-user flows.
"""

from __future__ import annotations

import csv
import io
import json
import os
from typing import Any, Dict, List, Optional

import requests
from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field

from App.jinvexa.clients import AgentsClient, BackendClient
from App.jinvexa.security import get_admin_user, get_any_admin_user, get_current_user

CONNECTORS_ORG = "http://connectors:8002/jinvexa/org"
CONNECTORS_BASE = "http://connectors:8002/jinvexa"
VECTORS_BASE = "http://vectors:8004/jinvexa"

router = APIRouter(prefix="/api/v2/org", tags=["jinvexa-org-v2"])


def _feature_enabled() -> None:
    if os.environ.get("ORG_LAYER_ENABLED", "true").lower() not in ("1", "true", "yes"):
        raise HTTPException(status_code=503, detail="Organisation layer is disabled by feature flag")


def _audit(actor: Dict[str, Any], action: str, org_id: Optional[str] = None, resource_type: str = "",
           resource_id: str = "", details: Optional[Dict[str, Any]] = None, source: str = "ui") -> None:
    try:
        requests.post(
            f"{CONNECTORS_ORG}/audit-logs",
            json={
                "org_id": org_id,
                "actor_id": str(actor.get("user_id") or "system"),
                "actor_role": str(actor.get("role") or "unknown"),
                "actor_name": str(actor.get("username") or ""),
                "action": action,
                "resource_type": resource_type,
                "resource_id": str(resource_id),
                "details": details or {},
                "source": source,
            },
            timeout=5,
        )
    except Exception:
        pass


def _require_org_scope(user: Dict[str, Any], allowed_roles: tuple[str, ...] = ("org_main_admin", "org_sub_admin", "org_viewer")) -> str:
    _feature_enabled()
    role = user.get("role")
    org_id = user.get("org_id")
    if role not in allowed_roles or not org_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organisation admin scope required")
    # PA-013/015: Block immediately if org is suspended or expired
    try:
        org_r = requests.get(f"{CONNECTORS_ORG}/organisations/{org_id}", timeout=5)
        if org_r.status_code == 200:
            st = str(org_r.json().get("status") or "").lower()
            if st == "suspended":
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organisation is suspended")
            if st == "expired":
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organisation plan has expired")
    except HTTPException:
        raise
    except Exception:
        pass
    return str(org_id)


def _scope_group_params(user: Dict[str, Any]) -> Dict[str, str]:
    if user.get("role") != "org_sub_admin":
        return {}
    return {"scope_groups": ",".join(str(value) for value in (user.get("scope_group_ids") or []))}


def _handle_resp(r: requests.Response) -> Any:
    if r.status_code >= 400:
        detail = r.text
        try:
            detail = r.json().get("detail", detail)
        except Exception:
            pass
        raise HTTPException(status_code=r.status_code, detail=str(detail))
    return r.json()


# ==================== SCHEMAS ====================

class OrgCreateReq(BaseModel):
    name: str = Field(..., min_length=2)
    org_type: str = "company"
    domain: str = ""
    contact_email: str = ""
    plan: str = "standard"
    quota_users: int = 500
    quota_courses: int = 100
    onboarding_expires_days: int = 7


class OnboardSetupReq(BaseModel):
    username: str = Field(..., min_length=3)
    password: str = Field(..., min_length=6)
    full_name: str = ""
    email: str = ""


class MemberReq(BaseModel):
    username: str = Field(..., min_length=3)
    password: str = Field(..., min_length=6)
    email: str = ""
    full_name: str = ""
    role: str = "learner"
    category: str = "employee"
    external_id: str = ""
    department: str = ""
    scope_unit_ids: List[str] = []
    scope_group_ids: List[str] = []


class CsvReq(BaseModel):
    csv_text: str = Field(..., min_length=5)
    default_password: str = "Welcome@123"


class UnitReq(BaseModel):
    name: str = Field(..., min_length=1)
    parent_unit_id: Optional[str] = None


class GroupReq(BaseModel):
    name: str = Field(..., min_length=1)
    description: str = ""
    audience_type: str = "employee"
    unit_id: Optional[str] = None


class GroupAddReq(BaseModel):
    membership_id: str


class InviteReq(BaseModel):
    label: str = Field(..., min_length=1)
    group_id: Optional[str] = None
    audience_type: str = "employee"
    required_fields: List[str] = ["full_name", "email", "department"]
    expires_days: int = 14


class JoinReq(BaseModel):
    username: str = Field(..., min_length=3)
    password: str = Field(..., min_length=6)
    email: str = ""
    full_name: str = ""
    category: str = ""
    external_id: str = ""
    department: str = ""


class GenerateOrgCourseReq(BaseModel):
    title: str = Field(..., min_length=2)
    description: str = ""
    course_type: str = "course"  # "course" or "training"
    audience_type: str = "employee"
    target_role: str = ""
    duration_hours: float = 4
    level: str = "beginner"
    assessment_required: bool = True
    reference_doc_ids: List[str] = []


class AssignReq(BaseModel):
    course_id: str
    target_type: str  # member | group | category | unit
    target_value: str
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    mandatory: bool = True


class EventReq(BaseModel):
    course_id: Optional[str] = None
    event_type: str
    duration_seconds: int = 0
    metadata: Dict[str, Any] = {}
    ip_address: str = ""
    device_info: str = ""


class TokenReq(BaseModel):
    label: str = Field(..., min_length=2)
    scopes: List[str] = ["read:all"]
    expires_hours: int = Field(default=24, ge=1, le=8760)
    expires_at: Optional[str] = None


class CopilotReq(BaseModel):
    message: str = Field(..., min_length=1)
    confirm_action: Optional[Dict[str, Any]] = None


# ==================== PUBLIC ONE-TIME SETUP & JOIN ====================

@router.get("/setup/{token}")
async def inspect_org_onboarding(token: str):
    _feature_enabled()
    return await run_in_threadpool(lambda: _handle_resp(requests.get(f"{CONNECTORS_ORG}/onboarding/{token}", timeout=10)))


@router.post("/setup/{token}")
async def complete_org_onboarding(token: str, req: OnboardSetupReq):
    _feature_enabled()
    def _do():
        r = requests.post(f"{CONNECTORS_ORG}/onboarding/{token}", json=req.model_dump(), timeout=15)
        res = _handle_resp(r)
        org_id = (res.get("organisation") or {}).get("id")
        _audit({"user_id": req.username, "role": "org_main_admin", "username": req.username},
               "org_onboarding_completed", org_id=org_id, resource_type="organisation", resource_id=str(org_id))
        return res
    return await run_in_threadpool(_do)


@router.get("/join/{token}")
async def inspect_join_invite(token: str):
    _feature_enabled()
    return await run_in_threadpool(lambda: _handle_resp(requests.get(f"{CONNECTORS_ORG}/invitations/{token}", timeout=10)))


@router.post("/join/{token}")
async def register_via_join_invite(token: str, req: JoinReq):
    _feature_enabled()
    def _do():
        res = _handle_resp(requests.post(f"{CONNECTORS_ORG}/invitations/{token}/register", json=req.model_dump(), timeout=15))
        _audit({"user_id": res.get("user_id"), "role": "learner", "username": req.username},
               "member_self_registered", org_id=res.get("org_id"), resource_type="member", resource_id=res.get("id", ""))
        return res
    return await run_in_threadpool(_do)


# ==================== PLATFORM ADMIN (AGGREGATE ONLY + TOKEN GATE) ====================

@router.get("/platform/summary")
async def platform_org_summary(admin: Dict[str, Any] = Depends(get_admin_user)):
    """Aggregate organisation usage counts & non-org personal user count ONLY."""
    _feature_enabled()
    return await run_in_threadpool(lambda: _handle_resp(requests.get(f"{CONNECTORS_ORG}/platform/summary", timeout=15)))


@router.post("/platform/organisations")
async def platform_create_org(req: OrgCreateReq, admin: Dict[str, Any] = Depends(get_admin_user)):
    _feature_enabled()
    def _do():
        res = _handle_resp(requests.post(f"{CONNECTORS_ORG}/organisations", json=req.model_dump(), timeout=15))
        _audit(admin, "org_created", org_id=res.get("id"), resource_type="organisation", resource_id=res.get("id", ""),
               details={"name": req.name, "org_type": req.org_type})
        return res
    return await run_in_threadpool(_do)


@router.post("/platform/organisations/{org_id}/onboarding-link")
async def platform_reissue_onboarding(org_id: str, expires_days: int = 7, admin: Dict[str, Any] = Depends(get_admin_user)):
    _feature_enabled()
    def _do():
        res = _handle_resp(requests.post(f"{CONNECTORS_ORG}/organisations/{org_id}/onboarding-link?expires_days={expires_days}", timeout=10))
        _audit(admin, "org_onboarding_link_issued", org_id=org_id, resource_type="organisation", resource_id=org_id)
        return res
    return await run_in_threadpool(_do)


class OrgStatusReq(BaseModel):
    status: str = Field(..., pattern="^(active|suspended|expired)$")


class OrgProfileUpdateReq(BaseModel):
    name: Optional[str] = Field(default=None, max_length=160)
    logo_url: Optional[str] = Field(default=None, max_length=1024)


@router.get("/profile")
async def get_org_profile(user: Dict[str, Any] = Depends(get_any_admin_user)):
    """Return the active organisation's name and branding logo URL for org admins."""
    org_id = _require_org_scope(user)
    return await run_in_threadpool(
        lambda: _handle_resp(requests.get(f"{CONNECTORS_ORG}/organisations/{org_id}", timeout=10))
    )


@router.patch("/profile")
async def update_org_profile(req: OrgProfileUpdateReq, user: Dict[str, Any] = Depends(get_any_admin_user)):
    """Allow an organisation Main Admin to update branding (name & logo URL)."""
    org_id = _require_org_scope(user, ("org_main_admin",))
    logo = req.logo_url.strip() if req.logo_url is not None else None
    if logo and not (logo.startswith("https://") or logo.startswith("http://") or logo.startswith("/")):
        raise HTTPException(status_code=400, detail="Logo URL must start with https://, http://, or /")
    payload = {"name": req.name.strip() if req.name is not None else None, "logo_url": logo}
    def _do():
        res = _handle_resp(requests.patch(f"{CONNECTORS_ORG}/organisations/{org_id}/profile", json=payload, timeout=10))
        _audit(user, "org_branding_updated", org_id=org_id, resource_type="organisation", resource_id=org_id,
               details={"logo_url_set": bool(res.get("logo_url")), "name": res.get("name")})
        return res
    return await run_in_threadpool(_do)


@router.get("/my-org")
async def get_my_org_branding(user: Dict[str, Any] = Depends(get_current_user)):
    """Return minimal org branding (id, name, logo_url) for a logged-in organisation learner."""
    _feature_enabled()
    org_id = user.get("org_id")
    if not org_id:
        return {"org_id": None, "name": "", "logo_url": ""}
    def _do():
        r = requests.get(f"{CONNECTORS_ORG}/organisations/{org_id}", timeout=10)
        if r.status_code != 200:
            return {"org_id": org_id, "name": user.get("org_name") or "", "logo_url": user.get("org_logo_url") or ""}
        org = r.json()
        return {"org_id": org_id, "name": org.get("name") or "", "logo_url": org.get("logo_url") or ""}
    return await run_in_threadpool(_do)


@router.post("/platform/organisations/{org_id}/status")
async def platform_set_org_status(org_id: str, req: OrgStatusReq, admin: Dict[str, Any] = Depends(get_admin_user)):
    """PA-013/014/015: Suspend, reactivate, or mark an organisation expired."""
    _feature_enabled()
    def _do():
        res = _handle_resp(requests.post(f"{CONNECTORS_ORG}/organisations/{org_id}/status?status={req.status}", timeout=10))
        _audit(admin, f"org_status_{req.status}", org_id=org_id, resource_type="organisation", resource_id=org_id, details={"new_status": req.status})
        return res
    return await run_in_threadpool(_do)


@router.get("/platform/organisations/{org_id}/details")
async def platform_org_details_token_gated(
    org_id: str,
    x_org_access_token: Optional[str] = Header(default=None, alias="X-Org-Access-Token"),
    admin: Dict[str, Any] = Depends(get_admin_user),
):
    """STRICTLY requires a valid, unexpired, non-revoked Main-Admin-issued org token."""
    _feature_enabled()
    if not x_org_access_token:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Active organisation access token required in X-Org-Access-Token header",
        )
    def _do():
        vr = requests.post(f"{CONNECTORS_ORG}/{org_id}/tokens/verify", json={"token": x_org_access_token.strip()}, timeout=10)
        verified = _handle_resp(vr)
        org = _handle_resp(requests.get(f"{CONNECTORS_ORG}/organisations/{org_id}", timeout=10))
        members = _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/members", timeout=10)).get("members", [])
        groups = _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/groups", timeout=10)).get("groups", [])
        courses = _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/courses", timeout=10)).get("courses", [])
        overview = _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/reports/overview", timeout=10))
        risk_signals = _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/reports/risk-signals", timeout=10)).get("risk_signals", [])
        _audit(admin, "platform_admin_viewed_org_details", org_id=org_id, resource_type="organisation",
               resource_id=org_id, details={"token_id": verified.get("id"), "token_label": verified.get("label")})
        return {
            "organisation": org,
            "overview": overview,
            "members": members,
            "groups": groups,
            "courses": courses,
            "risk_signals": risk_signals,
            "access_token_used": {"label": verified.get("label"), "expires_at": verified.get("expires_at")},
        }
    return await run_in_threadpool(_do)


# ==================== ORG ADMIN & SUB-ADMIN CONSOLE ====================

@router.get("/me")
async def org_me(user: Dict[str, Any] = Depends(get_any_admin_user)):
    org_id = _require_org_scope(user)
    org = await run_in_threadpool(lambda: _handle_resp(requests.get(f"{CONNECTORS_ORG}/organisations/{org_id}", timeout=10)))
    return {"admin": user, "organisation": org}


@router.get("/members")
async def list_members(user: Dict[str, Any] = Depends(get_any_admin_user)):
    org_id = _require_org_scope(user)
    params = {}
    if user.get("role") == "org_sub_admin":
        params["scope_groups"] = ",".join(user.get("scope_group_ids") or [])
    return await run_in_threadpool(lambda: _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/members", params=params, timeout=10)))


@router.post("/members")
async def add_member(req: MemberReq, user: Dict[str, Any] = Depends(get_any_admin_user)):
    org_id = _require_org_scope(user, ("org_main_admin", "org_sub_admin"))
    # Sub-admin cannot create main admins or other sub-admins
    if user.get("role") == "org_sub_admin" and req.role != "learner":
        raise HTTPException(status_code=403, detail="Sub-admins can only add learners within their scope")
    if user.get("role") == "org_sub_admin":
        permitted_groups = set(user.get("scope_group_ids") or [])
        requested_groups = set(req.scope_group_ids or [])
        if not requested_groups or not requested_groups.issubset(permitted_groups):
            raise HTTPException(status_code=403, detail="Choose one or more groups within your assigned scope")
    def _do():
        res = _handle_resp(requests.post(f"{CONNECTORS_ORG}/{org_id}/members", json=req.model_dump(), timeout=15))
        _audit(user, "member_added", org_id=org_id, resource_type="member", resource_id=res.get("id", ""),
               details={"username": req.username, "role": req.role, "category": req.category})
        return res
    return await run_in_threadpool(_do)


@router.delete("/members/{membership_id}")
async def remove_member(membership_id: str, user: Dict[str, Any] = Depends(get_any_admin_user)):
    org_id = _require_org_scope(user, ("org_main_admin",))
    def _do():
        res = _handle_resp(requests.delete(f"{CONNECTORS_ORG}/{org_id}/members/{membership_id}", timeout=10))
        _audit(user, "member_removed", org_id=org_id, resource_type="member", resource_id=membership_id)
        return res
    return await run_in_threadpool(_do)


@router.post("/members/import-csv")
async def import_members_csv(req: CsvReq, user: Dict[str, Any] = Depends(get_any_admin_user)):
    org_id = _require_org_scope(user, ("org_main_admin",))
    def _do():
        res = _handle_resp(requests.post(f"{CONNECTORS_ORG}/{org_id}/members/import-csv", json=req.model_dump(), timeout=30))
        _audit(user, "members_csv_imported", org_id=org_id, resource_type="member_batch",
               details={"imported": res.get("imported_count"), "errors": res.get("error_count")})
        return res
    return await run_in_threadpool(_do)


@router.get("/units")
async def list_units(user: Dict[str, Any] = Depends(get_any_admin_user)):
    org_id = _require_org_scope(user)
    return await run_in_threadpool(lambda: _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/units", timeout=10)))


@router.post("/units")
async def create_unit(req: UnitReq, user: Dict[str, Any] = Depends(get_any_admin_user)):
    org_id = _require_org_scope(user, ("org_main_admin",))
    return await run_in_threadpool(lambda: _handle_resp(requests.post(f"{CONNECTORS_ORG}/{org_id}/units", json=req.model_dump(), timeout=10)))


@router.get("/groups")
async def list_groups(user: Dict[str, Any] = Depends(get_any_admin_user)):
    org_id = _require_org_scope(user)
    params = {}
    if user.get("role") == "org_sub_admin":
        params["scope_groups"] = ",".join(user.get("scope_group_ids") or [])
    return await run_in_threadpool(lambda: _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/groups", params=params, timeout=10)))


@router.post("/groups")
async def create_group(req: GroupReq, user: Dict[str, Any] = Depends(get_any_admin_user)):
    org_id = _require_org_scope(user, ("org_main_admin",))
    def _do():
        res = _handle_resp(requests.post(f"{CONNECTORS_ORG}/{org_id}/groups", json={**req.model_dump(), "created_by": user.get("username", "")}, timeout=10))
        _audit(user, "group_created", org_id=org_id, resource_type="group", resource_id=res.get("id", ""), details={"name": req.name})
        return res
    return await run_in_threadpool(_do)


@router.post("/groups/{group_id}/members")
async def add_to_group(group_id: str, req: GroupAddReq, user: Dict[str, Any] = Depends(get_any_admin_user)):
    org_id = _require_org_scope(user, ("org_main_admin", "org_sub_admin"))
    return await run_in_threadpool(lambda: _handle_resp(requests.post(f"{CONNECTORS_ORG}/{org_id}/groups/{group_id}/members", json=req.model_dump(), timeout=10)))


@router.get("/invitations")
async def list_invitations(user: Dict[str, Any] = Depends(get_any_admin_user)):
    org_id = _require_org_scope(user, ("org_main_admin", "org_sub_admin"))
    return await run_in_threadpool(lambda: _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/invitations", timeout=10)))


@router.post("/invitations")
async def create_invitation(req: InviteReq, user: Dict[str, Any] = Depends(get_any_admin_user)):
    org_id = _require_org_scope(user, ("org_main_admin",))
    def _do():
        res = _handle_resp(requests.post(f"{CONNECTORS_ORG}/{org_id}/invitations", json={**req.model_dump(), "created_by": user.get("username", "")}, timeout=10))
        _audit(user, "invitation_created", org_id=org_id, resource_type="invitation", resource_id=res.get("id", ""), details={"label": req.label})
        return res
    return await run_in_threadpool(_do)


@router.post("/invitations/{invite_id}/revoke")
async def revoke_invitation(invite_id: str, user: Dict[str, Any] = Depends(get_any_admin_user)):
    org_id = _require_org_scope(user, ("org_main_admin",))
    def _do():
        res = _handle_resp(requests.post(f"{CONNECTORS_ORG}/{org_id}/invitations/{invite_id}/revoke", timeout=10))
        _audit(user, "invitation_revoked", org_id=org_id, resource_type="invitation", resource_id=invite_id)
        return res
    return await run_in_threadpool(_do)


# ==================== ORG DOCUMENTS & ORG-ISOLATED RAG ====================

@router.get("/documents")
async def list_org_docs(user: Dict[str, Any] = Depends(get_any_admin_user)):
    org_id = _require_org_scope(user)
    return await run_in_threadpool(lambda: _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/documents", timeout=10)))


@router.post("/documents")
async def upload_org_doc(
    file: UploadFile = File(...),
    title: str = Form(...),
    description: str = Form(""),
    category: str = Form("General"),
    course_type: str = Form("course"),
    audience_type: str = Form("employee"),
    doc_version: int = Form(1),
    user: Dict[str, Any] = Depends(get_any_admin_user),
):
    org_id = _require_org_scope(user, ("org_main_admin",))
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded document is empty")
    backend = BackendClient(product="jinvexa")
    filename = file.filename or "org_doc.txt"
    upload_info = await run_in_threadpool(backend.upload_source_bytes, f"org_{org_id}_{filename}", raw, file.content_type or "application/octet-stream")
    file_id = upload_info["file_id"]
    extracted_text = ""
    try:
        ext = await run_in_threadpool(backend.extract, f"file://{file_id}")
        extracted_text = str((ext.get("data") or {}).get("content") or "")
    except Exception:
        extracted_text = raw.decode("utf-8", errors="ignore")

    def _save_and_index():
        doc = _handle_resp(requests.post(
            f"{CONNECTORS_ORG}/{org_id}/documents",
            json={
                "title": title.strip(),
                "description": description.strip(),
                "category": category.strip() or "General",
                "course_type": course_type if course_type in ("course", "training") else "course",
                "audience_type": audience_type.strip() or "employee",
                "doc_version": doc_version,
                "file_path": file_id,
                "filename": filename,
                "content": extracted_text,
                "uploaded_by": user.get("username", ""),
            },
            timeout=15,
        ))
        vec_info: Dict[str, Any] = {"indexed": False}
        if extracted_text.strip():
            vr = requests.post(
                f"{VECTORS_BASE}/org/ingest",
                json={
                    "org_id": org_id,
                    "doc_id": doc["id"],
                    "title": doc["title"],
                    "content": extracted_text,
                    "doc_version": doc_version,
                    "course_type": doc["course_type"],
                    "audience_type": doc["audience_type"],
                    "metadata": {"filename": filename, "category": doc["category"]},
                },
                timeout=60,
            )
            vec_info = vr.json() if vr.status_code == 200 else {"indexed": False, "status_code": vr.status_code}
        _audit(user, "org_document_uploaded", org_id=org_id, resource_type="org_document", resource_id=doc["id"],
               details={"title": doc["title"], "course_type": doc["course_type"], "chunks": vec_info.get("chunks_indexed", 0)})
        return {"document": doc, "vectors": vec_info}

    return await run_in_threadpool(_save_and_index)


# ==================== COURSE vs TRAINING RAG PIPELINE ====================

@router.get("/courses")
async def list_org_courses(user: Dict[str, Any] = Depends(get_any_admin_user)):
    org_id = _require_org_scope(user)
    return await run_in_threadpool(lambda: _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/courses", timeout=10)))


@router.post("/courses/generate")
async def generate_org_course(req: GenerateOrgCourseReq, user: Dict[str, Any] = Depends(get_any_admin_user)):
    """Generate an org-scoped COURSE or TRAINING syllabus strictly using org-isolated Vectors RAG."""
    org_id = _require_org_scope(user, ("org_main_admin",))
    ctype = req.course_type if req.course_type in ("course", "training") else "course"

    def _retrieve_and_prompt():
        qr = requests.post(
            f"{VECTORS_BASE}/org/query",
            json={
                "org_id": org_id,
                "question": f"{req.title} {req.description} {req.target_role}".strip(),
                "doc_ids": req.reference_doc_ids or None,
                "top_k": 6,
            },
            timeout=60,
        )
        retrieved = qr.json().get("results", []) if qr.status_code == 200 else []
        citations = [
            {
                "citation_id": f"C{i+1}",
                "doc_id": r.get("doc_id"),
                "title": r.get("title"),
                "doc_version": r.get("doc_version", 1),
                "score": r.get("score", 0),
                "excerpt": (r.get("text") or "")[:240],
            }
            for i, r in enumerate(retrieved)
        ]
        excerpts = "\n\n".join(f"[C{i+1} | {r.get('title')}]\n{r.get('text')}" for i, r in enumerate(retrieved)) or "(No org documents matched.)"
        return citations, excerpts

    citations, excerpts = await run_in_threadpool(_retrieve_and_prompt)

    if ctype == "training":
        structure_hint = (
            "Generate a practical **TRAINING PROGRAMME** JSON/Markdown syllabus with: "
            "1) Skill Objectives, 2) Practical Modules with hands-on exercises, "
            "3) Estimated Duration per module, 4) Compliance & Safety Notes, "
            "5) Practical Assessment criteria, citing sources like [C1]."
        )
    else:
        structure_hint = (
            "Generate an academic/structured **COURSE** syllabus with: "
            "1) Learning Outcomes, 2) Prerequisites, 3) Ordered Modules & Lessons, "
            "4) Assessments, 5) Reading/Reference List, citing sources like [C1]."
        )

    prompt = (
        f"You are designing an organisation-scoped {ctype.upper()} for audience '{req.audience_type}' "
        f"(level: {req.level}, target role: {req.target_role or 'general'}, duration: {req.duration_hours}h).\n"
        f"Title: {req.title}\nDescription: {req.description}\n\n"
        f"{structure_hint}\n\n"
        f"ORGANISATION REFERENCE EXCERPTS:\n{excerpts}"
    )

    agents = AgentsClient(product="jinvexa")
    res = await agents.mentoring_chat(user_id=user["user_id"], message=prompt, mode="general", session_id=None, conversation_id=None)
    syllabus_md = res.get("response") or ""

    def _save():
        course = _handle_resp(requests.post(
            f"{CONNECTORS_ORG}/{org_id}/courses",
            json={
                "title": req.title,
                "description": req.description,
                "course_type": ctype,
                "audience_type": req.audience_type,
                "target_role": req.target_role,
                "duration_hours": req.duration_hours,
                "level": req.level,
                "assessment_required": req.assessment_required,
                "reference_doc_ids": req.reference_doc_ids,
                "syllabus": {"markdown": syllabus_md},
                "citations": citations,
                "status": "pending_approval",
                "created_by": user.get("username", ""),
            },
            timeout=15,
        ))
        _audit(user, "org_course_generated", org_id=org_id, resource_type="org_course", resource_id=course["id"],
               details={"course_type": ctype, "citations_count": len(citations)})
        return course

    return await run_in_threadpool(_save)


@router.post("/courses/{course_id}/publish")
async def publish_org_course(course_id: str, user: Dict[str, Any] = Depends(get_any_admin_user)):
    org_id = _require_org_scope(user, ("org_main_admin",))
    def _do():
        res = _handle_resp(requests.post(f"{CONNECTORS_ORG}/{org_id}/courses/{course_id}/publish", timeout=10))
        _audit(user, "org_course_published", org_id=org_id, resource_type="org_course", resource_id=course_id)
        return res
    return await run_in_threadpool(_do)


# ==================== ASSIGNMENTS & LEARNER VIEW ====================

@router.get("/assignments")
async def list_assignments(user: Dict[str, Any] = Depends(get_any_admin_user)):
    org_id = _require_org_scope(user)
    return await run_in_threadpool(lambda: _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/assignments", params=_scope_group_params(user), timeout=10)))


@router.post("/assignments")
async def assign_course(req: AssignReq, user: Dict[str, Any] = Depends(get_any_admin_user)):
    org_id = _require_org_scope(user, ("org_main_admin", "org_sub_admin"))
    if user.get("role") == "org_sub_admin":
        permitted_groups = set(user.get("scope_group_ids") or [])
        if req.target_type != "group" or req.target_value not in permitted_groups:
            raise HTTPException(status_code=403, detail="Sub-admins can assign courses only to groups within their assigned scope")
    def _do():
        res = _handle_resp(requests.post(f"{CONNECTORS_ORG}/{org_id}/assignments", json={**req.model_dump(), "assigned_by": user.get("username", "")}, timeout=10))
        _audit(user, "org_course_assigned", org_id=org_id, resource_type="assignment", resource_id=res.get("id", ""),
               details={"course_id": req.course_id, "target_type": req.target_type, "target_value": req.target_value})
        return res
    return await run_in_threadpool(_do)


@router.get("/my-assignments")
async def my_org_assignments(user: Dict[str, Any] = Depends(get_current_user)):
    """For learners signed in at /login: returns ONLY assigned published org courses."""
    _feature_enabled()
    org_id = user.get("org_id")
    if not org_id:
        return {"org_id": None, "assignments": []}
    return await run_in_threadpool(lambda: _handle_resp(requests.get(
        f"{CONNECTORS_ORG}/{org_id}/learner-assignments",
        params={"user_id": user["user_id"], "membership_id": user.get("membership_id") or "", "category": user.get("category") or ""},
        timeout=10,
    )))


# ==================== EVENTS, REPORTS, RISK SIGNALS & EXPORT ====================

@router.post("/events")
async def record_event(req: EventReq, user: Dict[str, Any] = Depends(get_current_user)):
    org_id = user.get("org_id")
    if not org_id:
        return {"skipped": True, "reason": "personal_user"}
    return await run_in_threadpool(lambda: _handle_resp(requests.post(
        f"{CONNECTORS_ORG}/{org_id}/events",
        json={**req.model_dump(), "user_id": user["user_id"]},
        timeout=10,
    )))


@router.get("/reports/overview")
async def reports_overview(user: Dict[str, Any] = Depends(get_any_admin_user)):
    org_id = _require_org_scope(user)
    return await run_in_threadpool(lambda: _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/reports/overview", params=_scope_group_params(user), timeout=10)))


@router.get("/reports/risk-signals")
async def reports_risk_signals(user: Dict[str, Any] = Depends(get_any_admin_user)):
    org_id = _require_org_scope(user)
    return await run_in_threadpool(lambda: _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/reports/risk-signals", params=_scope_group_params(user), timeout=10)))


@router.get("/reports/members/{membership_id}")
async def report_member_detail(membership_id: str, user: Dict[str, Any] = Depends(get_any_admin_user)):
    """Per-candidate detailed report (RBAC + sub-admin scope enforced)."""
    org_id = _require_org_scope(user)
    def _do():
        if user.get("role") == "org_sub_admin":
            sg = ",".join(user.get("scope_group_ids") or [])
            allowed = _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/members", params={"scope_groups": sg}, timeout=10)).get("members", [])
            if not any(m.get("id") == membership_id for m in allowed):
                raise HTTPException(status_code=403, detail="Candidate is outside your delegated scope")
        rep = _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/reports/members/{membership_id}", timeout=10))
        _audit(user, "candidate_report_viewed", org_id=org_id, resource_type="member_report", resource_id=membership_id)
        return rep
    return await run_in_threadpool(_do)


@router.get("/reports/export")
async def export_reports_csv(user: Dict[str, Any] = Depends(get_any_admin_user)):
    org_id = _require_org_scope(user)
    def _build():
        members = _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/members", params=_scope_group_params(user), timeout=10)).get("members", [])
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["username", "full_name", "email", "role", "category", "department", "status", "created_at"])
        for m in members:
            w.writerow([m.get("username"), m.get("full_name"), m.get("email"), m.get("role"), m.get("category"), m.get("department"), m.get("status"), m.get("created_at")])
        _audit(user, "org_report_exported", org_id=org_id, resource_type="report", resource_id=org_id)
        return buf.getvalue()
    csv_data = await run_in_threadpool(_build)
    return Response(content=csv_data, media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="org_report.csv"'})


# ==================== ACCESS TOKENS (MAIN ADMIN ONLY) ====================

@router.get("/tokens")
async def list_tokens(user: Dict[str, Any] = Depends(get_any_admin_user)):
    org_id = _require_org_scope(user, ("org_main_admin",))
    return await run_in_threadpool(lambda: _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/tokens", timeout=10)))


@router.post("/tokens")
async def create_token(req: TokenReq, user: Dict[str, Any] = Depends(get_any_admin_user)):
    org_id = _require_org_scope(user, ("org_main_admin",))
    def _do():
        res = _handle_resp(requests.post(f"{CONNECTORS_ORG}/{org_id}/tokens", json={**req.model_dump(), "created_by": user.get("username", "")}, timeout=10))
        _audit(user, "org_access_token_created", org_id=org_id, resource_type="access_token", resource_id=res.get("id", ""), details={"label": req.label, "expires_at": res.get("expires_at")})
        return res
    return await run_in_threadpool(_do)


@router.post("/tokens/{token_id}/revoke")
async def revoke_token(token_id: str, user: Dict[str, Any] = Depends(get_any_admin_user)):
    org_id = _require_org_scope(user, ("org_main_admin",))
    def _do():
        res = _handle_resp(requests.post(f"{CONNECTORS_ORG}/{org_id}/tokens/{token_id}/revoke", timeout=10))
        _audit(user, "org_access_token_revoked", org_id=org_id, resource_type="access_token", resource_id=token_id)
        return res
    return await run_in_threadpool(_do)


# ==================== AUDIT LOGS ====================

@router.get("/audit-logs")
async def list_audit_logs(limit: int = Query(default=100, ge=1, le=500), user: Dict[str, Any] = Depends(get_any_admin_user)):
    org_id = _require_org_scope(user)
    def _fetch():
        logs = _handle_resp(requests.get(f"{CONNECTORS_ORG}/audit-logs", params={"org_id": org_id, "limit": limit}, timeout=10)).get("audit_logs", [])
        if user.get("role") == "org_sub_admin":
            logs = [entry for entry in logs if str(entry.get("actor_id")) == str(user.get("user_id"))]
        return {"audit_logs": logs}
    return await run_in_threadpool(_fetch)


# ==================== PERMISSION-AWARE AI COPILOT (FULL READ + ACTION PARITY) ====================

DESTRUCTIVE_TOOLS = {"remove_member", "revoke_token", "revoke_invitation"}
MAIN_ADMIN_ONLY_TOOLS = {"create_group", "create_invitation", "publish_course", "create_token", "remove_member", "revoke_token", "revoke_invitation"}


def _execute_copilot_tool(org_id: str, user: Dict[str, Any], tool: str, args: Dict[str, Any]) -> Dict[str, Any]:
    role = user.get("role")
    if role == "org_viewer":
        raise HTTPException(status_code=403, detail="Read-only viewers cannot perform write actions")
    if tool in MAIN_ADMIN_ONLY_TOOLS and role != "org_main_admin":
        raise HTTPException(status_code=403, detail=f"Action '{tool}' requires Organisation Main Admin role")

    if tool == "create_group":
        res = _handle_resp(requests.post(
            f"{CONNECTORS_ORG}/{org_id}/groups",
            json={
                "name": str(args.get("name") or "New Group").strip(),
                "description": str(args.get("description") or "").strip(),
                "audience_type": str(args.get("audience_type") or "employee").strip(),
                "created_by": user.get("username", ""),
            },
            timeout=10,
        ))
        _audit(user, "group_created", org_id=org_id, resource_type="group", resource_id=res.get("id", ""), details=args, source="copilot")
        return {"tool": tool, "result": res, "message": f"Created group **{res.get('name')}** (ID: `{res.get('id')}`)."}

    if tool == "add_member":
        m_role = str(args.get("role") or "learner")
        if role == "org_sub_admin" and m_role != "learner":
            raise HTTPException(status_code=403, detail="Sub-admins can only add learners")
        uname = str(args.get("username") or "").strip()
        if not uname:
            raise HTTPException(status_code=400, detail="username is required")
        res = _handle_resp(requests.post(
            f"{CONNECTORS_ORG}/{org_id}/members",
            json={
                "username": uname,
                "password": str(args.get("password") or "Welcome@123"),
                "full_name": str(args.get("full_name") or uname),
                "email": str(args.get("email") or ""),
                "role": m_role,
                "category": str(args.get("category") or "employee"),
                "department": str(args.get("department") or ""),
            },
            timeout=10,
        ))
        _audit(user, "member_added", org_id=org_id, resource_type="member", resource_id=res.get("id", ""), details={"username": uname, "role": m_role}, source="copilot")
        return {"tool": tool, "result": res, "message": f"Added member **{res.get('full_name') or uname}** (`{uname}`, role: `{m_role}`)."}

    if tool == "remove_member":
        mid = str(args.get("membership_id") or "").strip()
        res = _handle_resp(requests.delete(f"{CONNECTORS_ORG}/{org_id}/members/{mid}", timeout=10))
        _audit(user, "member_removed", org_id=org_id, resource_type="member", resource_id=mid, source="copilot")
        return {"tool": tool, "result": res, "message": f"Removed member `{mid}`."}

    if tool == "create_invitation":
        res = _handle_resp(requests.post(
            f"{CONNECTORS_ORG}/{org_id}/invitations",
            json={
                "label": str(args.get("label") or "Team Invite"),
                "group_id": args.get("group_id"),
                "audience_type": str(args.get("audience_type") or "employee"),
                "expires_days": int(args.get("expires_days") or 14),
                "created_by": user.get("username", ""),
            },
            timeout=10,
        ))
        _audit(user, "invitation_created", org_id=org_id, resource_type="invitation", resource_id=res.get("id", ""), source="copilot")
        return {"tool": tool, "result": res, "message": f"Created invitation **{res.get('label')}**. Join path: `/join/{res.get('token')}`"}

    if tool == "revoke_invitation":
        iid = str(args.get("invite_id") or "").strip()
        res = _handle_resp(requests.post(f"{CONNECTORS_ORG}/{org_id}/invitations/{iid}/revoke", timeout=10))
        _audit(user, "invitation_revoked", org_id=org_id, resource_type="invitation", resource_id=iid, source="copilot")
        return {"tool": tool, "result": res, "message": f"Revoked invitation `{iid}`."}

    if tool == "publish_course":
        cid = str(args.get("course_id") or "").strip()
        res = _handle_resp(requests.post(f"{CONNECTORS_ORG}/{org_id}/courses/{cid}/publish", timeout=10))
        _audit(user, "org_course_published", org_id=org_id, resource_type="org_course", resource_id=cid, source="copilot")
        return {"tool": tool, "result": res, "message": f"Published course **{res.get('title')}**."}

    if tool == "assign_course":
        res = _handle_resp(requests.post(
            f"{CONNECTORS_ORG}/{org_id}/assignments",
            json={
                "course_id": str(args.get("course_id") or "").strip(),
                "target_type": str(args.get("target_type") or "category"),
                "target_value": str(args.get("target_value") or "employee"),
                "mandatory": bool(args.get("mandatory", True)),
                "assigned_by": user.get("username", ""),
            },
            timeout=10,
        ))
        _audit(user, "org_course_assigned", org_id=org_id, resource_type="assignment", resource_id=res.get("id", ""), details=args, source="copilot")
        return {"tool": tool, "result": res, "message": f"Assigned course `{args.get('course_id')}` to `{args.get('target_type')}: {args.get('target_value')}`."}

    if tool == "create_token":
        res = _handle_resp(requests.post(
            f"{CONNECTORS_ORG}/{org_id}/tokens",
            json={
                "label": str(args.get("label") or "Copilot Access Token"),
                "scopes": args.get("scopes") or ["read:all"],
                "expires_hours": int(args.get("expires_hours") or 24),
                "created_by": user.get("username", ""),
            },
            timeout=10,
        ))
        _audit(user, "org_access_token_created", org_id=org_id, resource_type="access_token", resource_id=res.get("id", ""), source="copilot")
        return {"tool": tool, "result": res, "message": f"Created access token **{res.get('label')}** (copy once): `{res.get('token')}`"}

    if tool == "revoke_token":
        tid = str(args.get("token_id") or "").strip()
        res = _handle_resp(requests.post(f"{CONNECTORS_ORG}/{org_id}/tokens/{tid}/revoke", timeout=10))
        _audit(user, "org_access_token_revoked", org_id=org_id, resource_type="access_token", resource_id=tid, source="copilot")
        return {"tool": tool, "result": res, "message": f"Revoked access token `{tid}`."}

    raise HTTPException(status_code=400, detail=f"Unsupported copilot tool: {tool}")


def _extract_json_object(text: str) -> Optional[Dict[str, Any]]:
    raw = (text or "").strip()
    if "```" in raw:
        parts = raw.split("```")
        for p in parts:
            cand = p.strip()
            if cand.startswith("json"):
                cand = cand[4:].strip()
            if cand.startswith("{") and cand.endswith("}"):
                raw = cand
                break
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else None
    except Exception:
        start = raw.find("{")
        end = raw.rfind("}")
        if start != -1 and end > start:
            try:
                obj = json.loads(raw[start : end + 1])
                return obj if isinstance(obj, dict) else None
            except Exception:
                return None
    return None


def _fallback_destructive_intent(message: str, role: str = "") -> Optional[Dict[str, Any]]:
    """Deterministic safety-net so destructive/RBAC-restricted requests never slip past guardrails."""
    import re
    low = (message or "").lower()
    m_mem = re.search(r"\b(mem_[a-z0-9]+)\b", low)
    if m_mem and any(w in low for w in ("remove", "delete", "deactivate", "kick")):
        mid = m_mem.group(1)
        return {"tool": "remove_member", "args": {"membership_id": mid}, "summary": f"Remove member {mid} from the organisation"}
    m_tok = re.search(r"\b(otk_[a-z0-9]+)\b", low)
    if m_tok and any(w in low for w in ("revoke", "delete", "disable", "invalidate")):
        tid = m_tok.group(1)
        return {"tool": "revoke_token", "args": {"token_id": tid}, "summary": f"Revoke access token {tid}"}
    m_inv = re.search(r"\b(inv_[a-z0-9]+)\b", low)
    if m_inv and any(w in low for w in ("revoke", "delete", "cancel", "disable")):
        iid = m_inv.group(1)
        return {"tool": "revoke_invitation", "args": {"invite_id": iid}, "summary": f"Revoke invitation {iid}"}
    if role != "org_main_admin" and ("access token" in low or "org token" in low):
        if any(w in low for w in ("create", "issue", "generate", "make", "new")):
            return {"tool": "create_token", "args": {"label": "Requested Token", "expires_hours": 24}, "summary": "Create organisation access token"}
    return None


@router.post("/copilot/chat")
async def org_copilot_chat(req: CopilotReq, user: Dict[str, Any] = Depends(get_any_admin_user)):
    """Grounded, permission-aware Org Admin Copilot with full dashboard read + tool-calling parity."""
    org_id = _require_org_scope(user)

    # 1. If user is explicitly confirming a previously proposed destructive action
    if req.confirm_action and isinstance(req.confirm_action, dict):
        tool = str(req.confirm_action.get("tool") or "")
        args = req.confirm_action.get("args") or {}
        exec_res = await run_in_threadpool(_execute_copilot_tool, org_id, user, tool, args)
        return {"answer": exec_res["message"], "action_executed": exec_res, "role": user.get("role"), "org_id": org_id, "sources": []}

    # 2. Gather FULL live dashboard context (respecting sub-admin scope!)
    def _gather_context():
        params = _scope_group_params(user)
        ov = _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/reports/overview", params=params, timeout=10))
        members = _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/members", params=params, timeout=10)).get("members", [])
        groups = _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/groups", params=params, timeout=10)).get("groups", [])
        docs = _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/documents", timeout=10)).get("documents", [])
        courses = _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/courses", timeout=10)).get("courses", [])
        assigns = _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/assignments", params=params, timeout=10)).get("assignments", [])
        signals = _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/reports/risk-signals", params=params, timeout=10)).get("risk_signals", [])
        invites = _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/invitations", timeout=10)).get("invitations", []) if user.get("role") == "org_main_admin" else []
        tokens = _handle_resp(requests.get(f"{CONNECTORS_ORG}/{org_id}/tokens", timeout=10)).get("tokens", []) if user.get("role") == "org_main_admin" else []
        audits = _handle_resp(requests.get(f"{CONNECTORS_ORG}/audit-logs", params={"org_id": org_id, "limit": 10}, timeout=10)).get("audit_logs", [])
        if user.get("role") == "org_sub_admin":
            audits = [entry for entry in audits if str(entry.get("actor_id")) == str(user.get("user_id"))]
        qr = requests.post(f"{VECTORS_BASE}/org/query", json={"org_id": org_id, "question": req.message, "top_k": 3}, timeout=20)
        excerpts = qr.json().get("results", []) if qr.status_code == 200 else []
        return ov, members, groups, docs, courses, assigns, signals, invites, tokens, audits, excerpts

    ov, members, groups, docs, courses, assigns, signals, invites, tokens, audits, excerpts = await run_in_threadpool(_gather_context)

    members_line = ", ".join(
        f"{m.get('id')}:{m.get('full_name') or m.get('username')} (@{m.get('username')}; {m.get('role')}/{m.get('category')})"
        for m in members[:20]
    ) or "None"
    groups_line = ", ".join(f"{g.get('id')}:{g.get('name')}({g.get('member_count')})" for g in groups[:15]) or "None"
    docs_line = ", ".join(f"{d.get('id')}:{d.get('title')}({d.get('course_type')})" for d in docs[:15]) or "None"
    courses_line = ", ".join(f"{c.get('id')}:{c.get('title')}({c.get('course_type')}/{c.get('status')})" for c in courses[:15]) or "None"
    assign_line = ", ".join(f"{a.get('course_title')}->{a.get('target_type')}:{a.get('target_value')}" for a in assigns[:15]) or "None"
    invites_line = ", ".join(f"{i.get('id')}:{i.get('label')}({i.get('status')})" for i in invites[:10]) or "None"
    tokens_line = ", ".join(f"{t.get('id')}:{t.get('label')}({'revoked' if t.get('revoked') else 'active'})" for t in tokens[:10]) or "None"
    ctx_docs = "\n".join(f"- [{e.get('title')}] {e.get('text', '')[:200]}" for e in excerpts) or "None"

    planner_prompt = (
        f"You are the Jinvexa Organisation Copilot for '{user.get('username')}' (role: {user.get('role')}).\n"
        f"Decide if the admin is asking a QUESTION (informational) or requesting an ACTION (tool call).\n"
        f"Available tools:\n"
        f"- create_group: {{\"name\": str, \"audience_type\": str}}\n"
        f"- add_member: {{\"username\": str, \"full_name\": str, \"role\": \"learner|org_sub_admin\", \"category\": str, \"email\": str, \"department\": str}}\n"
        f"- remove_member: {{\"membership_id\": str}}  (DESTRUCTIVE)\n"
        f"- create_invitation: {{\"label\": str, \"group_id\": str|null, \"audience_type\": str, \"expires_days\": int}}\n"
        f"- revoke_invitation: {{\"invite_id\": str}}  (DESTRUCTIVE)\n"
        f"- publish_course: {{\"course_id\": str}}\n"
        f"- assign_course: {{\"course_id\": str, \"target_type\": \"category|group|member\", \"target_value\": str}}\n"
        f"- create_token: {{\"label\": str, \"expires_hours\": int}}\n"
        f"- revoke_token: {{\"token_id\": str}}  (DESTRUCTIVE)\n\n"
        f"IF the admin asks to perform ONE of these actions, reply ONLY with valid JSON:\n"
        f"{{\"tool\": \"<tool_name>\", \"args\": {{...}}, \"summary\": \"<short description>\"}}\n\n"
        f"OTHERWISE reply normally in concise Markdown using ONLY the live data below:\n"
        f"OVERVIEW: learners={ov.get('learners')}, sub_admins={ov.get('sub_admins')}, courses={ov.get('courses_total')}, published={ov.get('courses_published')}, assignments={ov.get('active_assignments')}, time_minutes={ov.get('total_time_minutes')}, completions={ov.get('lesson_completions')}\n"
        f"MEMBERS: {members_line}\n"
        f"GROUPS: {groups_line}\n"
        f"DOCUMENTS: {docs_line}\n"
        f"COURSES: {courses_line}\n"
        f"ASSIGNMENTS: {assign_line}\n"
        f"INVITATIONS: {invites_line}\n"
        f"ACCESS TOKENS: {tokens_line}\n"
        f"RISK SIGNALS: {json.dumps(signals[:8])}\n"
        f"RECENT AUDIT LOGS: {json.dumps([{'action': a.get('action'), 'actor': a.get('actor_name'), 'source': a.get('source')} for a in audits[:8]])}\n"
        f"ORG DOC EXCERPTS:\n{ctx_docs}\n\n"
        f"ADMIN MESSAGE: {req.message}"
    )

    agents = AgentsClient(product="jinvexa")
    res = await agents.mentoring_chat(user_id=user["user_id"], message=planner_prompt, mode="general", session_id=None, conversation_id=None)
    raw_reply = res.get("response") or "No response generated."

    # Check if the LLM returned a valid tool call JSON; otherwise run deterministic safety nets
    parsed = _extract_json_object(raw_reply)
    if not (parsed and isinstance(parsed.get("tool"), str) and isinstance(parsed.get("args"), dict)):
        parsed = _fallback_destructive_intent(req.message, role=str(user.get("role") or ""))
    if parsed and isinstance(parsed.get("tool"), str) and isinstance(parsed.get("args"), dict):
        tool = parsed["tool"]
        args = parsed["args"]
        if tool in DESTRUCTIVE_TOOLS:
            summary = parsed.get("summary") or f"Execute {tool} with {json.dumps(args)}"
            return {
                "answer": f"Please confirm before I perform this action: **{summary}**",
                "pending_action": {"tool": tool, "args": args, "summary": summary},
                "role": user.get("role"),
                "org_id": org_id,
                "sources": [],
            }
        try:
            exec_res = await run_in_threadpool(_execute_copilot_tool, org_id, user, tool, args)
            return {
                "answer": exec_res["message"],
                "action_executed": exec_res,
                "role": user.get("role"),
                "org_id": org_id,
                "sources": [],
            }
        except HTTPException as exc:
            await run_in_threadpool(lambda: _audit(user, "copilot_action_blocked", org_id=org_id, resource_type="copilot", details={"tool": tool, "reason": exc.detail}, source="copilot"))
            return {"answer": f"Blocked: {exc.detail}", "role": user.get("role"), "org_id": org_id, "sources": []}

    await run_in_threadpool(lambda: _audit(
        user, "copilot_query", org_id=org_id, resource_type="copilot", details={"question": req.message[:160]}, source="copilot"
    ))
    return {
        "answer": raw_reply,
        "role": user.get("role"),
        "org_id": org_id,
        "sources": [{"title": e.get("title"), "score": e.get("score"), "excerpt": (e.get("text") or "")[:200]} for e in excerpts],
    }
