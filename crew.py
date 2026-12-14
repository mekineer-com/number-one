#!/usr/bin/env python3
"""Read-only crew watcher: print each crew member's new final responses.

Opens transcripts read-only, takes no locks, and only parses lines that can
hold a final response. Remembers byte offset + last timestamp in state.json.
"""
import glob, json, os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, 'state.json')
HOME = os.path.expanduser('~')

# Loaded from the local roster when the watcher starts.
ROSTER = {}
SELF = "Number One"
USER = "You"  # labels your messages; set "user" in roster.json to your name
COLORS = {}


def front(title):
    return subprocess.run(['xdotool', 'getactivewindow', 'getwindowname'], capture_output=True,
                          text=True, timeout=5).stdout.strip() == title


def notify(title, body):
    """Small always-on-top name button that stays until that crew window comes to front; best effort."""
    try:
        # Window titles are crew names; skip when that window is already in front or its button is up
        why = 'front' if front(title) else 'pill-up' if subprocess.run(
            ['xdotool', 'search', '--name', f'^pop-{title}$'], capture_output=True, timeout=5).stdout else 'popped'
        with open(os.path.join(HERE, 'notify.log'), 'a') as log:  # trace why a popup did or didn't show
            log.write(f'{time.strftime("%H:%M:%S")} {title} {why}\n')
        if why != 'popped':
            return
        # Detached waiter outlives --once
        subprocess.Popen([sys.executable, os.path.abspath(__file__), '--popup', title],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except (OSError, subprocess.SubprocessError):
        pass


POP_CSS = b"""
* { padding: 0; margin: 0; min-height: 0; min-width: 0; border: none; box-shadow: none;
    background: #000; color: #fff; }
#pill { border: 1px solid #333; border-radius: 3px; }
button { padding: 3px 2px; } button * { background: transparent; } button:hover { background: #222; }
#name { padding-left: 4px; padding-right: 4px; } #close { padding-left: 4px; padding-right: 4px; }
"""


def slot(height, ph, taken):
    """Lowest free pill y. Starts one pill (+8px) above the bottom edge: the Android keyboard hid the bottom slot."""
    y = height - ph - 8
    while (y := y - ph - 4) in taken:
        pass
    return y


def popup_wait(title):
    """Taskbar-black pill [dot name ✕]; name raises that crew window, ✕ dismisses."""
    import fcntl
    # One pill per agent: the xdotool check in notify races windows not yet mapped, the lock doesn't
    lock = open(os.path.join(os.path.dirname(os.path.realpath(__file__)), f'.pop-{title}.lock'), 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return
    import gi
    gi.require_version('Gtk', '3.0')
    from gi.repository import Gtk, Gdk, GLib
    css = Gtk.CssProvider()
    css.load_from_data(POP_CSS)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css,
                                             Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    win = Gtk.Window(title=f'pop-{title}', decorated=False, skip_taskbar_hint=True,
                     accept_focus=False, resizable=False)
    win.set_keep_above(True)
    win.stick()
    dot = Gtk.Label()
    dot.set_markup(f'<span size="large" foreground="{COLORS.get(title, "#ff1744")}">\u25cf</span>')
    inner = Gtk.Box(spacing=4, halign=Gtk.Align.START)
    inner.add(dot)
    inner.add(Gtk.Label(label=title))
    name = Gtk.Button(name='name')
    name.add(inner)
    close = Gtk.Button(label='\u2715', name='close')
    pill = Gtk.Box(name='pill')  # no gap: the 8px name-to-✕ space is button padding, all clickable
    pill.set_size_request(90, -1)  # same size for every agent; fits Codex
    pill.pack_start(name, True, True, 0)  # name fills, ✕ stays at the right
    pill.add(close)
    win.add(pill)

    def raise_it(_):
        subprocess.run(['xdotool', 'search', '--name', f'^{title}$', 'windowactivate'], timeout=5)
        Gtk.main_quit()
    name.connect('clicked', raise_it)
    close.connect('clicked', lambda _: Gtk.main_quit())
    win.show_all()
    scr = Gdk.Screen.get_default()
    pw, ph = win.get_size()

    def place():
        # Stack up from the lower right, just left of the 32px taskbar, in the lowest free slot
        taken = set()
        for wid in subprocess.run(['xdotool', 'search', '--name', '^pop-'], capture_output=True,
                                  text=True, timeout=5).stdout.split():
            g = subprocess.run(['xdotool', 'getwindowgeometry', '--shell', wid], capture_output=True,
                               text=True, timeout=5).stdout
            taken.add(int(dict(l.split('=') for l in g.split())['Y']))
        win.move(scr.get_width() - 32 - pw, slot(scr.get_height(), ph, taken))
    place()

    def tick():
        if front(title):
            Gtk.main_quit()
            return False
        x, y = win.get_position()  # a screen resize (remote session from phone) can strand the pill off-screen
        if x + pw > scr.get_width() or y + ph > scr.get_height():
            place()
        return True
    GLib.timeout_add_seconds(1, tick)
    Gtk.main()


def final_claude(r):
    m = r.get('message')
    content = m.get('content') if isinstance(m, dict) else None
    result = r.get('toolUseResult')
    if r.get('type') == 'user' and isinstance(result, dict) and 'task_type' in result:  # TaskStop: a stopped shell never notifies
        return r.get('timestamp', ''), 'done', [result.get('task_id')]
    if r.get('type') == 'user' and isinstance(result, dict) and isinstance(content, list):
        task = (result.get('backgroundTaskId') or result.get('resumedAgentId')
                or (result.get('taskId') if 'persistent' in result else None)
                or (result.get('agentId') if result.get('isAsync') else None))
        if task:
            for b in content:
                if isinstance(b, dict) and b.get('type') == 'tool_result':
                    return r.get('timestamp', ''), 'launch', '|'.join(filter(None, (b.get('tool_use_id'), task)))
    # Completion arrives as a user row, or mid-turn as queue-operation/attachment rows
    kind, c = 'done', None
    if r.get('type') == 'user' and (r.get('origin') or {}).get('kind') in (None, 'task-notification'):
        c = content
    elif r.get('type') == 'attachment' and r.get('attachment', {}).get('type') == 'queued_command':
        c = r['attachment'].get('prompt')
        if (r['attachment'].get('origin') or {}).get('kind') == 'human' and isinstance(c, str) and c.strip():
            return r.get('timestamp', ''), True, c  # the user typed mid-turn
    if isinstance(c, str) and c.startswith('<task-notification>'):
        header = c.partition('<summary>')[0]
        if '<event>' in c and '<status>' not in header:  # Monitor progress, not stream completion
            return
        ids = re.findall(r'<(?:tool-use|task)-id>([^<]+)<', header)
        if ids:
            # A late SendMessage resumes the agent, which notifies again when really done
            if 'will notify again' in c.partition('<result>')[0]:
                return
            return r.get('timestamp', ''), kind, ids
    if (r.get('type') == 'assistant' and not r.get('isSidechain') and isinstance(m, dict)
            and m.get('stop_reason') == 'end_turn' and isinstance(m.get('content'), list)):
        text = ''.join(b.get('text', '') for b in m['content']
                       if isinstance(b, dict) and b.get('type') == 'text')
        if text.strip():
            return r.get('timestamp', ''), False, text
    # the user's typed messages; origin.kind filters out hook/task/command injections
    if (r.get('type') == 'user' and (r.get('origin') or {}).get('kind') == 'human'
            and isinstance(m, dict)):
        c = m.get('content')
        text = c if isinstance(c, str) else ''.join(
            b.get('text', '') for b in c if isinstance(b, dict) and b.get('type') == 'text')
        if text.strip():
            return r.get('timestamp', ''), True, text
    if r.get('type') == 'system' and r.get('subtype') == 'compact_boundary':
        return r.get('timestamp', ''), True, '/compact (context compacted)'


def final_codex(r):
    p = r.get('payload') or {}
    if r.get('type') == 'event_msg' and p.get('type') == 'task_complete' and p.get('last_agent_message'):
        return r.get('timestamp', ''), False, p['last_agent_message']
    if r.get('type') == 'event_msg' and p.get('type') == 'user_message' and p.get('message'):
        return r.get('timestamp', ''), True, p['message']
    if r.get('type') == 'event_msg' and p.get('type') == 'context_compacted':
        return r.get('timestamp', ''), True, '/compact (context compacted)'


# Compactions ride along like the user's messages: held, never wake me alone.
PARSERS = {'claude': ((b'"end_turn"', b'"human"', b'"compact_boundary"', b'"isAsync"', b'"backgroundTaskId"', b'"resumedAgentId"', b'"taskId"', b'"task_type"',
                       b'<task-notification>'), final_claude),
           'codex': ((b'"task_complete"', b'"user_message"', b'"context_compacted"'), final_codex)}


PEND_TTL = 3 * 3600  # ponytail: fixed expiry for missed completions; longest seats run ~1h


def _ago(secs):
    return time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(time.time() - secs))


def read_new(path, fmt, st, hold=True):
    """Read from the saved offset; use timestamps to avoid repeats after a rewrite."""
    needles, parse = PARSERS[fmt]
    s = os.stat(path)
    off = st.get('off', 0) if st.get('ino') == s.st_ino and s.st_size >= st.get('off', 0) else 0
    with open(path, 'rb') as f:
        f.seek(off)
        data = f.read()
    end = data.rfind(b'\n') + 1  # leave a half-written last line for next time
    out = []
    for line in data[:end].splitlines():
        if not any(n in line for n in needles):
            continue
        try:
            hit = parse(json.loads(line))
        except ValueError:
            continue
        if hit and (off or hit[0] > st.get('ts', '')):
            out.append(hit)
    first_run = 'ts' not in st
    st.update(ino=s.st_ino, off=off + end, path=path)
    if out:
        st['ts'] = max(st.get('ts', ''), max(t for t, _, _ in out))
    elif first_run:
        st['ts'] = ''
    # Finals while subagents run are interim: hold, emit only the latest when none are pending.
    # The agent's reply to a user message is never held unless it launched subagents first; it carries
    # any held finals with it, so a missed completion can't hold them forever.
    # pend maps tool_use_id -> launch ts; a launch whose completion we missed expires after PEND_TTL
    pend = st.get('pend', {})
    pend = pend if isinstance(pend, dict) else {}
    acc, res = st.get('acc', []), []
    reply = st.get('reply', False)
    for ts, kind, text in out:
        if kind == 'launch':
            pend[text] = ts
            reply = False  # a launch after the user's message makes the next final interim, not the reply
        elif kind == 'done':
            for k in [k for k in pend if set(k.split('|')) & set(text)]:
                pend.pop(k)
        elif kind:
            reply = reply or not text.startswith('/compact')
            res.append((ts, True, text))
        else:
            acc.append(text)
            # My own finals never hold: each turn ends with a waiter launch, so holding lags popups a turn
            if reply or not pend or not hold:
                reply = False
                res.append((ts, False, acc[-1]))
                acc = []
    # Only a TTL expiry flushes here
    live = {k: v for k, v in pend.items() if v > _ago(PEND_TTL)}
    expired, pend = len(live) < len(pend), live
    if acc and not pend and expired:  # held finals whose last pending launch just expired
        res.append((st['ts'], False, acc[-1]))
        acc = []
    st.update(pend=pend, acc=acc, reply=reply)
    return res[-1:] if first_run else res


def check(state, chars, missing, popups=False, held=None):
    """Print new messages. The user's lines are held until an agent final, so they never wake me alone."""
    held = [] if held is None else held
    found = False
    for name, (fmt, pat) in ROSTER.items():
        paths = glob.glob(os.path.join(HOME, pat))
        if not paths:
            if name not in missing:
                print(f'## {name}: no transcript found ({pat})\n', flush=True)
                missing.add(name)
            continue
        missing.discard(name)
        st = dict(state.get(name, {}))
        last = None  # one popup per member per poll: a backlog burst otherwise stacks a popup per final
        for ts, from_user, text in read_new(max(paths, key=os.path.getmtime), fmt, st, hold=name != SELF):
            if name == SELF:  # drop (quiet) parts, incl. ones joined with a stale held final
                text = '\n\n'.join(p for p in text.split('\n\n') if p.strip() != '(quiet)')
            if popups and not from_user and text.strip():
                last = text
            if name == SELF:
                continue
            cut = f'\n[... {len(text) - chars} more chars]' if 0 < chars < len(text) else ''
            who = f'{USER} → {name}' if from_user else name
            held.append(f'## {who} @ {ts}\n{text[:chars or None]}{cut}\n')
            if from_user:  # a P: exchange is personal: its reply rides along with the next final too
                if not text.startswith('/compact'):  # a compaction mid-exchange keeps it personal
                    st['priv'] = text.lstrip().startswith('P:')
            elif not st.pop('priv', False) and not text.lstrip().startswith('P:'):  # the agent's own P: too
                print('\n'.join(held), flush=True)
                held.clear()
                found = True
        if last:
            notify(name, last)
        state[name] = st
    return found


def save(state):
    tmp = STATE + '.tmp'
    json.dump(state, open(tmp, 'w'), indent=1)
    os.replace(tmp, STATE)


def main(advisor_projects):
    if sys.argv[1:2] == ['--popup']:
        return popup_wait(sys.argv[2])
    peek = '--peek' in sys.argv  # show without advancing state
    once = '--once' in sys.argv  # block until one agent final, print, exit: background Bash, no expiry beat
    watch = '--watch' in sys.argv or once  # --watch: stream forever in a terminal for a person to read
    chars = int(next((a.split('=')[1] for a in sys.argv if a.startswith('--chars=')), 0))  # 0 = full
    try:
        state = json.load(open(STATE))
    except (OSError, ValueError):
        state = {}
    missing = set()
    held = []  # ponytail: in memory only; printed before exit, a kill drops it (agent reply still arrives)
    while True:
        before = json.dumps(state)
        found = check(state, chars, missing, popups=watch and not peek, held=held)
        if not peek and json.dumps(state) != before:
            save(state)
        if not watch or found and once:  # --once exits too, so print any held user messages
            print('\n'.join(held), end='', flush=True)
        if found and once:  # rides along every heartbeat so it survives compaction
            print('[First officer: reply to the user only if you have input; otherwise reply exactly: (quiet). '
                  'Relaunch crew.py --once in background.]', flush=True)
            if advisor_projects:
                tags = ', '.join(f'{tag}: for {os.path.basename(path)}' for tag, path in advisor_projects.items())
                print(f'[Start a reply with one project tag to share it in CHAT.md ({tags}). '
                      'Untagged replies stay out of CHAT.md.]', flush=True)
        if not watch or found and once:
            break
        time.sleep(5)  # ponytail: stat polling, stdlib only; inotify if 5s latency ever matters


if __name__ == '__main__':
    try:
        with open(os.path.join(HERE, 'roster.json')) as f:
            config = json.load(f)
    except FileNotFoundError:
        sys.exit("Copy roster.example.json to roster.json and choose the sessions to watch.")
    ROSTER = config['sessions']
    SELF = config.get('advisor', SELF)
    USER = config.get('user', USER)
    COLORS = config.get('colors', {})
    main(config.get('advisor_projects', {}))
