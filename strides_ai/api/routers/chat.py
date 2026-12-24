"""Chat route with SSE streaming."""

import asyncio
import base64
from datetime import date as date_cls, timedelta
import queue
from typing import AsyncIterator
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, Response, StreamingResponse
from sqlmodel import Session
from starlette.concurrency import run_in_threadpool

from ...activity_context import build_activity_card
from ...coach import build_system
from ...config import IMAGE_EXTENSIONS, MAX_FILE_BYTES, SUPPORTED_IMAGE_TYPES, UPLOADS_DIR
from ...db import activities as act_crud
from ...db import chat_turns
from ...db import memories as mem_crud
from ...db import profiles as prof_crud
from ...db import readiness as readiness_crud
from ...db import settings as settings_crud
from ...db.engine import get_engine, get_session
from ...profile import profile_to_text
from ...readiness import BASELINE_DAYS, PROMPT_WINDOW_DAYS, compute_baselines
from ..conversations import ConversationCoordinator

router = APIRouter()


async def _process_attachment(file: UploadFile) -> tuple[dict, str]:
    """Read an uploaded file and return (llm_content_block, db_display_string)."""
    data = await file.read()
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(
            status_code=400,
            detail=f"{file.filename}: file too large (max 20 MB)",
        )

    content_type = (file.content_type or "").split(";")[0].strip()
    if content_type in SUPPORTED_IMAGE_TYPES:
        filename = f"{uuid4()}{IMAGE_EXTENSIONS[content_type]}"
        llm_block = {
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": content_type,
                "data": base64.standard_b64encode(data).decode(),
            },
        }
        db_display = f"![{file.filename}](/uploads/{filename})"
    else:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(
                status_code=400,
                detail=f"{file.filename}: unsupported binary file format; only images and UTF-8 text files are accepted",
            )
        llm_block = {"type": "text", "text": f"--- File: {file.filename} ---\n{text}"}
        db_display = f"📎 {file.filename}"

    return llm_block, db_display


def _build_chat_system(session: Session, mode: str) -> str:
    """Assemble the full system prompt from DB state."""
    memories = mem_crud.get_all(session)
    profile_fields = prof_crud.get_fields(session, mode)
    units = settings_crud.get_unit_system(session)
    profile = profile_to_text(profile_fields, mode, units)
    coach_voice = (profile_fields or {}).get("coach_voice", "")
    activities = [r.model_dump() for r in act_crud.get_all(session)]
    today = date_cls.today()
    readiness_start = (today - timedelta(days=BASELINE_DAYS + PROMPT_WINDOW_DAYS)).isoformat()
    readiness_end = (today + timedelta(days=1)).isoformat()
    readiness_rows = [
        r.model_dump() for r in readiness_crud.list_range(session, readiness_start, readiness_end)
    ]
    return build_system(
        profile,
        [r.model_dump() for r in memories],
        mode=mode,
        activities=activities,
        coach_voice=coach_voice,
        units=units,
        readiness=readiness_rows,
    )


async def _sse_event_stream(
    token_queue: "queue.Queue[str | None]",
    request: Request,
    on_complete=None,
) -> AsyncIterator[str]:
    """Drain token_queue as SSE. Leaving does NOT cancel the turn: it keeps running and its result
    is stored, so the client can come back for it (``GET /chat/active``)."""
    loop = asyncio.get_event_loop()
    while True:
        try:
            chunk = await loop.run_in_executor(None, lambda: token_queue.get(timeout=1.0))
        except queue.Empty:
            if request is not None and await request.is_disconnected():
                return
            continue
        if chunk is None:
            break
        yield f"data: {chunk.replace(chr(10), chr(92) + 'n')}\n\n"
    if on_complete is not None:
        on_complete()
    yield "data: [DONE]\n\n"


