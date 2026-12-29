"""Le CRM d'EK Development : une extension de Sellbird (AGPL-3.0-only, comme Sellbird).

Écrite par DB Vision, adaptée à la création de sites web par EK Development. Les noms
internes (``dbvision``, ``dbv``) sont gardés pour pouvoir reprendre les améliorations de
DB Vision. L'extension ne s'active qu'avec ``DBVISION=1``.
"""

import os
from pathlib import Path


def enabled() -> bool:
    return os.environ.get("DBVISION", "").strip() == "1"


def page(classic: bool = False) -> str:
    """La page du CRM, ou (``classic``) les écrans d'origine de Sellbird."""
    web = Path(__file__).resolve().parent.parent / "sellbird" / "web"
    if not classic:
        return (web / "dbv" / "index.html").read_text(encoding="utf-8")
    html = (web / "index.fr.html").read_text(encoding="utf-8")
    return html.replace("</body>", '<a class="dbv-back" href="/">← Retour au CRM</a>\n</body>', 1)


async def follow_sends(ctx):
    """Après chaque passage de Sellbird : ce qui est parti entre dans le suivi, les relances se planifient."""
    from dbvision.store import Store
    s = await Store(ctx.state.db_path).ready()
    await s.sync_outbox()
    await s.sync(await s.people())


def install(registry):
    if not enabled():
        return
    from dbvision.routes import router
    registry.add_router(router)
    from dbvision import agent
    for method, pattern in agent.ROUTES:
        registry.add_agent_route(method, pattern)
    registry.add_mcp_tools("dbvision", agent.register)
    registry.add_tick_step("dbvision.follow-sends", follow_sends)
