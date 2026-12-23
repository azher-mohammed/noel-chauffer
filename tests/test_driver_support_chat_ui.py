"""Driver support looks like a chat (owner 2026-12-23): bubbles
left/right, composer at the bottom, newest at the bottom, and no
subject/category form on web or in the driver app source contract."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_web_support_is_chat():
    html = (ROOT / "static/driver.html").read_text()
    section = html.split('id="screen-support"')[1].split("</section>")[0]
    assert "Clara Reed" in section
    assert 'id="support-list"' in section
    assert 'id="support-message"' in section
    assert 'placeholder="Message"' in section
    assert "support-category" not in section
    assert "Subject" not in section
    assert "New support request" not in section
    # Composer comes after the thread (message box at the bottom).
    assert section.index('id="support-list"') < section.index('id="support-form"')


def test_web_support_bubbles():
    js = (ROOT / "static/js/driver.js").read_text()
    assert "support-bubble" in js
    assert 'm.sender === "driver"' in js
    assert "box.scrollTop = box.scrollHeight" in js
    css = (ROOT / "static/css/driver.css").read_text()
    assert ".support-bubble.mine" in css and "align-self: flex-end" in css
    assert ".support-bubble.theirs" in css and "align-self: flex-start" in css
