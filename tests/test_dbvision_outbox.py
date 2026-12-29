"""Un seul expéditeur : ce qu'Elias valide entre dans la file de Sellbird, et rien d'autre."""

import pytest

from dbvision import store as st
from dbvision.store import Refused
from tests.test_dbvision import add, clock, first_email, no_settings, opened, s  # noqa: F401  (fixtures)

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def address(monkeypatch):
    async def check(email):
        return address.answer
    address.answer = "verified"
    monkeypatch.setattr(st, "verify_address", check)
    return address


async def outbox(s):  # noqa: F811
    return await s.rows("SELECT * FROM outbox ORDER BY created_at")


async def sent(s, oid):  # noqa: F811
    await s.run("UPDATE outbox SET status = 'sent', sent_at = '2027-01-11T09:00:00' WHERE id = ?", (oid,))


async def test_nothing_is_queued_before_the_click(s):  # noqa: F811
    p = await add(s)
    card = await first_email(s)
    assert await outbox(s) == []
    await s.approve(card["id"])
    row, = await outbox(s)
    assert (row["status"], row["approved_by"], row["step"], row["to_email"], row["subject"], row["body"]) == \
        ("approved", "you", 1, p["email"], card["subject"], card["body"])
    day = await s.day()
    assert not day["emails"] and [x["id"] for x in day["queued"]] == [card["id"]] and day["sending"]["waiting"] == 1
    assert (await s.person(p["id"]))["status"] == "nouveau" and day["done"]["emails"] == 0   # validé n'est pas parti
    for again in (s.approve(card["id"]), s.email_sent(card["id"]), s.edit_email(card["id"], "a", "b")):
        with pytest.raises(Refused):
            await again
    assert len(await outbox(s)) == 1


async def test_a_real_send_starts_the_follow_up_once(s):  # noqa: F811
    p = await add(s)
    card = await first_email(s)
    await s.approve(card["id"])
    await sent(s, (await outbox(s))[0]["id"])
    for _ in range(2):
        await s.sync_outbox()
    assert await opened(s, p["id"]) == [("call", "", "2027-01-14")]
    log, = await s.rows("SELECT * FROM dbv_log WHERE kind = 'email'")
    assert log["day"] == "2027-01-11" and (await s.person(p["id"]))["status"] == "contacte"
    with pytest.raises(Refused):   # parti pour de vrai : ça ne s'annule pas
        await s.undo_email(log["id"])


async def test_the_follow_up_is_step_two(s, clock):  # noqa: F811
    p = await add(s, phone="")
    await s.approve((await first_email(s))["id"])
    await sent(s, (await outbox(s))[0]["id"])
    await s.sync_outbox()
    clock.day = st.date(2027, 1, 18)
    follow = (await s.day())["follow"][0]
    await s.approve(follow["id"])
    assert [r["step"] for r in await s.rows("SELECT step FROM outbox ORDER BY step")] == [1, 2]


async def test_can_be_taken_back_until_it_leaves(s):  # noqa: F811
    await add(s)
    card = await first_email(s)
    await s.approve(card["id"])
    await s.unapprove(card["id"])
    assert (await outbox(s))[0]["status"] == "rejected" and (await first_email(s))["id"] == card["id"]
    await s.edit_email(card["id"], "votre site internet", card["body"])
    await s.approve(card["id"])
    row = next(r for r in await outbox(s) if r["status"] == "approved")
    assert row["subject"] == "votre site internet"
    await sent(s, row["id"])
    with pytest.raises(Refused):
        await s.unapprove(card["id"])


async def test_a_held_email_comes_back_with_its_reason(s):  # noqa: F811
    await add(s)
    card = await first_email(s)
    for status, error, words in (("failed", "boîte pleine", "a échoué"), ("pending_review", "", "retenu"), ("failed", st.MAYBE_SENT_PREFIX + "coupure", "peut-être déjà parti")):
        await s.approve(card["id"])
        await s.run("UPDATE outbox SET status = ?, error = ? WHERE status = 'approved'", (status, error))
        back = await first_email(s)
        assert back["id"] == card["id"] and words in back["hold"]
        assert not await s.rows("SELECT 1 FROM outbox WHERE status IN ('approved', 'pending_review')")


async def test_bad_addresses_and_texts_never_enter(s, address):  # noqa: F811
    await add(s)
    card = await first_email(s)
    for answer in ("invalid", "guess", "risky"):
        address.answer = answer
        await s.run("UPDATE prospects SET email_status = 'guess'")
        with pytest.raises(Refused):
            await s.approve(card["id"])
    address.answer = "verified"
    await s.run("UPDATE prospects SET email_status = 'guess'")
    for bad in ("Bonjour,\n\nUn site — vite.", "Bonjour,\n\nUn site pour vous !"):
        await s.edit_email(card["id"], "votre site", bad)
        with pytest.raises(Refused):
            await s.approve(card["id"])
    assert await outbox(s) == []


async def test_opposition_empties_the_queue(s):  # noqa: F811
    p = await add(s)
    card = await first_email(s)
    await s.approve(card["id"])
    await s.oppose(p["id"], "")
    assert not await s.rows("SELECT 1 FROM outbox WHERE status IN ('approved', 'pending_review', 'sending')")
    with pytest.raises(Refused):
        await s.approve(card["id"])


async def test_campaign_drafts_are_read_in_the_same_place(s):  # noqa: F811
    p = await add(s)
    oid = await s.state.add_outbox_item(prospect_id=p["id"], to_email=p["email"], subject="votre site", body="Bonjour,", status="pending_review", step=1, send_at="2027-01-11T09:00:00")
    day = await s.day()
    assert [(c["id"], c["sellbird"]) for c in day["emails"]] == [(oid, True)]   # et pas un deuxième premier email
    await s.state.approve_outbox(oid)
    day = await s.day()
    assert not day["emails"] and [(c["id"], c["sellbird"]) for c in day["queued"]] == [(oid, True)]
    assert await s.rows("SELECT 1 FROM dbv_tasks WHERE kind = 'email'") == []
    await sent(s, oid)
    day = await s.day()
    assert day["emails"] == [] and day["done"]["emails"] == 1


async def test_no_more_drafts_than_the_box_can_send(s, monkeypatch):  # noqa: F811
    for n in range(9):
        await add(s, n)
    monkeypatch.setattr(st, "daily_cap", lambda: 2)
    day = await s.day()
    assert len(day["emails"]) == 2 == day["targets"]["emails"] and len((await s.day())["emails"]) == 2
