"""Who may talk to Luna on the messaging channels: pairing requests and approved guests.

Deliberately not under /api/channels/: those paths skip Luna's access token
because third parties call them, and approving a sender is an owner action.

  GET    /api/channel-access                    pending codes and approved guests
  POST   /api/channel-access/approve  {code}    approve a pairing code
  POST   /api/channel-access/deny     {code}    turn a pairing code down
  DELETE /api/channel-access/guests/{key}       remove a guest and delete their history and notes
"""
from fastapi import APIRouter, Body, HTTPException

from server.services.channels import pairing as channel_pairing

router = APIRouter(prefix="/api/channel-access", tags=["channels"])


@router.get("")
def list_access():
    return channel_pairing.status()


@router.post("/approve")
def approve(payload: dict = Body(default={})):
    try:
        return channel_pairing.approve(str(payload.get("code", "")))
    except channel_pairing.PairingError as e:
        raise HTTPException(404, str(e)) from e


@router.post("/deny")
def deny(payload: dict = Body(default={})):
    if not channel_pairing.deny(str(payload.get("code", ""))):
        raise HTTPException(404, "No pending request with that code.")
    return {"ok": True}


@router.delete("/guests/{key}")
def revoke(key: str):
    if not channel_pairing.revoke(key):
        raise HTTPException(404, "No approved guest with that key.")
    return {"ok": True}
