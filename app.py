import os
import random
import string
import threading
import time
import urllib.request
from flask import Flask, request, jsonify, render_template_string

app = Flask(__name__)
PORT = int(os.environ.get("PORT", 10000))
ALPHABET = "АБВГҐДЕЄЖЗИІЇЙКЛМНОПРСТУФХЦЧШЩЬЮЯ"
POINTS = dict(zip(ALPHABET, [1,3,2,3,5,2,1,3,5,4,1,1,3,4,2,2,2,1,1,2,1,1,1,2,8,4,5,5,5,8,3,5,3]))
COUNTS = dict(zip(ALPHABET, [8,2,4,2,1,3,7,1,1,2,5,6,1,1,4,3,3,6,8,3,4,4,5,4,1,1,1,1,1,1,1,1,3]))
DICT_URL = "https://raw.githubusercontent.com/brown-uk/dict_uk/master/out/words_spell.txt"
dictionary = set()
dict_status = "Завантаження українського словника…"
rooms = {}
lock = threading.RLock()

def norm(s):
    return s.upper().replace("’", "").replace("'", "").strip()

def load_dictionary():
    global dictionary, dict_status
    local = os.path.join(os.path.dirname(__file__), "words_spell.txt")
    try:
        if os.path.exists(local):
            with open(local, encoding="utf-8") as f:
                source = f.read()
        else:
            req = urllib.request.Request(DICT_URL, headers={"User-Agent": "UkrErudit/2.0"})
            with urllib.request.urlopen(req, timeout=45) as response:
                source = response.read().decode("utf-8-sig")
        words = set()
        for line in source.splitlines():
            parts = line.split()
            if parts:
                word = norm(parts[0])
                if 2 <= len(word) <= 40 and all(ch in ALPHABET for ch in word):
                    words.add(word)
        if len(words) < 1000:
            raise ValueError("Словник завантажився неповністю")
        dictionary = words
        dict_status = f"Словник готовий: {len(words):,} словоформ"
    except Exception as exc:
        dictionary = {norm(w) for w in """АБИ АЖ АЗ БІК БІЛЬ БУКВА ВОДА ДІМ ДІД ДЕНЬ ДУБ ЖАР ЗАЄЦЬ ЗІРКА КІТ КІШКА КНИГА КОЛО КІНЬ ЛІС ЛІТО ЛЮДИ МАК МАМА МИР МІСТО МОВА МОРЕ НІЧ НІС НОГА ОКО ОРЕЛ ПАРА ПЕС ПІСНЯ РІКА РІК РУКА САД СИЛА СИН СІЛЬ СЛОВО СОН СТІЛ СТІНА СУМ ТАТО ТІНЬ ХАТА ХЛІБ ХМАРА ЦУКОР ЧАС ШУМ ЯБЛУКО УКРАЇНА МАШИНА СОБАКА КОМПЮТЕР""".split()}
        dict_status = f"Резервний словник (обмежений): {exc}"

threading.Thread(target=load_dictionary, daemon=True).start()

def new_bag():
    bag = [letter for letter, count in COUNTS.items() for _ in range(count)]
    random.shuffle(bag)
    return bag

def draw_tiles(room, pid):
    rack = room["players"][pid]["rack"]
    while len(rack) < 7 and room["bag"]:
        rack.append(room["bag"].pop())

def start_turn(room):
    room["turn_started"] = time.time()
    room["deadline"] = room["turn_started"] + 300 if room["timed"] else None

def remaining(room):
    if not room["timed"] or room["deadline"] is None:
        return None
    return max(0, int(room["deadline"] - time.time() + 0.999))

def finish_timeout(room):
    if room["timed"] and room["deadline"] is not None and time.time() >= room["deadline"] and not room["finished"]:
        expired = room["turn"]
        for r, c in list(room["pending"][expired]):
            tile = room["board"][r][c]
            if tile:
                room["players"][expired]["rack"].append(tile["l"])
                room["board"][r][c] = None
        room["pending"][expired] = []
        room["turn"] = (expired + 1) % len(room["players"])
        start_turn(room)
        room["last_message"] = f"Час гравця {room['players'][expired]['name']} вичерпано. Хід пропущено."

