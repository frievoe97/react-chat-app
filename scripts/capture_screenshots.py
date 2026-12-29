"""Generate README screenshots from a running, disposable Chat Application.

Run on a fresh test instance (this creates accounts and conversations).
No screenshots are mocked; every chat message is encrypted/sent by the real UI.
CHAT_URL and SCREENSHOT_DIR may override the defaults.
"""
import os
import secrets
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

URL = os.getenv("CHAT_URL", "http://localhost:8080")
OUTPUT = Path(os.getenv("SCREENSHOT_DIR", "docs/screenshots"))
LOGIN_PASSWORD = secrets.token_urlsafe(24)
ENCRYPTION_PASSPHRASE = secrets.token_urlsafe(32)


def screenshot(page, filename):
    # Avoid hover-dependent message action icons and keep captures reproducible.
    page.mouse.move(2, 2)
    page.evaluate("document.fonts.ready")
    expect(page.locator(".typing-indicator")).to_have_count(0,timeout=10000)
    expect(page.locator("body")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=OUTPUT / filename, type="jpeg", quality=94, animations="disabled")
    print(f"Captured {filename}", flush=True)


def select_chat(page, name):
    if page.get_by_role("button",name="Back to chats").is_visible():
        page.get_by_role("button",name="Back to chats").click()
    page.locator(".chat-list-item").filter(has=page.locator(".list-name b").get_by_text(name,exact=True)).click()
    expect(page.locator(".chat-heading b")).to_have_text(name)


def create_chat(page, kind, users, name=None, capture=False):
    if page.get_by_role("button",name="Back to chats").is_visible():
        page.get_by_role("button",name="Back to chats").click()
    page.get_by_role("button", name="New Group" if kind == "group" else "New Chat", exact=True).click()
    if name:
        page.get_by_label("Group name", exact=True).fill(name)
    for username, fullname in users:
        page.get_by_label("Search users").fill(username)
        page.get_by_role("button", name=f"{fullname} @{username}").click()
    if capture:
        screenshot(page, "new-group.jpg")
    page.get_by_role("button", name="Create Group" if kind == "group" else "Start Chat", exact=True).click()
    expect(page.locator(".chat-heading b")).to_have_text(name or users[0][1])


def send(page, text, file=None):
    if file:
        page.locator('input[type="file"]').set_input_files(file)
    page.get_by_label("Message", exact=True).fill(text)
    page.get_by_role("button", name="Send message", exact=True).click()
    expect(page.locator(".message-row").get_by_text(text, exact=True)).to_be_visible(timeout=20000)


