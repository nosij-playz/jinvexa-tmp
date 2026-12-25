"""FastAPI router for Organisation / Enterprise Learning Layer inside Connectors container."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from Connectors.jinvexa.org_store import org_store

router = APIRouter(prefix="/jinvexa/org", tags=["jinvexa-org-connectors"])


class OrgCreateReq(BaseModel):
    name: str
    org_type: str = "company"
    domain: str = ""
    contact_email: str = ""
    plan: str = "standard"
    quota_users: int = 500
    quota_courses: int = 100
    onboarding_expires_days: int = 7


class OrgStatusReq(BaseModel):
    status: str


class OrgProfileUpdateReq(BaseModel):
    name: Optional[str] = None
    logo_url: Optional[str] = None


class OnboardCompleteReq(BaseModel):
    username: str
    password: str
    full_name: str = ""
    email: str = ""


class MemberAuthReq(BaseModel):
    username: str
    password: str
    allowed_roles: Optional[List[str]] = None


class MemberCreateReq(BaseModel):
    username: str
    password: str
    email: str = ""
    full_name: str = ""
    role: str = "learner"
    category: str = "employee"
    external_id: str = ""
    department: str = ""
    scope_unit_ids: List[str] = []
    scope_group_ids: List[str] = []


class CsvImportReq(BaseModel):
    csv_text: str
    default_password: str = "Welcome@123"


class UnitCreateReq(BaseModel):
    name: str
    parent_unit_id: Optional[str] = None


class GroupCreateReq(BaseModel):
    name: str
    description: str = ""
    audience_type: str = "employee"
    unit_id: Optional[str] = None
    created_by: str = ""


class GroupMemberReq(BaseModel):
    membership_id: str


class InviteCreateReq(BaseModel):
    label: str
    group_id: Optional[str] = None
    audience_type: str = "employee"
    required_fields: List[str] = ["full_name", "email", "department"]
    expires_days: int = 14
    created_by: str = ""


class InviteRegisterReq(BaseModel):
    username: str
    password: str
    email: str = ""
    full_name: str = ""
    category: str = ""
    external_id: str = ""
    department: str = ""


class DocCreateReq(BaseModel):
    title: str
    description: str = ""
    category: str = "General"
    course_type: str = "course"
    audience_type: str = "employee"
    doc_version: int = 1
    file_path: Optional[str] = None
    filename: Optional[str] = None
    content: str = ""
    uploaded_by: str = ""


class CourseCreateReq(BaseModel):
    title: str
    description: str = ""
    course_type: str = "course"
    audience_type: str = "employee"
    target_role: str = ""
    duration_hours: float = 4
    level: str = "beginner"
    assessment_required: bool = True
    reference_doc_ids: List[str] = []
    syllabus: Dict[str, Any] = {}
    citations: List[Dict[str, Any]] = []
    status: str = "pending_approval"
    created_by: str = ""


class AssignReq(BaseModel):
    course_id: str
    target_type: str
    target_value: str
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    mandatory: bool = True
    assigned_by: str = ""


class EventReq(BaseModel):
    user_id: str
    course_id: Optional[str] = None
    event_type: str
    duration_seconds: int = 0
    metadata: Dict[str, Any] = {}
    ip_address: str = ""
    device_info: str = ""


class TokenCreateReq(BaseModel):
    label: str
    scopes: List[str] = ["read:all"]
    expires_hours: int = 24
    expires_at: Optional[str] = None
    created_by: str = ""


class TokenVerifyReq(BaseModel):
    token: str


class AuditReq(BaseModel):
    actor_id: str
    actor_role: str
    action: str
    org_id: Optional[str] = None
    actor_name: str = ""
    resource_type: str = ""
    resource_id: str = ""
    details: Dict[str, Any] = {}
    source: str = "ui"


# ==================== PLATFORM & ONBOARDING ====================

@router.post("/organisations")
def create_org(req: OrgCreateReq):
    return org_store.create_organisation(req.model_dump())


@router.get("/platform/summary")
def platform_summary():
    return org_store.platform_summary()


@router.get("/organisations/{org_id}")
def get_org(org_id: str):
    o = org_store.get_organisation(org_id)
    if not o:
        raise HTTPException(status_code=404, detail="Organisation not found")
    return o


@router.post("/organisations/{org_id}/onboarding-link")
def reissue_onboarding(org_id: str, expires_days: int = 7):
    res = org_store.reissue_onboarding_token(org_id, expires_days=expires_days)
    if not res:
        raise HTTPException(status_code=404, detail="Organisation not found")
    return res


@router.patch("/organisations/{org_id}/profile")
def update_org_profile(org_id: str, req: OrgProfileUpdateReq):
    res = org_store.update_organisation_profile(org_id, name=req.name, logo_url=req.logo_url)
    if not res:
        raise HTTPException(status_code=404, detail="Organisation not found")
    return res


@router.post("/organisations/{org_id}/status")
def set_org_status(org_id: str, status: str):
    try:
        res = org_store.set_organisation_status(org_id, status)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not res:
        raise HTTPException(status_code=404, detail="Organisation not found")
    return res


@router.get("/onboarding/{token}")
def check_onboarding(token: str):
    o = org_store.get_org_by_onboarding_token(token)
    if not o:
        raise HTTPException(status_code=404, detail="Invalid onboarding link")
    return o


@router.post("/onboarding/{token}")
def complete_onboarding(token: str, req: OnboardCompleteReq):
    try:
        return org_store.complete_org_onboarding(token, req.username, req.password, req.full_name, req.email)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


# ==================== MEMBERS & AUTH ====================

@router.post("/auth/authenticate")
def auth_member(req: MemberAuthReq):
    m = org_store.authenticate_member(req.username, req.password, allowed_roles=req.allowed_roles)
    if not m:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    return m


@router.get("/{org_id}/members")
def list_members(org_id: str, scope_groups: Optional[str] = None):
    sg = [g.strip() for g in scope_groups.split(",") if g.strip()] if scope_groups is not None else None
    return {"members": org_store.list_members(org_id, scope_group_ids=sg)}


@router.post("/{org_id}/members")
def create_member(org_id: str, req: MemberCreateReq):
    try:
        return org_store.create_member(org_id=org_id, **req.model_dump())
    except ValueError as exc:
        msg = str(exc)
        if "QUOTA_USERS_EXCEEDED" in msg:
            raise HTTPException(status_code=403, detail=msg) from exc
        raise HTTPException(status_code=400, detail=msg) from exc
    except Exception as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.delete("/{org_id}/members/{membership_id}")
def delete_member(org_id: str, membership_id: str):
    if not org_store.delete_member(org_id, membership_id):
        raise HTTPException(status_code=404, detail="Member not found or cannot delete main admin")
    return {"status": "deleted"}


@router.post("/{org_id}/members/import-csv")
def import_csv(org_id: str, req: CsvImportReq):
    return org_store.import_members_csv(org_id, req.csv_text, req.default_password)


# ==================== UNITS, GROUPS & INVITATIONS ====================

@router.get("/{org_id}/units")
def list_units(org_id: str):
    return {"units": org_store.list_units(org_id)}


@router.post("/{org_id}/units")
def create_unit(org_id: str, req: UnitCreateReq):
    return org_store.create_unit(org_id, req.name, req.parent_unit_id)


@router.get("/{org_id}/groups")
def list_groups(org_id: str, scope_groups: Optional[str] = None):
    sg = [g.strip() for g in scope_groups.split(",") if g.strip()] if scope_groups is not None else None
    return {"groups": org_store.list_groups(org_id, scope_group_ids=sg)}


@router.post("/{org_id}/groups")
def create_group(org_id: str, req: GroupCreateReq):
    return org_store.create_group(org_id, **req.model_dump())


@router.post("/{org_id}/groups/{group_id}/members")
def add_group_member(org_id: str, group_id: str, req: GroupMemberReq):
    return org_store.add_group_member(org_id, group_id, req.membership_id)


@router.get("/{org_id}/invitations")
def list_invitations(org_id: str):
    return {"invitations": org_store.list_invitations(org_id)}


@router.post("/{org_id}/invitations")
def create_invitation(org_id: str, req: InviteCreateReq):
    return org_store.create_invitation(org_id, **req.model_dump())


@router.post("/{org_id}/invitations/{invite_id}/revoke")
def revoke_invitation(org_id: str, invite_id: str):
    if not org_store.revoke_invitation(org_id, invite_id):
        raise HTTPException(status_code=404, detail="Invitation not found")
    return {"status": "revoked"}


@router.get("/invitations/{token}")
def inspect_invitation(token: str):
    inv = org_store.get_invitation_by_token(token)
    if not inv:
        raise HTTPException(status_code=404, detail="Invalid invitation link")
    return inv


@router.post("/invitations/{token}/register")
def register_invitation(token: str, req: InviteRegisterReq):
    try:
        return org_store.register_via_invitation(token, req.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


# ==================== DOCUMENTS, COURSES & ASSIGNMENTS ====================

@router.get("/{org_id}/documents")
def list_docs(org_id: str):
    return {"documents": org_store.list_documents(org_id)}


@router.get("/{org_id}/documents/{doc_id}")
def get_doc(org_id: str, doc_id: str):
    d = org_store.get_document(org_id, doc_id)
    if not d:
        raise HTTPException(status_code=404, detail="Document not found")
    return d


@router.post("/{org_id}/documents")
def create_doc(org_id: str, req: DocCreateReq):
    return org_store.create_document(org_id, req.model_dump())


@router.get("/{org_id}/courses")
def list_courses(org_id: str):
    return {"courses": org_store.list_org_courses(org_id)}


@router.get("/{org_id}/courses/{course_id}")
def get_course(org_id: str, course_id: str):
    c = org_store.get_org_course(org_id, course_id)
    if not c:
        raise HTTPException(status_code=404, detail="Course not found")
    return c


@router.post("/{org_id}/courses")
def create_course(org_id: str, req: CourseCreateReq):
    try:
        return org_store.create_org_course(org_id, req.model_dump())
    except ValueError as exc:
        msg = str(exc)
        if "QUOTA_COURSES_EXCEEDED" in msg:
            raise HTTPException(status_code=403, detail=msg) from exc
        raise HTTPException(status_code=400, detail=msg) from exc


@router.post("/{org_id}/courses/{course_id}/publish")
def publish_course(org_id: str, course_id: str):
    c = org_store.publish_org_course(org_id, course_id)
    if not c:
        raise HTTPException(status_code=404, detail="Course not found")
    return c


@router.get("/{org_id}/assignments")
def list_assignments(org_id: str, scope_groups: Optional[str] = None):
    scope = None if scope_groups is None else [value for value in scope_groups.split(",") if value]
    return {"assignments": org_store.list_assignments(org_id, scope)}


@router.post("/{org_id}/assignments")
def create_assignment(org_id: str, req: AssignReq):
    return org_store.create_assignment(org_id, req.course_id, req.model_dump(exclude={"course_id"}))


@router.get("/{org_id}/learner-assignments")
def learner_assignments(org_id: str, user_id: str, membership_id: str, category: str = ""):
    return {"assignments": org_store.list_learner_assignments(org_id, user_id, membership_id, category)}


# ==================== EVENTS, REPORTS, RISK SIGNALS & TOKENS ====================

@router.post("/{org_id}/events")
def record_event(org_id: str, req: EventReq):
    return org_store.record_event(org_id, req.model_dump())


@router.get("/{org_id}/reports/overview")
def reports_overview(org_id: str, scope_groups: Optional[str] = None):
    scope = None if scope_groups is None else [value for value in scope_groups.split(",") if value]
    return org_store.reports_overview(org_id, scope)


@router.get("/{org_id}/reports/risk-signals")
def risk_signals(org_id: str, scope_groups: Optional[str] = None):
    scope = None if scope_groups is None else [value for value in scope_groups.split(",") if value]
    return {"risk_signals": org_store.compute_risk_signals(org_id, scope)}


@router.get("/{org_id}/reports/members/{membership_id}")
def member_report(org_id: str, membership_id: str):
    rep = org_store.member_detailed_report(org_id, membership_id)
    if not rep:
        raise HTTPException(status_code=404, detail="Member not found")
    return rep


@router.get("/{org_id}/tokens")
def list_tokens(org_id: str):
    return {"tokens": org_store.list_access_tokens(org_id)}


@router.post("/{org_id}/tokens")
def create_token(org_id: str, req: TokenCreateReq):
    try:
        return org_store.create_access_token(org_id, **req.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{org_id}/tokens/{token_id}/revoke")
def revoke_token(org_id: str, token_id: str):
    if not org_store.revoke_access_token(org_id, token_id):
        raise HTTPException(status_code=404, detail="Token not found")
    return {"status": "revoked"}


@router.post("/{org_id}/tokens/verify")
def verify_token(org_id: str, req: TokenVerifyReq):
    tok = org_store.verify_access_token(org_id, req.token)
    if not tok:
        raise HTTPException(status_code=403, detail="Invalid, expired, or revoked organisation access token")
    return tok


@router.post("/audit-logs")
def log_audit(req: AuditReq):
    return org_store.log_audit(**req.model_dump())


@router.get("/audit-logs")
def list_audit_logs(org_id: Optional[str] = None, limit: int = 100):
    return {"audit_logs": org_store.list_audit_logs(org_id=org_id, limit=limit)}


@router.post("/lifecycle/expire")
def lifecycle_expire():
    return org_store.run_lifecycle_expiry()