def snapshot(room, pid):
    finish_timeout(room)
    return {
        "code": room["code"], "you": pid, "players": [
            {"name": p["name"], "score": p["score"], "joined": p["joined"]}
            for p in room["players"]
        ],
        "board": room["board"], "rack": room["players"][pid]["rack"],
        "turn": room["turn"], "bag_count": len(room["bag"]),
        "started": room["started"], "finished": room["finished"],
        "winner": room["winner"], "timed": room["timed"],
        "remaining": remaining(room), "deadline": room["deadline"],
        "last_message": room["last_message"], "dict_status": dict_status,
        "pending": room["pending"][pid]
    }

def get_line(board, r, c, dr, dc):
    rr, cc = r, c
    while 0 <= rr-dr < 15 and 0 <= cc-dc < 15 and board[rr-dr][cc-dc]:
        rr -= dr
        cc -= dc
    word, cells = "", []
    while 0 <= rr < 15 and 0 <= cc < 15 and board[rr][cc]:
        word += board[rr][cc]["l"]
        cells.append((rr, cc))
        rr += dr
        cc += dc
    return word, cells

HTML = r"""<!doctype html>
<html lang="uk"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Український Ерудит</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#17212b;color:#f5f7fa;font-family:Arial,sans-serif}
.wrap{max-width:1120px;margin:auto;padding:16px}.top{text-align:center}.top h1{color:#f3c66b;margin:8px}
.panel{background:#243342;border-radius:15px;padding:15px;margin:12px 0}
button,input,select{font-size:16px;border:0;border-radius:9px;padding:11px;margin:4px}
button{background:#e8b85e;color:#17212b;font-weight:bold;cursor:pointer}button:disabled{opacity:.4;cursor:not-allowed}
input,select{background:white;max-width:100%}.muted{color:#b8c5d1;font-size:13px}
#game{display:none}.layout{display:grid;grid-template-columns:minmax(0,1fr) 240px;gap:14px}
.board{display:grid;grid-template-columns:repeat(15,minmax(0,1fr));gap:2px;background:#536474;padding:4px;border-radius:8px}
.cell{aspect-ratio:1;background:#e8d9b9;color:#17212b;border-radius:3px;display:flex;align-items:center;justify-content:center;font-weight:bold;position:relative;cursor:pointer;min-width:0;font-size:clamp(9px,2vw,17px)}
.cell.center{background:#e6a34a}.cell.tile{background:#fff0cc;box-shadow:inset 0 0 0 2px #9b7848}.cell.pending{background:#b7e6c9}.cell small{position:absolute;right:2px;bottom:1px;font-size:8px}
.rack{display:flex;justify-content:center;gap:6px;flex-wrap:wrap;margin:12px 0;min-height:48px}
.tile{width:42px;height:46px;background:#f4c875;color:#222;border-radius:6px;display:flex;align-items:center;justify-content:center;font-weight:bold;font-size:21px;cursor:pointer;border:2px solid transparent;position:relative}
.tile.sel{border-color:#65dfa0;transform:translateY(-4px)}.tile small{position:absolute;right:3px;bottom:1px;font-size:9px}
.player{padding:10px;background:#33495b;border-radius:8px;margin:6px 0}.active{outline:2px solid #65dfa0}
#msg{min-height:24px;color:#9fe0b8}.actions{display:flex;flex-wrap:wrap;justify-content:center}
.timer{font-size:30px;font-weight:bold;text-align:center;background:#16232d;padding:12px;border-radius:10px;margin:8px 0;color:#83e0ad}
.timer.warning{color:#ff5555;background:#3a2024;animation:pulse 1s infinite}@keyframes pulse{50%{opacity:.65}}
@media(max-width:760px){.layout{grid-template-columns:1fr}.side{display:grid;grid-template-columns:1fr 1fr;gap:8px}.board{gap:1px;padding:2px}.wrap{padding:7px}.cell small{font-size:6px}}
</style></head><body><div class="wrap">
<div class="top"><h1>🇺🇦 УКРАЇНСЬКИЙ ЕРУДИТ</h1><div class="muted">Створи кімнату та запроси друга або ще трьох гравців</div></div>
<div id="lobby" class="panel">
<h3>Нова гра</h3>
<input id="name" placeholder="Твоє ім’я" maxlength="18">
<label>Гравців: <select id="count"><option value="2">2 гравці</option><option value="4">4 гравці</option></select></label>
<label>Час: <select id="mode"><option value="0">Без обмеження часу</option><option value="1">5 хвилин на кожен хід</option></select></label>
<button onclick="createRoom()">Створити кімнату</button>
<hr style="border-color:#465767"><h3>Приєднатися</h3>
<input id="code" placeholder="Код кімнати" maxlength="5"><button onclick="joinRoom()">Приєднатися</button>
<p class="muted" id="lobbymsg">Завантаження словника…</p>
</div>
<div id="game" class="panel">
<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px"><b id="roomtitle"></b><button onclick="shareLink()">Копіювати посилання</button></div>
<div id="clock" class="timer" style="display:none">05:00</div><p id="msg"></p>
<div class="layout"><div>
<div id="board" class="board"></div><div class="rack" id="rack"></div>
<div class="actions"><button onclick="submitMove()">Підтвердити хід</button><button onclick="passTurn()">Пропустити хід</button></div>
<div class="muted" style="text-align:center">Натисни літеру на підставці, потім клітинку. Двічі натисни на викладену тобою літеру, щоб повернути її. Підтвердити хід можна лише після складання правильних слів.</div>
</div><div class="side"><div><h3>Гравці</h3><div id="players"></div></div><div><h3>Гра</h3>
<div class="player">Літер у мішку: <b id="bag"></b></div><div class="player" id="dict"></div>
<div class="muted">Після підтвердження ходу підставка поповнюється до 7 літер.</div></div></div>
</div></div></div>
<script>
let room=null,me=null,state=null,selected=null,poll=null,clockTick=null;
const $=id=>document.getElementById(id);
function say(t){$('msg').textContent=t}
async function api(path,data={}){let r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});let j=await r.json();if(!r.ok)throw Error(j.error||'Помилка');return j}
async function createRoom(){try{let j=await api('/api/create',{name:$('name').value||'Гравець 1',count:+$('count').value,timed:$('mode').value==='1'});room=j.code;me=j.pid;enter()}catch(e){$('lobbymsg').textContent=e.message}}
async function joinRoom(){try{let j=await api('/api/join',{code:$('code').value.toUpperCase(),name:$('name').value||'Гравець'});room=j.code;me=j.pid;enter()}catch(e){$('lobbymsg').textContent=e.message}}
function enter(){$('lobby').style.display='none';$('game').style.display='block';history.replaceState({},'',`?room=${room}`);$('roomtitle').textContent='Кімната '+room;refresh();if(poll)clearInterval(poll);poll=setInterval(refresh,700);if(clockTick)clearInterval(clockTick);clockTick=setInterval(drawClock,200)}
async function refresh(){if(!room)return;try{let r=await fetch(`/api/state/${room}/${me}`);state=await r.json();if(state.error){say(state.error);return}render()}catch(e){}}
function drawClock(){if(!state||!state.timed){$('clock').style.display='none';return}$('clock').style.display='block';let n=state.remaining??300;$('clock').textContent=String(Math.floor(n/60)).padStart(2,'0')+':'+String(n%60).padStart(2,'0');$('clock').classList.toggle('warning',n<=30);if(state.finished)$('clock').textContent='ЧАС ВИЧЕРПАНО'}
function render(){
 $('dict').textContent=state.dict_status;$('bag').textContent=state.bag_count;drawClock();
 $('players').innerHTML=state.players.map((p,i)=>`<div class="player ${i===state.turn&&!state.finished?'active':''}">${esc(p.name)}<br>Очки: <b>${p.score}</b> ${p.joined?'':'(очікує)'}</div>`).join('');
 let b=$('board');b.innerHTML='';
 for(let r=0;r<15;r++)for(let c=0;c<15;c++){let t=state.board[r][c],d=document.createElement('div');d.className='cell'+(r===7&&c===7?' center':'')+(t?' tile':'')+(t&&t.pending?' pending':'');d.textContent=t?t.l:((r===7&&c===7)?'★':'');if(t){let sm=document.createElement('small');sm.textContent=t.p;d.appendChild(sm);if(t.pending&&t.owner===me)d.ondblclick=()=>undoTile(r,c)}else d.onclick=()=>place(r,c);b.appendChild(d)}
 let rack=$('rack');rack.innerHTML='';state.rack.forEach((l,i)=>{let d=document.createElement('div');d.className='tile'+(selected===i?' sel':'');d.textContent=l;let sm=document.createElement('small');sm.textContent=tilePoints(l);d.appendChild(sm);d.onclick=()=>{selected=i;render()};rack.appendChild(d)});
 let myTurn=state.turn===me&&!state.finished;document.querySelectorAll('.actions button').forEach(x=>x.disabled=!myTurn);
 say(state.finished?state.last_message:(state.last_message+(myTurn?' — твій хід':' — хід суперника')));
}
function tilePoints(l){return ({А:1,Б:3,В:2,Г:3,Ґ:5,Д:2,Е:1,Є:3,Ж:5,З:4,И:1,І:1,Ї:3,Й:4,К:2,Л:2,М:2,Н:1,О:1,П:2,Р:1,С:1,Т:1,У:2,Ф:8,Х:4,Ц:5,Ч:5,Ш:5,Щ:8,Ь:3,Ю:5,Я:3})[l]||0}
function esc(s){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
async function place(r,c){if(!state||state.turn!==me||selected===null||state.finished)return;try{await api('/api/place',{room,pid:me,index:selected,r,c});selected=null;await refresh()}catch(e){say(e.message)}}
async function undoTile(r,c){try{await api('/api/undo-one',{room,pid:me,r,c});await refresh()}catch(e){say(e.message)}}
async function submitMove(){try{let j=await api('/api/submit',{room,pid:me});say(j.message);await refresh()}catch(e){say(e.message)}}
async function passTurn(){try{let j=await api('/api/pass',{room,pid:me});say(j.message);await refresh()}catch(e){say(e.message)}}
async function shareLink(){let url=location.origin+'/?room='+room;try{await navigator.clipboard.writeText(url);say('Посилання скопійовано! Надішли його друзям.')}catch(e){prompt('Скопіюй посилання:',url)}}
const params=new URLSearchParams(location.search);if(params.get('room')){$('code').value=params.get('room');$('lobbymsg').textContent='Введи ім’я та натисни «Приєднатися».'}
</script></body></html>"""