@router.post("/chat")
async def chat(
    request: Request,
    message: str = Form(""),
    mode: str = Form("running"),
    files: list[UploadFile] = File(default=[]),
    activity_ids: list[int] = Form(default=[]),
    session: Session = Depends(get_session),
) -> Response:
    coordinator: ConversationCoordinator = request.app.state.conversations
    turn = coordinator.acquire(mode)
    try:
        llm_blocks, file_displays = [], []
        for file in files:
            if not file.filename:
                continue
            block, display = await _process_attachment(file)
            llm_blocks.append(block)
            file_displays.append(display)
        # An activity card is plain text, so it goes into the message itself rather than as an
        # attachment block: every provider can read it, not only those that accept attachments.
        activity_cards, activity_displays = [], []
        for activity_id in activity_ids:
            activity = act_crud.get(session, activity_id)
            if activity is None:
                raise HTTPException(status_code=404, detail=f"Activity {activity_id} not found")
            day_readiness = None
            day_baselines = None
            if activity.date:
                try:
                    when = date_cls.fromisoformat(activity.date[:10])
                except ValueError:
                    when = None
                if when is not None:
                    r_row = readiness_crud.get(session, when.isoformat())
                    if r_row is not None:
                        day_readiness = r_row.model_dump()
                        r_start = (when - timedelta(days=BASELINE_DAYS - 1)).isoformat()
                        r_hist = [
                            r.model_dump()
                            for r in readiness_crud.list_range(session, r_start, when.isoformat())
                        ]
                        day_baselines = compute_baselines(r_hist, when)
            activity_cards.append(
                build_activity_card(
                    activity.model_dump(),
                    settings_crud.get_unit_system(session),
                    readiness=day_readiness,
                    readiness_baselines=day_baselines,
                )
            )
            activity_displays.append(
                f"📎 Activity: {activity.name or 'Untitled'} ({activity.date or '?'})"
            )

        llm_message = "\n\n".join([*activity_cards, message]) if activity_cards else message
        db_parts = file_displays + activity_displays
        saved_message = message
        if db_parts:
            saved_message += "\n\n" + "\n".join(db_parts)
        system = _build_chat_system(session, mode)

        def persist_attachments():
            # Called only after context admission, before the turn is saved or started.
            for block, display in zip(llm_blocks, file_displays):
                if block.get("type") == "image":
                    filename = display.rsplit("/uploads/", 1)[1][:-1]
                    (UPLOADS_DIR / filename).write_bytes(
                        base64.standard_b64decode(block["source"]["data"])
                    )

        await run_in_threadpool(
            coordinator.start,
            turn,
            system,
            llm_message,
            saved_message,
            llm_blocks or None,
            on_admitted=persist_attachments,
        )
    except InterruptedError:
        coordinator.release(turn)
        return JSONResponse({"detail": "Cancelled before starting."}, status_code=499)
    except BaseException:
        coordinator.release(turn)
        raise

    def mark_delivered():
        with Session(get_engine()) as db_session:
            chat_turns.mark_delivered(db_session, turn.turn_id)

    return StreamingResponse(
        _sse_event_stream(turn.tokens, request, mark_delivered),
        media_type="text/event-stream",
    )


@router.get("/chat/active")
def active_turn(mode: str = "running", session: Session = Depends(get_session)) -> dict:
    """The mode's running turn, or its latest finished turn if the client never received it.

    Reading a finished turn marks it delivered, so its events are shown once.
    """
    row = chat_turns.latest(session, mode)
    if row is None or (row.status != "running" and row.delivered):
        return {"turn": None}
    result = chat_turns.to_dict(row)
    if row.status != "running":
        chat_turns.mark_delivered(session, row.id)
    return {"turn": result}


@router.get("/chat/turns/{turn_id}/budget")
def turn_budget(turn_id: int, session: Session = Depends(get_session)) -> dict:
    """What a turn sent, how long it took and why it stopped. Sizes and timings, no content."""
    row = session.get(chat_turns.ChatTurn, turn_id)
    if row is None:
        raise HTTPException(status_code=404, detail="No such chat turn")
    return {
        "turn_id": row.id,
        "mode": row.mode,
        "status": row.status,
        "budget": chat_turns.budget(row),
    }


@router.get("/chat/pending")
def pending_turns(session: Session = Depends(get_session)) -> dict:
    """Modes with a reply in progress or waiting to be seen (drives the Chat tab dot)."""
    return {"modes": chat_turns.pending_modes(session)}


@router.post("/chat/cancel")
def cancel_turn(request: Request, mode: str = "running") -> dict:
    coordinator: ConversationCoordinator = request.app.state.conversations
    return {"cancelled": coordinator.cancel(mode)}
