"""Each company's name, colour and logo, and the product's own name."""

import re

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from app.core.audit import note
from app.core.auth import require_admin, require_member
from app.core.settings import setting

router = APIRouter()

DEFAULT_PRODUCT = "Enterprise Knowledge Assistant"
MAX_LOGO_BYTES = 512 * 1024
# PNG and JPEG only, recognised by their first bytes. SVG can carry scripts.
LOGO_TYPES = {b"\x89PNG\r\n\x1a\n": "image/png", b"\xff\xd8\xff": "image/jpeg"}
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def product_name() -> str:
    return setting("PRODUCT_NAME") or DEFAULT_PRODUCT


def contrast_with_white(colour: str) -> float:
    """WCAG contrast ratio of white text on this colour."""

    def channel(value: int) -> float:
        value /= 255
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4

    r, g, b = (int(colour[i:i + 2], 16) for i in (1, 3, 5))
    luminance = 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)
    return 1.05 / (luminance + 0.05)


def logo_path(request: Request, workspace_id: str):
    return request.app.state.workspaces.folder(workspace_id) / "brand" / "logo"


def branding(request: Request, workspace_id: str) -> dict:
    workspace = request.app.state.platform.workspace(workspace_id)
    return {
        "company": workspace["name"],
        "accent": workspace["accent"],
        "has_logo": logo_path(request, workspace_id).exists(),
        "product": product_name(),
    }


class Brand(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    company: str | None = Field(default=None, min_length=1, max_length=200)
    # "" goes back to the default colour.
    accent: str | None = Field(default=None, max_length=7)


@router.get("/branding")
def get_branding(request: Request):
    user = require_member(request)
    return branding(request, user["workspace_id"])


@router.put("/branding", dependencies=[Depends(require_admin)])
def set_branding(body: Brand, request: Request):
    workspace_id = require_member(request)["workspace_id"]
    if body.accent and not HEX.match(body.accent):
        raise HTTPException(400, "Choose a colour such as #0F6B6B")
    if body.accent and contrast_with_white(body.accent) < 4.5:
        raise HTTPException(400, "That colour is too light for white text on buttons. Choose a darker one.")
    request.app.state.platform.update_workspace(workspace_id, body.company, body.accent)
    note(request, "Changed the company's name or colour")
    return branding(request, workspace_id)


@router.get("/branding/logo")
def get_logo(request: Request):
    path = logo_path(request, require_member(request)["workspace_id"])
    if not path.exists():
        raise HTTPException(404, "No logo")
    data = path.read_bytes()
    kind = next(t for magic, t in LOGO_TYPES.items() if data.startswith(magic))
    return Response(data, media_type=kind, headers={"Cache-Control": "private, no-cache"})


@router.put("/branding/logo", dependencies=[Depends(require_admin)])
def set_logo(file: UploadFile, request: Request):
    data = file.file.read(MAX_LOGO_BYTES + 1)
    if len(data) > MAX_LOGO_BYTES:
        raise HTTPException(413, "Use a logo under 512 KB")
    if not any(data.startswith(magic) for magic in LOGO_TYPES):
        raise HTTPException(400, "Use a PNG or JPEG image")
    path = logo_path(request, require_member(request)["workspace_id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    note(request, "Changed the logo")
    return {"has_logo": True}


@router.delete("/branding/logo", dependencies=[Depends(require_admin)])
def remove_logo(request: Request):
    logo_path(request, require_member(request)["workspace_id"]).unlink(missing_ok=True)
    note(request, "Removed the logo")
    return {"has_logo": False}