@app.get("/")
def home():
    return render_template_string(HTML)

@app.get("/health")
def health():
    return {"ok": True, "dictionary": dict_status}

@app.post("/api/create")
def create():
    d = request.get_json(force=True)
    count = int(d.get("count", 2))
    if count not in (2, 4):
        return jsonify(error="Можна вибрати лише 2 або 4 гравців."), 400
    code = ''.join(random.choices(string.ascii_uppercase + string.digits, k=5))
    players = [{"name": str(d.get("name") or "Гравець 1")[:18], "score": 0, "rack": [], "joined": True}]
    players += [{"name": "", "score": 0, "rack": [], "joined": False} for _ in range(count - 1)]
    game = {
        "code": code, "players": players, "board": [[None for _ in range(15)] for _ in range(15)],
        "bag": new_bag(), "turn": 0, "pending": [[] for _ in players], "started": False,
        "required": count, "timed": bool(d.get("timed")), "deadline": None, "turn_started": None,
        "finished": False, "winner": None, "last_message": f"Кімнату створено. Потрібно гравців: {count}."
    }
    for i in range(count):
        draw_tiles(game, i)
    with lock:
        rooms[code] = game
    return jsonify(code=code, pid=0)

@app.post("/api/join")
def join():
    d = request.get_json(force=True)
    code = str(d.get("code", "")).upper()
    with lock:
        game = rooms.get(code)
        if not game:
            return jsonify(error="Кімнату не знайдено. Перевір код."), 404
        if game["started"] or all(p["joined"] for p in game["players"]):
            return jsonify(error="Кімната вже заповнена."), 409
        pid = next(i for i, p in enumerate(game["players"]) if not p["joined"])
        game["players"][pid].update(name=str(d.get("name") or f"Гравець {pid+1}")[:18], joined=True)
        if all(p["joined"] for p in game["players"]):
            game["started"] = True
            start_turn(game)
            game["last_message"] = "Усі гравці приєдналися. Гра почалася!"
        else:
            game["last_message"] = f"Приєднався {game['players'][pid]['name']}. Очікуємо інших гравців."
    return jsonify(code=code, pid=pid)