def wait_message(page, text):
    expect(page.locator(".message-row").get_by_text(text, exact=True)).to_be_visible(timeout=20000)


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("BROWSER_EXECUTABLE") or None,
                                     args=["--no-sandbox", "--disable-dev-shm-usage"])
        pages = []
        errors = []
        for username, fullname in (("alex", "Alex"), ("sam", "Sam"), ("mia", "Mia")):
            context = browser.new_context(base_url=URL, viewport={"width": 1280, "height": 800})
            page = context.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(URL)
            expect(page.get_by_role("heading", name="Login", exact=True)).to_be_visible()
            if username == "alex":
                screenshot(page, "login.jpg")
                page.set_viewport_size({"width":390,"height":844})
                screenshot(page,"mobile-login.jpg")
                page.set_viewport_size({"width":1280,"height":800})
            page.get_by_role("button", name="Need an account? Register").click()
            if username == "alex":
                screenshot(page, "register.jpg")
                page.set_viewport_size({"width":390,"height":844})
                page.get_by_role("button",name="Switch to dark mode").click()
                screenshot(page,"mobile-register.jpg")
                page.get_by_role("button",name="Switch to light mode").click()
                page.set_viewport_size({"width":1280,"height":800})
            page.get_by_label("Username", exact=True).fill(username)
            page.get_by_label("Full Name").fill(fullname)
            page.get_by_label("Password", exact=True).fill(LOGIN_PASSWORD)
            page.get_by_role("button", name="Register", exact=True).click()
            page.get_by_label("Encryption passphrase", exact=True).fill(ENCRYPTION_PASSPHRASE)
            page.get_by_label("Confirm passphrase").fill(ENCRYPTION_PASSPHRASE)
            page.get_by_role("button", name="Create encryption keys").click()
            expect(page.get_by_role("heading", name="Chats", exact=True)).to_be_visible(timeout=20000)
            expect(page.locator(".connection .connected")).to_be_visible()
            pages.append(page)
        alex, sam, mia = pages

        # A few genuine conversations make the application look like daily use.
        create_chat(alex, "direct", [("mia", "Mia")])
        send(alex, "Hey Mia! Did you get a chance to look at the new project?")
        select_chat(mia, "Alex")
        wait_message(mia, "Hey Mia! Did you get a chance to look at the new project?")
        send(mia, "Yes! I really like how the group chats are coming together.")
        wait_message(alex, "Yes! I really like how the group chats are coming together.")
        send(alex, "Great, let's test the file sharing later today.")
        wait_message(mia, "Great, let's test the file sharing later today.")
        send(mia, "Sounds good. I'll send you my notes.")
        wait_message(alex, "Sounds good. I'll send you my notes.")
        send(mia, "Here are the notes from our call.", file={
            "name": "meeting-notes.txt", "mimeType": "text/plain",
            "buffer": b"Project notes\nReview group membership and encrypted file sharing.\n",
        })
        wait_message(alex, "Here are the notes from our call.")
        create_chat(alex, "direct", [("sam", "Sam")])
        send(alex, "Are you free on Saturday?")
        select_chat(sam, "Alex")
        send(sam, "Yes, definitely!")
        wait_message(alex, "Yes, definitely!")
        create_chat(alex, "group", [("sam", "Sam"), ("mia", "Mia")], "Project group")
        send(alex, "Let's keep the project updates in this chat.")
        create_chat(alex, "group", [("sam", "Sam"), ("mia", "Mia")], "Weekend plans", capture=True)
        send(alex, "Hey everyone! Any plans for the weekend?")
        select_chat(sam, "Weekend plans")
        select_chat(mia, "Weekend plans")
        wait_message(mia, "Hey everyone! Any plans for the weekend?")
        send(sam, "How about coffee and a walk on Saturday?")
        wait_message(alex, "How about coffee and a walk on Saturday?")
        send(alex, "Perfect. Let's meet at the station and head over together.")
        wait_message(mia, "Perfect. Let's meet at the station and head over together.")
        send(mia, "That sounds lovely! We could meet at 11.")
        wait_message(alex, "That sounds lovely! We could meet at 11.")

        alex.get_by_role("button",name="Back to chats").click()
        # Real unread counts, generated by messages to an unselected chat.
        select_chat(sam,"Alex")
        send(sam,"I found a great café near the station.")
        send(sam,"I have the tickets for Saturday.")
        expect(alex.locator(".chat-list-item").filter(has_text="Sam")).to_contain_text("I have the tickets for Saturday.",timeout=20000)
        expect(alex.locator(".unread-display")).not_to_have_text("00")
        screenshot(alex,"overview.jpg")
        select_chat(alex, "Mia")
        wait_message(alex, "Here are the notes from our call.")
        screenshot(alex, "direct.jpg")
        select_chat(alex, "Weekend plans")
        wait_message(alex, "That sounds lovely! We could meet at 11.")
        alex.locator(".date-divider").first.scroll_into_view_if_needed()
        screenshot(alex, "desktop.jpg")
        alex.get_by_role("button", name="Chat details").click()
        expect(alex.get_by_text("Alex (you)", exact=True)).to_be_visible()
        screenshot(alex, "group-details.jpg")
        alex.get_by_role("button", name="Close", exact=True).click()
        alex.get_by_role("button", name="Menu", exact=True).click()
        alex.locator(".account-dropdown").get_by_role("button", name="Settings", exact=True).click()
        alex.get_by_role("button", name="Dark", exact=True).click()
        expect(alex.locator("html")).to_have_attribute("data-theme", "dark")
        alex.get_by_role("button", name="Close", exact=True).click()
        screenshot(alex, "dark.jpg")
        alex.get_by_role("button", name="Menu", exact=True).click()
        alex.locator(".account-dropdown").get_by_role("button", name="Settings", exact=True).click()
        alex.get_by_role("button", name="Light", exact=True).click()
        alex.get_by_role("button", name="Close", exact=True).click()
        alex.set_viewport_size({"width": 390, "height": 844})
        alex.get_by_role("button", name="Back to chats").click()
        expect(alex.get_by_role("heading", name="Chats", exact=True)).to_be_visible()
        screenshot(alex, "mobile-list.jpg")
        select_chat(alex, "Weekend plans")
        wait_message(alex, "That sounds lovely! We could meet at 11.")
        alex.locator(".date-divider").first.scroll_into_view_if_needed()
        screenshot(alex, "mobile.jpg")
        alex.get_by_role("button",name="Switch to dark mode").click()
        screenshot(alex,"mobile-dark.jpg")
        alex.get_by_role("button",name="Back to chats").click()
        screenshot(alex,"mobile-list-dark.jpg")
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main()
