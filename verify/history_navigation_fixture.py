"""Native back/forward regression for test_startup_check_native.py --history."""
from urllib.parse import urlsplit


# chrome/app/chrome_command_ids.h. The harness posts these only to the browser
# it created on a private desktop.
BACK, FORWARD = 33000, 33001


def run(f):
    def wait(predicate):
        def checked():
            assert f.alive(), 'Browser exited during history traversal'
            return predicate()
        return f.wait(checked)

    def passed(name):
        assert f.alive()
        f.checks[name] = True

    def navigate(tab, url):
        with f.Cdp(tab['webSocketDebuggerUrl']) as cdp:
            response = cdp.send('Page.navigate', {'url': url})
            assert not response.get('error') and not response['result'].get('errorText')

    def loaded(tab):
        return f.evaluate(tab, 'document.readyState === "complete" && document.title === "Gate destination"')

    def documents():
        return [path for path in f.hits if urlsplit(path).path == '/home']

    def state(tab, index):
        return f.evaluate(tab, f'history.state?.index === {index} && location.search === "?step={index}"')

    for step, direction in enumerate((BACK, FORWARD)):
        tab = f.activate('match')
        wait(lambda: f.evaluate(tab, 'result?.unlocked && !result?.checking_network'))
        key = f.launch_key('match')
        assert key
        navigate(tab, f.home + '?step=0')
        wait(lambda: loaded(tab))
        before = documents()
        assert before and urlsplit(before[-1]).query == 'step=0'

        # User activation keeps pushState entries traversable by browser UI.
        # The URL changes only in its query, as in a client-rendered app.
        for index in range(1, 7):
            f.evaluate(tab, f'history.pushState({{index:{index}}}, "", "?step={index}")', gesture=True)
        wait(lambda: state(tab, 6))
        for action, expected in ((BACK, 5), (FORWARD, 6), (BACK, 5)):
            f.menu_command(action)
            wait(lambda: state(tab, expected))
        assert documents() == before
        passed(f'unlocked_history_roundtrip_{step}')

        # Hold the approval closed between entering a history entry and the
        # next native command. Cancellation must not commit the blocked entry.
        reply = f.command({'command': 'startup-check', 'action': 'inspect',
                           'env_id': 'match', 'key': key, 'recheck': True})
        assert reply.get('ok') and not reply['unlocked']
        f.menu_command(direction)
        wait(lambda: f.target('match'))
        assert documents() == before, 'Blocked traversal contacted the destination'
        passed('cancelled_back_restores_check' if direction == BACK
               else 'cancelled_forward_restores_check')

    # The replacement check page and environment must still be usable.
    tab = wait(lambda: f.target('match'))
    wait(lambda: f.evaluate(tab, 'result?.unlocked && !result?.checking_network'))
    navigate(tab, f.home + '?resumed')
    wait(lambda: loaded(tab) and f.evaluate(tab, 'location.search === "?resumed"'))
    assert urlsplit(documents()[-1]).query == 'resumed'
    passed('navigation_resumes_after_approval')

    # Fragment history and full page loads must still work after cancellation.
    before = documents()
    for fragment in ('one', 'two'):
        f.evaluate(tab, f'location.hash = "{fragment}"', gesture=True)
        wait(lambda: f.evaluate(tab, f'location.hash === "#{fragment}"'))
    for action, fragment in ((BACK, 'one'), (FORWARD, 'two')):
        f.menu_command(action)
        wait(lambda: f.evaluate(tab, f'location.hash === "#{fragment}"'))
    assert documents() == before
    passed('fragment_history_stays_in_document')

    navigate(tab, f.home + '?new-page')
    wait(lambda: loaded(tab) and f.evaluate(tab, 'location.search === "?new-page"'))
    assert urlsplit(documents()[-1]).query == 'new-page'
    for action, suffix in ((BACK, '?resumed#two'), (FORWARD, '?new-page')):
        f.menu_command(action)
        wait(lambda: loaded(tab) and f.evaluate(tab, f'location.search + location.hash === "{suffix}"'))
    passed('cross_document_history_still_works')