@app.get("/api/state/<code>/<int:pid>")
def get_state(code, pid):
    with lock:
        game = rooms.get(code)
        if not game or not 0 <= pid < len(game["players"]):
            return jsonify(error="Кімнату не знайдено."), 404
        return jsonify(snapshot(game, pid))

@app.post("/api/place")
def place():
    d = request.get_json(force=True)
    with lock:
        game = rooms.get(d.get("room"))
        if not game: return jsonify(error="Кімнату не знайдено."), 404
        finish_timeout(game)
        pid = int(d.get("pid", -1))
        if game["finished"]: return jsonify(error="Гру завершено."), 400
        if not game["started"]: return jsonify(error="Очікуємо, поки приєднаються всі гравці."), 400
        if pid != game["turn"]: return jsonify(error="Зараз не твій хід."), 400
        try: r, c, i = int(d["r"]), int(d["c"]), int(d["index"])
        except Exception: return jsonify(error="Некоректні координати."), 400
        rack = game["players"][pid]["rack"]
        if not (0 <= r < 15 and 0 <= c < 15 and 0 <= i < len(rack)): return jsonify(error="Некоректна літера або клітинка."), 400
        if game["board"][r][c] is not None: return jsonify(error="Клітинка зайнята."), 400
        letter = rack.pop(i)
        game["board"][r][c] = {"l": letter, "p": POINTS[letter], "pending": True, "owner": pid}
        game["pending"][pid].append([r, c])
        game["last_message"] = "Літеру викладено. Подвійне натискання повертає її на підставку."
    return jsonify(ok=True)

