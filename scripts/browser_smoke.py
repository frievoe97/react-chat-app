from playwright.sync_api import sync_playwright,expect
import os
import secrets
from urllib.parse import urlsplit
from pathlib import Path
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path=os.getenv("BROWSER_EXECUTABLE") or None,args=["--no-sandbox","--disable-dev-shm-usage"])
    # Disposable accounts use random credentials; no production secrets are involved.
    login_password=secrets.token_urlsafe(24)
    encryption_passphrase=secrets.token_urlsafe(32)
    contexts=[]
    pages=[]
    page_errors=[]
    chat_url=os.getenv("CHAT_URL","http://localhost:8080")
    for name in ("alice","bob","charlie"):
        context=browser.new_context(base_url=chat_url,viewport={"width":1280,"height":800})
        contexts.append(context)
        page=context.new_page()
        page.on("pageerror",lambda e: page_errors.append(str(e)))
        page.on("response", lambda r: print("API ERROR",r.status,urlsplit(r.url).path,flush=True) if r.status>=400 and urlsplit(r.url).path.startswith("/api/") and urlsplit(r.url).path!="/api/me" else None)
        page.goto(chat_url)
        page.get_by_role("button",name="Need an account? Register").click()
        page.get_by_label("Username",exact=True).fill(name)
        page.get_by_label("Full Name").fill(name.title())
        page.get_by_label("Password",exact=True).fill(login_password)
        page.get_by_role("button",name="Register",exact=True).click()
        page.get_by_label("Encryption passphrase",exact=True).fill(encryption_passphrase)
        page.get_by_label("Confirm passphrase").fill(encryption_passphrase)
        page.get_by_role("button",name="Create encryption keys").click()
        expect(page.get_by_role("heading",name="Chats",exact=True)).to_be_visible(timeout=20000)
        expect(page.locator(".connection .connected")).to_be_visible(timeout=10000)
        # Verify the commissioned flat monochrome design and real zero-state.
        expect(page.locator("html")).to_have_attribute("data-theme","light")
        expect(page.get_by_role("heading",name="Chat Application",exact=True)).to_be_visible()
        expect(page.locator(".unread-display")).to_have_text("00")
        assert page.locator(".app-shell").evaluate("(el) => getComputedStyle(el).backgroundImage") == "none"
        assert page.locator(".search").evaluate("(el) => getComputedStyle(el).borderRadius") == "0px"

        pages.append(page)
        print("Registered/unlocked",name,flush=True)
    alice,bob,charlie=pages
    alice.get_by_role("button",name="New Group",exact=True).click()
    alice.get_by_label("Group name",exact=True).fill("Demo group")
    alice.get_by_label("Search users").fill("bob")
    alice.get_by_role("button",name="Bob @bob").click()
    alice.get_by_role("button",name="Create Group",exact=True).click()
    expect(alice.get_by_label("Message",exact=True)).to_be_visible(timeout=15000)
    alice.get_by_label("Message",exact=True).fill("Before Charlie joined")
    alice.get_by_role("button",name="Send message",exact=True).click()
    expect(alice.get_by_text("Before Charlie joined",exact=True).last).to_be_visible(timeout=15000)
    bob.locator(".chat-list-item").filter(has_text="Demo group").click()
    expect(bob.get_by_text("Before Charlie joined",exact=True).last).to_be_visible(timeout=15000)
    assert alice.locator(".message-row.mine .bubble").last.evaluate("(el) => getComputedStyle(el).backgroundColor") == "rgb(8, 8, 8)"
    assert bob.locator(".message-row:not(.mine) .bubble").last.evaluate("(el) => getComputedStyle(el).backgroundColor") == "rgb(255, 255, 255)"
    # Incoming and outgoing messages align against opposite content edges.
    for page,selector,edge in ((alice,".message-row.mine .bubble","right"),(bob,".message-row:not(.mine) .bubble","left")):
        bubble=page.locator(selector).last
        assert bubble.evaluate("(el, edge) => Math.abs(el.getBoundingClientRect()[edge]-el.closest('.message-row').getBoundingClientRect()[edge]) < 2",edge)
        divider=page.locator(".date-divider").last
        assert divider.evaluate("(el) => el.querySelector('.date-number').textContent === String(new Date(el.querySelector('time').dateTime).getDate()).padStart(2,'0')+'.'")


    alice.get_by_role("button",name="Add Member",exact=True).click()
    expect(alice.get_by_label("Search users")).to_be_focused()
    alice.get_by_label("Search users").fill("charlie")
    alice.once("dialog",lambda d:d.accept())
    alice.get_by_role("button",name="Charlie @charlie").click()
    expect(alice.get_by_role("dialog").get_by_text("Charlie",exact=True)).to_be_visible(timeout=15000)
    alice.get_by_role("button",name="Close",exact=True).click()
    alice.get_by_label("Message",exact=True).fill("After Charlie joined")
    alice.get_by_role("button",name="Send message",exact=True).click()
    expect(alice.get_by_text("After Charlie joined",exact=True).last).to_be_visible(timeout=15000)
    charlie.locator(".chat-list-item").filter(has_text="Demo group").click()
    expect(charlie.get_by_text("After Charlie joined",exact=True).last).to_be_visible(timeout=15000)
    expect(charlie.get_by_text("Before Charlie joined",exact=True)).to_have_count(0)
    alice.get_by_role("button",name="Chat details").click()
    alice.once("dialog",lambda d:d.accept())
    alice.get_by_role("button",name="Remove Bob").click()
    expect(bob.get_by_role("heading",name="Chats",exact=True)).to_be_visible(timeout=15000)
    expect(bob.locator(".chat-list-item").filter(has_text="Demo group")).to_have_count(0,timeout=15000)
    alice.get_by_role("button",name="Close",exact=True).click()
    alice.get_by_label("Message",exact=True).fill("Only active members")
    alice.get_by_role("button",name="Send message",exact=True).click()
    expect(charlie.get_by_text("Only active members",exact=True).last).to_be_visible(timeout=15000)
    # Exercise actual encrypted message actions, not just HTTP envelopes.
    def row(page, text):
        return page.locator(".message-row").filter(has=page.get_by_text(text,exact=True)).last

    row(alice,"Only active members").get_by_role("button",name="Message actions").click()
    row(alice,"Only active members").get_by_role("button",name="Edit",exact=True).click()
    alice.get_by_label("Message",exact=True).fill("Edited after removal")
    alice.get_by_role("button",name="Save edit").click()
    expect(row(charlie,"Edited after removal")).to_be_visible(timeout=15000)
    row(charlie,"Edited after removal").get_by_role("button",name="Message actions").click()
    row(charlie,"Edited after removal").get_by_role("button",name="👍",exact=True).click()
    expect(row(alice,"Edited after removal").get_by_role("button",name="👍 1")).to_be_visible(timeout=15000)
    row(charlie,"Edited after removal").get_by_role("button",name="Message actions").click()
    row(charlie,"Edited after removal").get_by_role("button",name="Reply",exact=True).click()
    charlie.get_by_label("Message",exact=True).fill("A confidential reply")
    charlie.get_by_role("button",name="Send message",exact=True).click()
    expect(row(alice,"A confidential reply")).to_be_visible(timeout=15000)
    expect(row(alice,"A confidential reply").locator(".quote")).to_contain_text("Edited after removal")

    file_bytes=b"test attachment\x00\xff"
    alice.locator('input[type="file"]').set_input_files({"name":"smoke.bin","mimeType":"application/octet-stream","buffer":file_bytes})
    alice.get_by_label("Message",exact=True).fill("Encrypted attachment")
    alice.get_by_role("button",name="Send message",exact=True).click()
    expect(row(charlie,"Encrypted attachment").get_by_role("button",name="smoke.bin",exact=False)).to_be_visible(timeout=15000)
    with charlie.expect_download() as downloaded:
        row(charlie,"Encrypted attachment").get_by_role("button",name="smoke.bin",exact=False).click()
    assert downloaded.value.suggested_filename=="smoke.bin"
    assert downloaded.value.path().read_bytes()==file_bytes
    # Inspect server responses as the logged-in sender: no plaintext payload.
    groups=alice.request.get("/api/chats").json()
    cid=next(c["id"] for c in groups if c["name"]=="Demo group")
    history=alice.request.get(f"/api/chats/{cid}/messages").json()["messages"]
    encrypted=[m for m in history if m["kind"]=="encrypted" and not m["deleted_at"]]
    assert all(m["content"].startswith("-----BEGIN PGP MESSAGE-----") for m in encrypted)
    assert "Encrypted attachment" not in str(history) and "A confidential reply" not in str(history)
    mid=next(m["id"] for m in encrypted if m["has_attachment"])
    assert alice.request.get(f"/api/chats/{cid}/messages/{mid}/attachment").body()!=file_bytes
    assert bob.request.get(f"/api/chats/{cid}/messages/{mid}/attachment").status==404
    row(alice,"Encrypted attachment").get_by_role("button",name="Message actions").click()
    alice.once("dialog",lambda d:d.accept())
    row(alice,"Encrypted attachment").get_by_role("button",name="Delete",exact=True).click()
    expect(charlie.get_by_text("Message deleted",exact=True).last).to_be_visible(timeout=15000)
    assert charlie.request.get(f"/api/chats/{cid}/messages/{mid}/attachment").status==404

    # Rejoin must reset history in the real client, too.
    alice.get_by_role("button",name="Chat details").click()
    alice.get_by_label("Search users").fill("bob")
    alice.once("dialog",lambda d:d.accept())
    alice.get_by_role("button",name="Bob @bob").click()
    expect(alice.get_by_role("dialog").get_by_text("Bob",exact=True)).to_be_visible(timeout=15000)
    alice.get_by_role("button",name="Close",exact=True).click()
    alice.get_by_label("Message",exact=True).fill("Welcome back Bob")
    alice.get_by_role("button",name="Send message",exact=True).click()
    bob.locator(".chat-list-item").filter(has_text="Demo group").click()
    expect(row(bob,"Welcome back Bob")).to_be_visible(timeout=15000)
    expect(bob.get_by_text("Before Charlie joined",exact=True)).to_have_count(0)
    expect(bob.get_by_text("Edited after removal",exact=True)).to_have_count(0)

    # Reload restores the authenticated session but requires local key unlock.
    charlie.reload()
    expect(charlie.get_by_role("heading",name="Unlock your messages")).to_be_visible()
    charlie.get_by_label("Encryption passphrase").fill(secrets.token_urlsafe(24))
    charlie.get_by_role("button",name="Unlock messages").click()
    expect(charlie.get_by_role("alert")).to_be_visible(timeout=15000)
    charlie.get_by_label("Encryption passphrase").fill(encryption_passphrase)
    charlie.get_by_role("button",name="Unlock messages").click()
    expect(charlie.get_by_role("heading",name="Chats",exact=True)).to_be_visible(timeout=15000)
    charlie.locator(".chat-list-item").filter(has_text="Demo group").click()
    expect(row(charlie,"Welcome back Bob")).to_be_visible(timeout=15000)
    print("Encrypted edit, reaction, reply, file download/delete, rejoin and reload passed",flush=True)

    if os.getenv("SCREENSHOT_DIR"):
        directory=Path(os.environ["SCREENSHOT_DIR"])
        directory.mkdir(parents=True,exist_ok=True)
        alice.screenshot(path=directory / "desktop.png")
        charlie.set_viewport_size({"width":390,"height":844})
        charlie.screenshot(path=directory / "mobile.png")
    # Verify owner transfer, a voluntary leave and deletion across browsers.
    alice.get_by_role("button",name="Chat details").click()
    alice.get_by_label("Role for Bob").select_option("admin")
    expect(alice.get_by_label("Role for Bob")).to_have_value("admin")
    bob.get_by_role("button",name="Chat details").click()
    expect(bob.get_by_role("button",name="Delete group")).to_have_count(0)
    expect(bob.get_by_role("button",name="Rename")).to_be_visible(timeout=15000)
    bob.get_by_role("button",name="Close",exact=True).click()
    charlie_row=alice.locator(".member-row").filter(has_text="Charlie")
    alice.once("dialog",lambda d:d.accept())
    charlie_row.get_by_role("button",name="Make owner").click()
    expect(alice.get_by_role("dialog").get_by_role("button",name="Leave group")).to_be_visible(timeout=15000)
    alice.once("dialog",lambda d:d.accept())
    alice.get_by_role("dialog").get_by_role("button",name="Leave group").click()
    expect(alice.locator(".chat-list-item").filter(has_text="Demo group")).to_have_count(0,timeout=15000)
    charlie.get_by_role("button",name="Chat details").click()
    expect(charlie.get_by_role("button",name="Delete group")).to_be_visible(timeout=15000)
    charlie.once("dialog",lambda d:d.accept())
    charlie.get_by_role("button",name="Delete group").click()
    expect(bob.get_by_role("heading",name="Chats",exact=True)).to_be_visible(timeout=15000)
    expect(bob.locator(".chat-list-item").filter(has_text="Demo group")).to_have_count(0,timeout=15000)
    expect(charlie.locator(".chat-list-item").filter(has_text="Demo group")).to_have_count(0,timeout=15000)
    # Start a direct conversation on the mobile viewport, then log out.
    charlie.set_viewport_size({"width":390,"height":844})
    charlie.get_by_role("button",name="New Chat",exact=True).click()
    charlie.get_by_label("Search users").fill("bob")
    charlie.get_by_role("button",name="Bob @bob").click()
    charlie.get_by_role("button",name="Start Chat").click()
    charlie.get_by_label("Message",exact=True).fill("Mobile direct message")
    charlie.get_by_role("button",name="Send message",exact=True).click()
    bob.locator(".chat-list-item").filter(has_text="Charlie").click()
    expect(row(bob,"Mobile direct message")).to_be_visible(timeout=15000)
    charlie.get_by_role("button",name="Back to chats").click()
    expect(charlie.get_by_role("heading",name="Chats",exact=True)).to_be_visible()
    # New navigation: actual archive, contacts, per-account persistent preference.
    expect(charlie.locator(".chat-list-item").filter(has_text="Bob")).to_be_visible()
    charlie.locator(".chat-list-item").filter(has_text="Bob").click()
    charlie.get_by_role("button",name="Archive",exact=True).click()
    expect(charlie.locator(".chat-list-item").filter(has_text="Bob")).to_have_count(0)
    charlie.get_by_role("button",name="Archive",exact=True).click()
    expect(charlie.locator(".chat-list-item").filter(has_text="Bob")).to_be_visible()
    # Archived conversations continue to receive real messages.
    bob.get_by_label("Message",exact=True).fill("Still delivered while archived")
    bob.get_by_role("button",name="Send message").click()
    expect(charlie.locator(".chat-list-item").filter(has_text="Bob")).to_contain_text("Still delivered while archived",timeout=15000)
    charlie.reload()
    charlie.get_by_label("Encryption passphrase").fill(encryption_passphrase)
    charlie.get_by_role("button",name="Unlock messages").click()
    expect(charlie.get_by_role("heading",name="Chats",exact=True)).to_be_visible(timeout=15000)
    expect(charlie.locator(".chat-list-item").filter(has_text="Bob")).to_have_count(0)
    charlie.get_by_role("button",name="Contacts",exact=True).click()
    expect(charlie.locator(".chat-list-item").filter(has_text="Bob")).to_be_visible()
    charlie.get_by_role("button",name="Archive",exact=True).click()
    charlie.locator(".chat-list-item").filter(has_text="Bob").click()
    expect(row(charlie,"Still delivered while archived")).to_be_visible(timeout=15000)
    charlie.get_by_role("button",name="Unarchive",exact=True).click()
    expect(charlie.locator(".chat-list-item").filter(has_text="Bob")).to_have_count(0)
    charlie.get_by_role("button",name="Chats",exact=True).click()
    expect(charlie.locator(".chat-list-item").filter(has_text="Bob")).to_be_visible()
    # Responsive overview and thread, including smallest supported viewport.
    for width in (320,390,768,1280):
        charlie.set_viewport_size({"width":width,"height":844})
        assert charlie.evaluate("document.documentElement.scrollWidth <= innerWidth")
        charlie.locator(".chat-list-item").filter(has_text="Bob").click()
        expect(charlie.get_by_label("Message",exact=True)).to_be_visible()
        expect(charlie.locator(".date-divider time").last).to_be_visible()
        assert charlie.locator(".bubble").last.evaluate("(el) => getComputedStyle(el).borderRadius") == "0px"
        assert charlie.locator(".bubble").last.evaluate("(el) => getComputedStyle(el).boxShadow") == "none"
        assert charlie.evaluate("document.documentElement.scrollWidth <= innerWidth")
        charlie.get_by_role("button",name="Back to chats").click()
    charlie.set_viewport_size({"width":390,"height":844})
    charlie.get_by_role("button",name="Menu",exact=True).click()
    charlie.locator(".account-dropdown").get_by_role("button",name="Settings",exact=True).click()
    charlie.get_by_role("button",name="Dark",exact=True).click()
    expect(charlie.locator("html")).to_have_attribute("data-theme","dark")
    charlie.get_by_role("button",name="Close",exact=True).click()
    charlie.locator(".chat-list-item").filter(has_text="Bob").click()
    expect(row(charlie,"Mobile direct message")).to_be_visible()
    assert row(charlie,"Mobile direct message").locator(".bubble").evaluate("(el) => getComputedStyle(el).backgroundColor") == "rgb(255, 255, 255)"
    charlie.reload()
    expect(charlie.locator("html")).to_have_attribute("data-theme","dark")
    charlie.get_by_label("Encryption passphrase").fill(encryption_passphrase)
    charlie.get_by_role("button",name="Unlock messages").click()
    expect(charlie.get_by_role("heading",name="Chats",exact=True)).to_be_visible(timeout=15000)
    charlie.get_by_role("button",name="Settings",exact=True).click()
    charlie.get_by_role("button",name="Light",exact=True).click()
    expect(charlie.locator("html")).to_have_attribute("data-theme","light")
    assert charlie.evaluate("document.documentElement.scrollWidth <= innerWidth")

    charlie.get_by_role("button",name="Sign out").click()
    expect(charlie.get_by_role("heading",name="Login")).to_be_visible(timeout=15000)
    assert charlie.request.get("/api/me").status==401
    print("Ownership transfer, leave, delete, mobile direct chat and logout passed",flush=True)
    assert not page_errors, page_errors
    print("BROWSER SMOKE PASSED",flush=True)
    browser.close()
