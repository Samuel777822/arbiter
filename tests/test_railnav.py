"""The icon rail is drawn from each page's plain nav links."""
from arbiter import railnav


def test_judge_nav_becomes_icons_with_current_page():
    nav = ('<a href="/judge/ev" class="on">Ranking</a>'
           '<a href="/judge/ev/teams" class="">Search</a>'
           '<a href="/judge/ev/compare" class="">Compare</a>'
           '<a href="/judge/ev/flags" class="">Flags</a>'
           '<a href="/progress/ev?as=judge" class="">Progress</a>')
    out = str(railnav.render(nav))
    assert out.count('class="ri"') == 5
    assert '<a class="ri" href="/judge/ev" aria-current="page"><svg aria-hidden="true"><use href="#i-rank"/>' in out
    for icon in ("search", "cmp", "flag", "pulse"):
        assert f'#i-{icon}' in out
    assert out.count("aria-current") == 1
    assert '<span class="tip">Compare</span>' in out


def test_badges_numbers_and_external_links():
    nav = ('<a href="/g/ev" class="on">Projects <small>12</small></a>'
           '<a href="/org/o/e/ev/setup/rounds" class="">4. Rounds\n  <small style="x">✓</small></a>'
           '<a href="/org/o/e/ev/setup/judges" class="">8. Judges <small>·</small></a>'
           '<a href="/g/ev">Public gallery ↗</a>')
    ls = railnav.links(nav)
    assert ls[0]["badge"] == "12" and ls[0]["icon"] == "gallery"
    assert ls[1]["num"] == "4" and ls[1]["label"] == "Rounds"
    assert ls[3]["external"] and ls[3]["label"] == "Public gallery"
    out = str(railnav.render(nav))
    assert '<span class="badge">12</span>' in out
    assert '<span class="ri-num" aria-hidden="true">4</span>' in out and '<span class="badge ok">✓</span>' in out
    assert "·" not in out                                   # an empty step marker is not a badge
    assert 'target="_blank"' in out
    assert '<span class="tip">8. Judges</span>' in str(railnav.render(nav, phone=True))


def test_labels_are_escaped_and_unknown_links_get_a_dot():
    out = str(railnav.render('<a href="/somewhere">Tom &amp; Jerry</a>'))
    assert "#i-dot" in out and "Tom &amp; Jerry" in out and "<script" not in out
    assert railnav.render("") == ""


def test_every_role_nav_gets_real_icons():
    assert railnav.icon_for("/e/ev/team") == "home"
    assert railnav.icon_for("/e/ev/team/project") == "code"
    assert railnav.icon_for("/org/o/e/ev/teams") == "team"
    assert railnav.icon_for("/org/o/e/ev/results") == "trophy"
    assert railnav.icon_for("/org/o/judges") == "scale"
    assert railnav.icon_for("/founders/outbox") == "mail"
    assert railnav.icon_for("/e/ev") == "calendar"
