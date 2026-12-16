"""Build a house's chat system prompt and its tool list (no model call) and show every line
naming someone from the house this came from. The tools are said for the house the way the
model call says them (house_identity.tools_for_this_house), with a message that turns on
every keyword-gated tool. Run inside the vessel container:
  docker compose exec -T vessel python /house/tools/prompt_names.py --owner <username>
Exit 1 if any such line is found."""
import argparse, json, os, re, sys
from pathlib import Path
sys.path.insert(0, "/app/backend")

NAMES = re.compile(r"\b(Cass|Cassandra|Kohl|Kohlbern|RoboKohl|Daedalus|Chapter House|Solenne|Hearthweave)\b")

ap = argparse.ArgumentParser(); ap.add_argument("--owner", required=True); ap.add_argument("--show", action="store_true")
a = ap.parse_args()
from config import DATA_DIR
from database.daemon import get_daemon_id, get_daemon_entity_name
from users import UserManager
from conversations import ConversationManager
from memory import ThreadManager, OpenQuestionManager
from continuous_context import build_continuous_context
links = json.loads((Path(os.getenv("BABELR_DIR") or Path(DATA_DIR) / "babelr") .joinpath("links.json").read_text()))
did = get_daemon_id()
name = get_daemon_entity_name(did)
ctx = build_continuous_context(user_id=links[a.owner], conversation_id=None, user_manager=UserManager(),
                               thread_manager=ThreadManager(did), question_manager=OpenQuestionManager(did),
                               conversation_manager=ConversationManager(), daemon_name=name, daemon_id=did)
p = ctx.system_prompt
if a.show:
    print(p)
hits = [(i, l) for i, l in enumerate(p.splitlines(), 1) if NAMES.search(l)]
print(f"daemon: {name}; prompt: {len(p)} chars; lines naming the old house: {len(hits)}")
for i, l in hits:
    print(f"{i:4}: {l[:220]}")

import agent_client
from house_identity import tools_for_this_house
client = agent_client.CassAgentClient.__new__(agent_client.CassAgentClient)
client.enable_memory_tools = client.enable_tools = True
client.daemon_id = did
EVERY_KEYWORD = ("calendar schedule task todo roadmap feature bug self develop growth relationship research "
                 "wiki goal file journal people remember lookup search web music image plan dream wonderland "
                 "email letter testing outreach reach out session interview")
tools = tools_for_this_house(agent_client.CassAgentClient.get_tools(client, message=EVERY_KEYWORD))
tool_hits = []


def walk(node, path):
    if isinstance(node, dict):
        for k, v in node.items():
            walk(v, path + [k])
    elif isinstance(node, list):
        for i, v in enumerate(node):
            walk(v, path + [str(i)])
    elif isinstance(node, str) and NAMES.search(node):
        tool_hits.append(("/".join(path), node))


for t in tools:
    walk(t, [t.get("name", "?")])
print(f"tools: {len(tools)}; strings naming the old house: {len(tool_hits)}")
for where, text in tool_hits:
    print(f"  {where}: {text[:200]}")
sys.exit(1 if hits or tool_hits else 0)
