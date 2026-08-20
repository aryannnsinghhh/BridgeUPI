import json
import time
from concurrent.futures import ThreadPoolExecutor

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.core.crypto import server_key_holder
from app.core.demo import create_packet, paise_to_amount
from app.core.idempotency import idempotency_service
from app.core.ingestion import ingest_packet
from app.core.mesh import mesh_simulator
from app.core.schemas import BridgeScheduleRequest, DemoSendRequest, IngestResult, MeshPacket
from app.db.repositories import list_accounts, list_transactions
from app.db.session import SessionLocal, get_db

router = APIRouter(prefix="/api")


@router.get("/server-key")
def get_server_key() -> dict[str, str]:
    return {
        "publicKey": server_key_holder.public_key_base64(),
        "algorithm": "RSA-2048 / OAEP-SHA256",
        "hybridScheme": "RSA-OAEP encrypts an AES-256-GCM session key",
    }


@router.post("/demo/send")
def demo_send(req: DemoSendRequest) -> dict:
    packet = create_packet(req.senderVpa, req.receiverVpa, req.amount, req.pin, req.ttl)
    start_device = req.startDevice or "phone-sender"
    mesh_simulator.inject(start_device, packet)
    return {
        "packetId": packet.packetId,
        "ciphertextPreview": packet.ciphertext[:64] + "...",
        "ttl": packet.ttl,
        "injectedAt": start_device,
    }


@router.get("/mesh/state")
def mesh_state() -> dict:
    return {"devices": mesh_simulator.state(), "idempotencyCacheSize": idempotency_service.size()}


@router.post("/mesh/gossip")
def mesh_gossip() -> dict:
    return mesh_simulator.gossip_once()


@router.post("/mesh/flush")
def mesh_flush() -> dict:
    uploads = mesh_simulator.collect_bridge_uploads()

    def upload_one(index_and_upload):
        index, upload = index_and_upload
        with SessionLocal() as db:
            result = ingest_packet(db, upload.packet, upload.bridge_node_id, 5 - upload.packet.ttl)
        return {
            "bridgeNode": upload.bridge_node_id,
            "packetId": upload.packet.packetId[:8],
            "outcome": result.outcome,
            "reason": result.reason or "",
            "transactionId": result.transactionId if result.transactionId is not None else -1,
            "attempt": index,
        }

    with ThreadPoolExecutor(max_workers=max(1, min(8, len(uploads)))) as pool:
        results = list(pool.map(upload_one, enumerate(uploads)))

    return {"uploadsAttempted": len(uploads), "results": results}


@router.post("/mesh/bridges")
def configure_bridges(req: BridgeScheduleRequest) -> dict:
    """Pick which phones walk outside, and how many seconds in they get a signal."""
    try:
        mesh_simulator.configure_internet(req.schedule)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"schedule": mesh_simulator.internet_schedule(), "devices": mesh_simulator.state()}


@router.get("/mesh/flush-staggered")
def mesh_flush_staggered() -> StreamingResponse:
    """Bridges upload as each one gets a signal, streamed live over SSE.

    One packet held by three bridges that surface at 0s / 3s / 7s produces one
    SETTLED and two DUPLICATE_DROPPED - idempotency across time, not just across
    a concurrent burst.
    """
    uploads = mesh_simulator.collect_scheduled_uploads()

    def sse(payload: dict) -> str:
        return f"data: {json.dumps(payload)}\n\n"

    def stream():
        started = time.monotonic()
        yield sse(
            {
                "type": "start",
                "uploadsScheduled": len(uploads),
                "schedule": [
                    {
                        "bridgeNode": upload.bridge_node_id,
                        "atSeconds": upload.at_seconds,
                        "packetId": upload.packet.packetId[:8],
                    }
                    for upload in uploads
                ],
            }
        )
        for index, upload in enumerate(uploads):
            remaining = upload.at_seconds - (time.monotonic() - started)
            if remaining > 0:
                time.sleep(remaining)
            with SessionLocal() as db:
                result = ingest_packet(db, upload.packet, upload.bridge_node_id, 5 - upload.packet.ttl)
            yield sse(
                {
                    "type": "upload",
                    "index": index,
                    "bridgeNode": upload.bridge_node_id,
                    "scheduledAtSeconds": upload.at_seconds,
                    "actualAtSeconds": round(time.monotonic() - started, 2),
                    "packetId": upload.packet.packetId[:8],
                    "packetHash": result.packetHash[:16],
                    "outcome": result.outcome,
                    "reason": result.reason or "",
                    "transactionId": result.transactionId,
                }
            )
        yield sse({"type": "done", "elapsedSeconds": round(time.monotonic() - started, 2)})

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/mesh/reset")
def mesh_reset() -> dict[str, str]:
    mesh_simulator.reset_mesh()
    idempotency_service.clear()
    return {"status": "mesh and idempotency cache cleared"}


@router.post("/bridge/ingest", response_model=IngestResult)
def bridge_ingest(
    packet: MeshPacket,
    db: Session = Depends(get_db),
    x_bridge_node_id: str = Header(default="unknown", alias="X-Bridge-Node-Id"),
    x_hop_count: int = Header(default=0, alias="X-Hop-Count"),
) -> IngestResult:
    return ingest_packet(db, packet, x_bridge_node_id, x_hop_count)


@router.get("/accounts")
def accounts(db: Session = Depends(get_db)) -> list[dict]:
    return [
        {"vpa": account.vpa, "holderName": account.holder_name, "balance": paise_to_amount(account.balance_paise)}
        for account in list_accounts(db)
    ]


@router.get("/transactions")
def transactions(db: Session = Depends(get_db)) -> list[dict]:
    return [
        {
            "id": tx.id,
            "packetHash": tx.packet_hash,
            "senderVpa": tx.sender_vpa,
            "receiverVpa": tx.receiver_vpa,
            "amount": paise_to_amount(tx.amount_paise),
            "signedAt": tx.signed_at.isoformat(),
            "settledAt": tx.settled_at.isoformat(),
            "bridgeNodeId": tx.bridge_node_id,
            "hopCount": tx.hop_count,
            "status": tx.status,
        }
        for tx in list_transactions(db)
    ]
