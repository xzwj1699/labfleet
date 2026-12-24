from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

import httpx

from .config import get_data_dir
from .models import ConversationRef


def get_conv_cache_path() -> Path:
    return get_data_dir() / "conversations_cache.json"


def save_conversations_cache(convs: list[ConversationRef], path: Optional[Path] = None) -> None:
    p = path or get_conv_cache_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        json.dumps([c.model_dump(mode="json") for c in convs], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def load_conversations_cache(path: Optional[Path] = None) -> list[ConversationRef]:
    p = path or get_conv_cache_path()
    if not p.is_file():
        return []
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        return [ConversationRef.model_validate(item) for item in raw]
    except Exception:
        return []


def fetch_antigravity_conversations_sync(include_archived: bool = False) -> list[ConversationRef]:
    """Read-only fetch from local Antigravity ConversationService when env vars exist; else cache."""
    addr = os.environ.get("ANTIGRAVITY_LS_ADDRESS")
    csrf = os.environ.get("ANTIGRAVITY_CSRF_TOKEN")
    if addr and csrf:
        try:
            url = f"http://{addr}/product.v1.ConversationService/ListConversations"
            resp = httpx.post(
                url,
                headers={
                    "Content-Type": "application/json",
                    "Connect-Protocol-Version": "1",
                    "x-antigravity-csrf-token": csrf,
                },
                json={"pageSize": 100, "includeArchived": include_archived},
                timeout=3.0,
            )
            if resp.status_code == 200:
                data = resp.json()
                convs: list[ConversationRef] = []
                for c in data.get("conversations", []):
                    ann = c.get("annotations", {})
                    st = c.get("state", {})
                    title = ann.get("title") or st.get("summary", "")[:60] or "(untitled)"
                    convs.append(
                        ConversationRef(
                            id=c["id"],
                            title=title,
                            summary=st.get("summary", "")[:240],
                            run_state=st.get("runState", "RUN_STATE_IDLE"),
                            update_time=st.get("updateTime", ""),
                            archived=bool(ann.get("archived", False)),
                        )
                    )
                save_conversations_cache(convs)
                return convs
        except Exception:
            pass
    return load_conversations_cache()


async def fetch_antigravity_conversations(include_archived: bool = False) -> list[ConversationRef]:
    addr = os.environ.get("ANTIGRAVITY_LS_ADDRESS")
    csrf = os.environ.get("ANTIGRAVITY_CSRF_TOKEN")
    if addr and csrf:
        try:
            url = f"http://{addr}/product.v1.ConversationService/ListConversations"
            async with httpx.AsyncClient(timeout=3.0) as client:
                resp = await client.post(
                    url,
                    headers={
                        "Content-Type": "application/json",
                        "Connect-Protocol-Version": "1",
                        "x-antigravity-csrf-token": csrf,
                    },
                    json={"pageSize": 100, "includeArchived": include_archived},
                )
            if resp.status_code == 200:
                data = resp.json()
                convs: list[ConversationRef] = []
                for c in data.get("conversations", []):
                    ann = c.get("annotations", {})
                    st = c.get("state", {})
                    title = ann.get("title") or st.get("summary", "")[:60] or "(untitled)"
                    convs.append(
                        ConversationRef(
                            id=c["id"],
                            title=title,
                            summary=st.get("summary", "")[:240],
                            run_state=st.get("runState", "RUN_STATE_IDLE"),
                            update_time=st.get("updateTime", ""),
                            archived=bool(ann.get("archived", False)),
                        )
                    )
                save_conversations_cache(convs)
                return convs
        except Exception:
            pass
    return load_conversations_cache()