@app.post("/api/undo-one")
def undo_one():
    d = request.get_json(force=True)
    with lock:
        game = rooms.get(d.get("room"))
        if not game: return jsonify(error="Кімнату не знайдено."), 404
        pid = int(d.get("pid", -1))
        if pid != game["turn"] or game["finished"]: return jsonify(error="Зараз не твій хід."), 400
        r, c = int(d["r"]), int(d["c"])
        if not (0 <= r < 15 and 0 <= c < 15): return jsonify(error="Некоректна клітинка."), 400
        tile = game["board"][r][c]
        if not tile or not tile.get("pending") or tile.get("owner") != pid:
            return jsonify(error="Цю літеру не можна повернути."), 400
        game["players"][pid]["rack"].append(tile["l"])
        game["board"][r][c] = None
        game["pending"][pid].remove([r, c])
        game["last_message"] = "Літеру повернуто на підставку."
    return jsonify(ok=True)

def validate_and_score(game, pid):
    pending = game["pending"][pid]
    if not pending:
        return None, "Спочатку виклади літери."
    rows, cols = {r for r, c in pending}, {c for r, c in pending}
    if len(rows) > 1 and len(cols) > 1:
        return None, "Усі нові літери мають бути в одному рядку або стовпці."
    before = [(r, c) for r in range(15) for c in range(15)
              if game["board"][r][c] and not game["board"][r][c].get("pending")]
    if not before:
        if not any((r, c) == (7, 7) for r, c in pending):
            return None, "Перше слово має проходити через центральну клітинку ★."
    else:
        adjacent = any(
            0 <= r+dr < 15 and 0 <= c+dc < 15 and game["board"][r+dr][c+dc]
            and not game["board"][r+dr][c+dc].get("pending")
            for r, c in pending for dr, dc in ((0,1),(0,-1),(1,0),(-1,0))
        )
        if not adjacent:
            return None, "Нове слово має торкатися вже викладених літер."
    # Main direction follows multiple tiles; for one tile, detect its word direction.
    if len(rows) == 1 and len(pending) > 1:
        dr, dc = 0, 1
    elif len(cols) == 1 and len(pending) > 1:
        dr, dc = 1, 0
    elif len(pending) == 1:
        r0, c0 = pending[0]
        horizontal = ((c0 > 0 and game["board"][r0][c0-1]) or
                      (c0 < 14 and game["board"][r0][c0+1]))
        dr, dc = (0, 1) if horizontal else (1, 0)
    else:
        return None, "Розмісти літери в одному рядку або стовпці."
    main, main_cells = get_line(game["board"], pending[0][0], pending[0][1], dr, dc)
    if len(main) < 2:
        return None, "Потрібно скласти слово щонайменше з двох літер."
    if not all(tuple(pos) in main_cells for pos in pending):
        return None, "Нові літери мають належати одному суцільному слову."
    formed = [(main, main_cells)]
    # Every cross-word made by a newly placed tile also scores.
    cr, cc = dc, dr
    for r, c in pending:
        word, cells = get_line(game["board"], r, c, cr, cc)
        if len(word) > 1:
            formed.append((word, cells))
    # Avoid scoring the same word twice.
    unique = {}
    for word, cells in formed:
        key = tuple(cells)
        unique[key] = (word, cells)
    formed = list(unique.values())
    bad = [word for word, _ in formed if norm(word) not in dictionary]
    if bad:
        return None, "Немає у словнику: " + ", ".join(bad) + ". Перевір написання."
    total = sum(sum(game["board"][r][c]["p"] for r, c in cells) for _, cells in formed)
    if len(pending) == 7:
        total += 50
    return (total, [w for w, _ in formed]), None

