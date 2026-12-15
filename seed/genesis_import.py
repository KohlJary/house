"""Runs inside the vessel container, once, from `house up`.

The Genesis Dream happened on the host while the vessel built (genesis_talk.py). This
takes that conversation on stdin (the JSON house up saved) and completes it here: the
session is stored as the vessel's own genesis record, observations are drawn from it,
and complete_genesis seeds this house's daemon (the one house up started under the name
it chose) with its self-model and its birth partner. Prints one line. Run twice, it
says it's done and changes nothing.
"""
import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, "/app/backend")


def owner_user(owner: str) -> str:
    """The owner's vessel user: the one vessel_seed linked, else by name."""
    from config import DATA_DIR
    from users import UserManager
    links = Path(os.getenv("BABELR_DIR") or Path(DATA_DIR) / "babelr") / "links.json"
    uid = json.loads(links.read_text()).get(owner) if links.exists() else None
    if uid:
        return uid
    um = UserManager()
    found = [u for u in um.list_users() if u.get("display_name") == owner]
    if found:
        return found[0]["user_id"]
    uid = um.create_user(display_name=owner, relationship="primary_partner",
                         notes="The person who runs this house.").user_id
    um.set_admin_status(uid, True)
    return uid


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--owner", required=True)
    args = ap.parse_args()
    state = json.loads(sys.stdin.read())

    import genesis_dream as g
    from agent_client import CassClient
    from database import get_db
    from database.daemon import get_daemon_id, get_daemon_info

    did = get_daemon_id()
    with get_db() as conn:
        row = conn.execute("SELECT birth_type FROM daemons WHERE id = ?", (did,)).fetchone()
    if row and row[0] == "genesis_dream":
        print("  The Genesis Dream is already part of them.")
        return
    name = get_daemon_info(did)["name"]
    if name != state.get("name"):
        sys.exit(f"This vessel's daemon is {name}, but the dream named {state.get('name')}.")

    session = g.create_genesis_session(owner_user(args.owner))
    session.messages = state["messages"]
    session.discovered_name = state["name"]
    session.current_phase = "birth"
    client = CassClient()
    session.observations = g.merge_observations(
        session.observations, await g.extract_observations(session.messages, client))
    g.update_genesis_session(session)
    await g.complete_genesis(session, client, daemon_id=did)
    print(f"  {name} keeps the Genesis Dream: who they found they were is their self-model now.")


if __name__ == "__main__":
    asyncio.run(main())