@app.post("/api/submit")
def submit():
    d = request.get_json(force=True)
    with lock:
        game = rooms.get(d.get("room"))
        if not game: return jsonify(error="Кімнату не знайдено."), 404
        finish_timeout(game)
        pid = int(d.get("pid", -1))
        if game["finished"]: return jsonify(error="Гру завершено."), 400
        if pid != game["turn"]: return jsonify(error="Зараз не твій хід."), 400
        result, error = validate_and_score(game, pid)
        if error: return jsonify(error=error), 400
        points, words = result
        game["players"][pid]["score"] += points
        for r, c in game["pending"][pid]:
            game["board"][r][c]["pending"] = False
            game["board"][r][c].pop("owner", None)
        game["pending"][pid] = []
        draw_tiles(game, pid)
        game["turn"] = (pid + 1) % len(game["players"])
        start_turn(game)
        game["last_message"] = f"{game['players'][pid]['name']} склав: {', '.join(words)}. Разом +{points} балів."
    return jsonify(ok=True, message=game["last_message"])

@app.post("/api/pass")
def passed():
    d = request.get_json(force=True)
    with lock:
        game = rooms.get(d.get("room"))
        if not game: return jsonify(error="Кімнату не знайдено."), 404
        finish_timeout(game)
        pid = int(d.get("pid", -1))
        if game["finished"]: return jsonify(error="Гру завершено."), 400
        if pid != game["turn"]: return jsonify(error="Зараз не твій хід."), 400
        if game["pending"][pid]: return jsonify(error="Спочатку поверни всі непідтверджені літери подвійним натисканням."), 400
        game["turn"] = (pid + 1) % len(game["players"])
        start_turn(game)
        game["last_message"] = f"{game['players'][pid]['name']} пропустив хід."
    return jsonify(ok=True, message=game["last_message"])

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=PORT)
