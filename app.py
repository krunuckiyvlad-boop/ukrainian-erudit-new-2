import os
import re
import time
import random
import string
import threading
import urllib.request
from flask import Flask, request, jsonify, render_template_string

app = Flask(__name__)
PORT = int(os.environ.get("PORT", 10000))

TILES = {
    "А": (9, 1), "Б": (2, 3), "В": (2, 2), "Г": (2, 3), "Ґ": (1, 5),
    "Д": (4, 2), "Е": (7, 1), "Є": (1, 3), "Ж": (1, 4), "З": (1, 4),
    "И": (5, 1), "І": (6, 1), "Ї": (1, 3), "Й": (1, 4), "К": (4, 2),
    "Л": (3, 2), "М": (3, 2), "Н": (5, 1), "О": (8, 1), "П": (3, 2),
    "Р": (4, 1), "С": (4, 1), "Т": (5, 1), "У": (4, 1), "Ф": (1, 5),
    "Х": (1, 5), "Ц": (1, 5), "Ч": (1, 4), "Ш": (1, 5), "Щ": (1, 8),
    "Ь": (2, 3), "Ю": (1, 3), "Я": (3, 2), "*": (2, 0)
}
LETTER_POINTS = {k: v[1] for k, v in TILES.items()}
DICTIONARY_URLS = ["https://raw.githubusercontent.com/brown-uk/dict_uk/master/dict_uk.txt"]
WORD_SET = set()
DICT_STATUS = "Словник завантажується"
DICT_LOCK = threading.Lock()

def normalize_word(value):
    return re.sub(r"[^А-ЯІЇЄҐ]", "", str(value).upper().replace("’", "").replace("'", "").replace("-", ""))

def load_dictionary():
    global WORD_SET, DICT_STATUS
    words = set()
    local_path = os.path.join(os.path.dirname(__file__), "words_spell.txt")
    if os.path.exists(local_path):
        try:
            with open(local_path, "r", encoding="utf-8") as f:
                words.update(normalize_word(line.strip()) for line in f if 2 <= len(normalize_word(line.strip())) <= 30)
        except OSError:
            pass
    if not words:
        for url in DICTIONARY_URLS:
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "UkrainianErudyt/1.0"})
                with urllib.request.urlopen(req, timeout=12) as response:
                    data = response.read().decode("utf-8", errors="ignore")
                for line in data.splitlines():
                    candidate = line.split("\t")[1] if "\t" in line and line[:1].isdigit() else line
                    candidate = normalize_word(candidate)
                    if 2 <= len(candidate) <= 30:
                        words.add(candidate)
                if words:
                    break
            except Exception:
                continue
    with DICT_LOCK:
        WORD_SET = words
        DICT_STATUS = f"Завантажено слів: {len(words)}" if words else "Зовнішній словник недоступний; діє базова перевірка"

threading.Thread(target=load_dictionary, daemon=True).start()

ROOMS = {}
ROOM_LOCK = threading.RLock()
BOARD_SIZE = 15
CENTER = (7, 7)
TURN_SECONDS = 300
PREMIUM = {
    "TW": {(0,0),(0,7),(0,14),(7,0),(7,14),(14,0),(14,7),(14,14)},
    "DW": {(1,1),(2,2),(3,3),(4,4),(7,7),(10,10),(11,11),(12,12),(13,13),(1,13),(2,12),(3,11),(4,10),(10,4),(11,3),(12,2),(13,1)},
    "TL": {(1,5),(1,9),(5,1),(5,5),(5,9),(5,13),(9,1),(9,5),(9,9),(9,13),(13,5),(13,9)},
    "DL": {(0,3),(0,11),(2,6),(2,8),(3,0),(3,7),(3,14),(6,2),(6,6),(6,8),(6,12),(7,3),(7,11),(8,2),(8,6),(8,8),(8,12),(11,0),(11,7),(11,14),(12,6),(12,8),(14,3),(14,11)}
}

def new_bag():
    bag = []
    for letter, (count, _) in TILES.items():
        bag.extend([letter] * count)
    random.shuffle(bag)
    return bag

def get_player(room, player_id):
    return next((p for p in room["players"] if p["id"] == player_id), None)

def refill_rack(room, player):
    while len(player["rack"]) < 7 and room["bag"]:
        player["rack"].append(room["bag"].pop())

def advance_turn(room, reason=None):
    if not room["players"]:
        return
    if reason:
        current = room["players"][room["current"]]
        room["history"].append(f"Час гравця {current['name']} вичерпано. Хід пропущено.")
    room["current"] = (room["current"] + 1) % len(room["players"])
    room["turn_started"] = time.time()
    if reason:
        room["passes"] += 1
    if room["passes"] >= len(room["players"]) * 2:
        room["status"] = "finished"
        room["winner"] = max(room["players"], key=lambda p: p["score"])["name"]

def check_timer(room):
    if room["status"] == "playing" and time.time() - room["turn_started"] >= TURN_SECONDS:
        advance_turn(room, "timeout")

def room_state(room, player_id):
    check_timer(room)
    me = get_player(room, player_id)
    remaining = max(0, TURN_SECONDS - int(time.time() - room["turn_started"])) if room["status"] == "playing" else TURN_SECONDS
    return {
        "code": room["code"],
        "board": room["board"],
        "players": [{"id": p["id"], "name": p["name"], "score": p["score"],
                     "rack_count": len(p["rack"]), "is_me": p["id"] == player_id}
                    for p in room["players"]],
        "current": room["current"],
        "current_name": room["players"][room["current"]]["name"] if room["players"] else "",
        "my_rack": me["rack"] if me else [],
        "bag_count": len(room["bag"]),
        "history": room["history"][-15:],
        "status": room["status"],
        "winner": room.get("winner"),
        "host_id": room["host_id"],
        "turn_seconds": remaining,
        "dictionary_status": DICT_STATUS,
        "is_my_turn": bool(me and room["status"] == "playing" and room["players"][room["current"]]["id"] == player_id)
    }

def adjacent_positions(r, c):
    for dr, dc in ((-1,0),(1,0),(0,-1),(0,1)):
        nr, nc = r+dr, c+dc
        if 0 <= nr < 15 and 0 <= nc < 15:
            yield nr, nc

def word_at(board, r, c, dr, dc):
    sr, sc = r, c
    while 0 <= sr-dr < 15 and 0 <= sc-dc < 15 and board[sr-dr][sc-dc]:
        sr -= dr
        sc -= dc
    letters, cells = [], []
    rr, cc = sr, sc
    while 0 <= rr < 15 and 0 <= cc < 15 and board[rr][cc]:
        letters.append(board[rr][cc]["letter"])
        cells.append((rr, cc))
        rr += dr
        cc += dc
    return "".join(letters), cells

def validate_and_score(room, placements):
    board = room["board"]
    if not placements:
        return False, "Постав хоча б одну літеру.", 0
    coords = [(p["r"], p["c"]) for p in placements]
    if len(set(coords)) != len(coords):
        return False, "Не можна поставити дві літери в одну клітинку.", 0
    for p in placements:
        r, c = p["r"], p["c"]
        if not (0 <= r < 15 and 0 <= c < 15):
            return False, "Клітинка поза ігровим полем.", 0
        if board[r][c]:
            return False, "Ця клітинка вже зайнята.", 0
        if p["letter"] not in TILES:
            return False, "Невідома літера.", 0
    rows, cols = {r for r,c in coords}, {c for r,c in coords}
    if len(rows) > 1 and len(cols) > 1:
        return False, "Усі нові літери мають бути в одному рядку або стовпці.", 0
    dr, dc = (0,1) if len(rows) == 1 else (1,0)
    ordered = sorted(coords, key=lambda x: x[1] if dr == 0 else x[0])
    coord_set = set(coords)
    for a, b in zip(ordered, ordered[1:]):
        ar, ac = a
        br, bc = b
        distance = abs(br-ar) + abs(bc-ac)
        for step in range(1, distance):
            rr, cc = ar+dr*step, ac+dc*step
            if not board[rr][cc] and (rr,cc) not in coord_set:
                return False, "Між літерами не повинно бути порожніх клітинок.", 0
    occupied_before = any(board[r][c] for r in range(15) for c in range(15))
    if not occupied_before:
        if CENTER not in coords:
            return False, "Перше слово має проходити через центральну клітинку.", 0
    elif not any(any(board[nr][nc] for nr,nc in adjacent_positions(r,c)) for r,c in coords):
        return False, "Нове слово має торкатися вже викладених літер.", 0
    temp = [row[:] for row in board]
    for p in placements:
        temp[p["r"]][p["c"]] = {"letter":p["letter"], "points":LETTER_POINTS[p["letter"]]}
    words = set()
    main_word, _ = word_at(temp, coords[0][0], coords[0][1], dr, dc)
    if len(main_word) > 1:
        words.add(main_word)
    for r,c in coords:
        cross, _ = word_at(temp, r, c, (1,0) if dr == 0 else (0,1))
        if len(cross) > 1:
            words.add(cross)
    if not words:
        return False, "Потрібно утворити слово щонайменше з двох літер.", 0
    if WORD_SET:
        invalid = [w for w in words if w not in WORD_SET]
        if invalid:
            return False, "Немає у словнику: " + ", ".join(sorted(invalid)), 0
    total, scored = 0, []
    for r,c in coords:
        for axis in ((0,1),(1,0)):
            w,cells = word_at(temp,r,c,*axis)
            if len(w)>1 and w not in [x[0] for x in scored]:
                scored.append((w,cells))
    for word,cells in scored:
        subtotal, multiplier = 0, 1
        for r,c in cells:
            points = temp[r][c]["points"]
            if (r,c) in coord_set:
                if (r,c) in PREMIUM["DL"]: points *= 2
                elif (r,c) in PREMIUM["TL"]: points *= 3
                if (r,c) in PREMIUM["DW"]: multiplier *= 2
                elif (r,c) in PREMIUM["TW"]: multiplier *= 3
            subtotal += points
        total += subtotal * multiplier
    if len(placements) == 7:
        total += 50
    return True, "Слова: " + ", ".join(sorted(words)), total

PAGE = r"""<!DOCTYPE html>
<html lang="uk"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Український Ерудит</title><style>
:root{--bg:#171b21;--panel:#252c34;--gold:#e8c58d}
*{box-sizing:border-box}body{margin:0;padding:14px;background:var(--bg);color:#f5f5f5;font-family:system-ui,Arial}
.wrap{max-width:1000px;margin:auto}header{text-align:center;margin:8px 0 18px}h1{margin:0;color:var(--gold);font-size:clamp(25px,5vw,38px)}
.sub{color:#aeb6bf;margin-top:5px}.panel{background:var(--panel);border:1px solid #414b55;border-radius:14px;padding:14px;margin:12px 0}
.row{display:flex;gap:10px;align-items:center;justify-content:center;flex-wrap:wrap}input{min-width:0;padding:12px;border-radius:9px;border:1px solid #59636e;background:#171d24;color:white;font-size:16px}
button{border:0;border-radius:9px;padding:12px 16px;background:#b98248;color:white;font-weight:700;font-size:14px;cursor:pointer}
button.green{background:#287b54}button.gray{background:#485461}button:disabled{opacity:.4}.hidden{display:none!important}
.stats{display:flex;justify-content:space-around;gap:10px;flex-wrap:wrap;text-align:center}.stat{min-width:90px;color:var(--gold);font-size:13px}.stat b{display:block;color:white;font-size:23px}
.board-scroll{overflow-x:auto;padding:4px 0 12px}.board{width:min(100%,690px);min-width:310px;aspect-ratio:1;margin:auto;display:grid;grid-template-columns:repeat(15,minmax(0,1fr));grid-template-rows:repeat(15,minmax(0,1fr));gap:2px;padding:5px;background:#54351f;border:3px solid #987047;border-radius:10px}
.cell{position:relative;min-width:0;min-height:0;border:1px solid #a9855e;border-radius:2px;background:#dfbd91;color:#4b3320;display:flex;align-items:center;justify-content:center;font-weight:800;font-size:clamp(7px,1.7vw,14px);cursor:pointer;user-select:none;touch-action:manipulation}
.cell.tw{background:#b85d55;color:white}.cell.dw{background:#e8c36e}.cell.tl{background:#d77d70;color:white}.cell.dl{background:#91b9d1}.cell.center{background:#d99b55}
.cell.occupied{background:#f1d5a5;box-shadow:inset 0 0 4px #79532f;font-size:clamp(9px,2.2vw,17px)}.cell.pending{outline:2px solid white;z-index:1}
.rack{display:flex;justify-content:center;flex-wrap:wrap;gap:7px;min-height:65px;padding:12px;background:linear-gradient(#80532f,#56351f);border:3px solid #a77a4b;border-radius:12px}
.letter{position:relative;width:clamp(36px,8vw,49px);height:clamp(36px,8vw,49px);display:flex;align-items:center;justify-content:center;background:linear-gradient(145deg,#f7dfae,#d8ad70);border:1px solid #a77b45;border-radius:6px;color:#402b19;font-size:22px;font-weight:800;box-shadow:0 3px 4px #0005;cursor:pointer}
.letter.sel{transform:translateY(-7px);outline:3px solid white}.letter small{position:absolute;right:3px;bottom:1px;font-size:9px}
.message{min-height:24px;text-align:center;color:var(--gold);margin:10px 0}.legend{display:flex;justify-content:center;flex-wrap:wrap;gap:10px;font-size:11px;color:#cbd0d5;margin:8px}
.legend span{display:flex;align-items:center;gap:4px}.swatch{width:13px;height:13px;border-radius:2px}.players{display:flex;justify-content:space-around;gap:8px;flex-wrap:wrap}
.player{padding:9px 14px;background:#192129;border-radius:9px}.player.active{outline:2px solid var(--gold)}.history{font-size:13px;color:#c5cbd1;max-height:110px;overflow:auto}
footer{text-align:center;color:#7f8993;font-size:11px;margin:18px}@media(max-width:500px){body{padding:7px}.panel{padding:10px}.board{gap:1px;padding:3px}button{padding:11px 12px;font-size:13px}}
</style></head><body><div class="wrap">
<header><h1>🇺🇦 Український Ерудит</h1><div class="sub">Складай українські слова та змагайся з друзями онлайн</div></header>
<section id="lobby" class="panel"><h3 style="text-align:center;margin-top:2px">Створи гру або приєднайся</h3>
<div class="row"><input id="name" maxlength="18" placeholder="Твоє ім’я"><button class="green" onclick="createRoom()">Створити кімнату</button></div>
<div class="row" style="margin-top:12px"><input id="joinCode" maxlength="5" inputmode="numeric" placeholder="Код із 5 цифр"><button onclick="joinRoom()">Приєднатися</button></div><div class="message" id="lobbyMsg"></div>
</section>
<section id="game" class="hidden"><div class="panel"><div class="stats">
<div class="stat">Код кімнати<b id="code">-----</b></div><div class="stat">Літер у мішку<b id="bag">0</b></div><div class="stat">Хід гравця<b id="turnName">—</b></div><div class="stat">Час ходу<b id="timer">05:00</b></div></div>
<div class="row" style="margin-top:12px"><button class="gray" onclick="copyInvite()">Скопіювати запрошення</button><button class="gray" onclick="refresh()">Оновити</button><button id="startBtn" class="green hidden" onclick="startGame()">Почати гру</button></div>
<div class="players" id="players" style="margin-top:12px"></div><div class="message" id="lobbyGameMsg"></div></div>
<div class="board-scroll"><div id="board" class="board"></div></div>
<div class="legend"><span><i class="swatch" style="background:#91b9d1"></i>Подвійна літера</span><span><i class="swatch" style="background:#d77d70"></i>Потрійна літера</span><span><i class="swatch" style="background:#e8c36e"></i>Подвійне слово</span><span><i class="swatch" style="background:#b85d55"></i>Потрійне слово</span></div>
<div class="panel"><div style="text-align:center;color:var(--gold);margin-bottom:9px">Твої літери — вибери літеру, потім клітинку</div><div id="rack" class="rack"></div>
<div class="row" style="margin-top:12px"><button class="green" onclick="submitMove()">Зіграти слово</button><button class="gray" onclick="clearMove()">Скасувати літери</button><button class="gray" onclick="passTurn()">Пропустити хід</button></div>
<div class="message" id="message"></div><div style="text-align:center;color:#aeb6bf;font-size:12px">Щоб повернути викладену літеру, натисни на неї двічі.</div></div>
<div class="panel"><b>Останні ходи</b><div class="history" id="history">Поки ходів немає.</div></div></section>
<footer>Український Ерудит · Онлайн-гра до чотирьох гравців</footer></div>
<script>
let roomCode=null,playerId=localStorage.getItem('eruditPlayerId')||('p'+Math.random().toString(36).slice(2));
localStorage.setItem('eruditPlayerId',playerId);let state=null,selectedRackIndex=null,pending={},poller=null,lastTap={};
const $=id=>document.getElementById(id);
async function api(path,data={}){const res=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...data,player_id:playerId,code:roomCode})});const out=await res.json();if(!res.ok||!out.ok)throw new Error(out.error||'Сталася помилка');return out}
function showMessage(s){$('message').textContent=s}
async function createRoom(){try{const x=await api('/api/create',{name:$('name').value.trim()||'Гравець 1'});roomCode=x.code;enterGame(x.state)}catch(e){$('lobbyMsg').textContent=e.message}}
async function joinRoom(){try{const x=await api('/api/join',{name:$('name').value.trim()||'Гравець'}); }catch(e){} 
 try{const x=await api('/api/join',{name:$('name').value.trim()||'Гравець',join_code:$('joinCode').value.trim()});roomCode=x.code;enterGame(x.state)}catch(e){$('lobbyMsg').textContent=e.message}}
function enterGame(s){state=s;$('lobby').classList.add('hidden');$('game').classList.remove('hidden');render();if(poller)clearInterval(poller);poller=setInterval(()=>{if(roomCode)refresh(true)},1000)}
async function refresh(silent=false){if(!roomCode)return;try{const x=await api('/api/state');state=x.state;render()}catch(e){if(!silent)showMessage(e.message)}}
async function startGame(){try{const x=await api('/api/start');state=x.state;render()}catch(e){$('lobbyGameMsg').textContent=e.message}}
function premiumClass(r,c){if(r===7&&c===7)return 'center';if(state.board[r][c])return 'occupied';if(window.premiums?.TW?.includes(`${r},${c}`))return 'tw';if(window.premiums?.DW?.includes(`${r},${c}`))return 'dw';if(window.premiums?.TL?.includes(`${r},${c}`))return 'tl';if(window.premiums?.DL?.includes(`${r},${c}`))return 'dl';return ''}
function render(){if(!state)return;
 $('code').textContent=state.code;$('bag').textContent=state.bag_count;$('turnName').textContent=state.current_name;
 $('timer').textContent=state.status==='playing'?`${String(Math.floor(state.turn_seconds/60)).padStart(2,'0')}:${String(state.turn_seconds%60).padStart(2,'0')}`:'05:00';
 $('startBtn').classList.toggle('hidden',!(state.host_id===playerId&&state.status==='waiting'&&state.players.length>=2));
 $('lobbyGameMsg').textContent=state.status==='waiting'?`Очікуємо гравців: ${state.players.length}/4. Організатор може почати гру, коли зберуться всі.`:state.status==='finished'?`Гру завершено. Переможець: ${state.winner||'—'}`:'';
 $('players').innerHTML=state.players.map((p,i)=>`<div class="player ${state.status==='playing'&&i===state.current?'active':''}">${esc(p.name)} · ${p.score} очок · ${p.rack_count} літер</div>`).join('');
 const board=$('board');board.innerHTML='';
 for(let r=0;r<15;r++)for(let c=0;c<15;c++){const key=`${r},${c}`,v=state.board[r][c],cell=document.createElement('div');cell.className='cell '+premiumClass(r,c);
 if(v){cell.classList.add('occupied');cell.textContent=v.letter}
 else{cell.textContent=(r===7&&c===7)?'★':premiumLabel(r,c);cell.onclick=()=>placeAt(r,c)}
 if(pending[key]){cell.classList.add('pending');cell.textContent=pending[key].letter;cell.onclick=()=>tapPending(key)}
 board.appendChild(cell)}
 const used=new Set(Object.values(pending).map(p=>p.rack_index));
 $('rack').innerHTML=state.my_rack.map((l,i)=>({l,i})).filter(x=>!used.has(x.i)).map(x=>`<div class="letter ${selectedRackIndex===x.i?'sel':''}" onclick="selectTile(${x.i})">${x.l}<small>${window.points?.[x.l]||0}</small></div>`).join('');
 $('history').innerHTML=state.history.length?state.history.slice().reverse().map(x=>`<div>${esc(x)}</div>`).join(''):'Поки ходів немає.';
 if(state.status==='playing')$('message').textContent=state.is_my_turn?'Твій хід. Вибери літеру та клітинку.':'Зараз ходить суперник.';
 else if(state.status==='waiting')$('message').textContent='Кімната очікує початку гри.';
 else $('message').textContent='Гру завершено.';
}
function tapPending(key){const now=Date.now();if(lastTap[key]&&now-lastTap[key]<450){delete pending[key];lastTap[key]=0;render();showMessage('Літеру повернуто на підставку.')}else{lastTap[key]=now;showMessage('Натисни ще раз, щоб повернути літеру.')}}
function esc(s){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
function premiumLabel(r,c){if(r===7&&c===7)return '★';if(window.premiums?.TW?.includes(`${r},${c}`))return '3С';if(window.premiums?.DW?.includes(`${r},${c}`))return '2С';if(window.premiums?.TL?.includes(`${r},${c}`))return '3Л';if(window.premiums?.DL?.includes(`${r},${c}`))return '2Л';return ''}
function selectTile(i){if(!state.is_my_turn)return;selectedRackIndex=i;render()}
function placeAt(r,c){if(!state.is_my_turn||selectedRackIndex===null||state.board[r][c]||pending[`${r},${c}`])return;pending[`${r},${c}`]={letter:state.my_rack[selectedRackIndex],r,c,rack_index:selectedRackIndex};selectedRackIndex=null;render()}
function clearMove(){pending={};selectedRackIndex=null;render();showMessage('Викладені літери повернуто на підставку.')}
async function submitMove(){const placements=Object.values(pending);if(!placements.length){showMessage('Спочатку розмісти літери на полі.');return}
 try{const x=await api('/api/move',{placements});pending={};selectedRackIndex=null;state=x.state;render();showMessage(x.message+' · +'+x.points+' очок')}catch(e){showMessage(e.message)}}
async function passTurn(){try{const x=await api('/api/pass');pending={};selectedRackIndex=null;state=x.state;render()}catch(e){showMessage(e.message)}}
async function copyInvite(){const link=location.origin+'/?room='+roomCode;const value='Приєднуйся до Українського Ерудита! Код: '+roomCode+' '+link;try{await navigator.clipboard.writeText(value);showMessage('Посилання та код скопійовано.')}catch(e){showMessage('Код кімнати: '+roomCode+' · Посилання: '+link)}}
fetch('/api/config').then(r=>r.json()).then(x=>{window.points=x.points;window.premiums=x.premiums;const q=new URLSearchParams(location.search).get('room');if(q)$('joinCode').value=q});
</script></body></html>"""

def make_room(name, player_id):
    code = "".join(random.choices(string.digits, k=5))
    while code in ROOMS:
        code = "".join(random.choices(string.digits, k=5))
    room = {"code":code,"board":[[None for _ in range(15)] for _ in range(15)],"bag":new_bag(),
            "players":[{"id":player_id,"name":name[:18],"score":0,"rack":[]}],"current":0,
            "status":"waiting","history":[],"last_activity":time.time(),"passes":0,
            "host_id":player_id,"turn_started":time.time()}
    refill_rack(room, room["players"][0])
    ROOMS[code] = room
    return room

@app.get("/")
def index():
    return render_template_string(PAGE)

@app.get("/health")
def health():
    return jsonify(status="ok")

@app.get("/api/config")
def config():
    return jsonify(points=LETTER_POINTS,premiums={k:[f"{r},{c}" for r,c in v] for k,v in PREMIUM.items()})

@app.post("/api/create")
def create():
    data=request.get_json(silent=True) or {}
    player_id=str(data.get("player_id",""))[:80]
    name=str(data.get("name","Гравець 1")).strip()[:18] or "Гравець 1"
    if not player_id:return jsonify(ok=False,error="Не вдалося визначити гравця."),400
    with ROOM_LOCK:
        room=make_room(name,player_id)
        return jsonify(ok=True,code=room["code"],state=room_state(room,player_id))

@app.post("/api/join")
def join():
    data=request.get_json(silent=True) or {}
    code=str(data.get("join_code","")).strip()
    player_id=str(data.get("player_id",""))[:80]
    name=str(data.get("name","Гравець")).strip()[:18] or "Гравець"
    with ROOM_LOCK:
        room=ROOMS.get(code)
        if not room:return jsonify(ok=False,error="Кімнату з таким кодом не знайдено."),404
        if room["status"]!="waiting":return jsonify(ok=False,error="Гра вже почалася. Доєднатися можна до початку партії."),400
        if get_player(room,player_id):return jsonify(ok=True,code=code,state=room_state(room,player_id))
        if len(room["players"])>=4:return jsonify(ok=False,error="У кімнаті вже максимальна кількість — 4 гравці."),400
        player={"id":player_id,"name":name,"score":0,"rack":[]}
        room["players"].append(player);refill_rack(room,player)
        room["last_activity"]=time.time();room["history"].append(f"{name} приєднався до кімнати.")
        return jsonify(ok=True,code=code,state=room_state(room,player_id))

@app.post("/api/start")
def start():
    data=request.get_json(silent=True) or {}
    code,player_id=str(data.get("code","")),str(data.get("player_id",""))
    with ROOM_LOCK:
        room=ROOMS.get(code)
        if not room:return jsonify(ok=False,error="Кімнату не знайдено."),404
        if room["host_id"]!=player_id:return jsonify(ok=False,error="Почати гру може лише організатор кімнати."),403
        if len(room["players"])<2:return jsonify(ok=False,error="Потрібно щонайменше 2 гравці."),400
        if room["status"]!="waiting":return jsonify(ok=False,error="Гра вже почалася."),400
        room["status"]="playing";room["turn_started"]=time.time();room["history"].append("Гру розпочато!")
        return jsonify(ok=True,state=room_state(room,player_id))

@app.post("/api/state")
def state():
    data=request.get_json(silent=True) or {}
    code,player_id=str(data.get("code","")),str(data.get("player_id",""))
    with ROOM_LOCK:
        room=ROOMS.get(code)
        if not room or not get_player(room,player_id):return jsonify(ok=False,error="Кімнату не знайдено. Створи нову гру або приєднайся ще раз."),404
        room["last_activity"]=time.time()
        return jsonify(ok=True,state=room_state(room,player_id))

@app.post("/api/move")
def move():
    data=request.get_json(silent=True) or {}
    code,player_id=str(data.get("code","")),str(data.get("player_id",""))
    placements=data.get("placements",[])
    with ROOM_LOCK:
        room=ROOMS.get(code)
        if not room:return jsonify(ok=False,error="Кімнату не знайдено."),404
        check_timer(room)
        player=get_player(room,player_id)
        if not player:return jsonify(ok=False,error="Ти не є учасником цієї кімнати."),403
        if room["status"]!="playing" or room["players"][room["current"]]["id"]!=player_id:
            return jsonify(ok=False,error="Зараз не твій хід або час уже вичерпано."),400
        if not isinstance(placements,list) or len(placements)>7:return jsonify(ok=False,error="За один хід можна викласти не більше семи літер."),400
        clean=[];rack_copy=player["rack"][:]
        try:
            for p in placements:
                letter=str(p["letter"]).upper();idx=rack_copy.index(letter);rack_copy.pop(idx)
                clean.append({"r":int(p["r"]),"c":int(p["c"]),"letter":letter})
        except (ValueError,KeyError,TypeError):
            return jsonify(ok=False,error="Літери на полі не збігаються з твоєю підставкою."),400
        valid,message,points=validate_and_score(room,clean)
        if not valid:return jsonify(ok=False,error=message),400
        for p in clean:room["board"][p["r"]][p["c"]]={"letter":p["letter"],"points":LETTER_POINTS[p["letter"]]}
        player["rack"]=rack_copy;player["score"]+=points;refill_rack(room,player)
        room["history"].append(f"{player['name']}: {message} (+{points})");room["passes"]=0
        room["current"]=(room["current"]+1)%len(room["players"]);room["turn_started"]=time.time()
        room["last_activity"]=time.time()
        if not room["bag"] and all(not p["rack"] for p in room["players"]):
            room["status"]="finished";room["winner"]=max(room["players"],key=lambda p:p["score"])["name"]
        return jsonify(ok=True,state=room_state(room,player_id),message=message,points=points)

@app.post("/api/pass")
def pass_turn():
    data=request.get_json(silent=True) or {}
    code,player_id=str(data.get("code","")),str(data.get("player_id",""))
    with ROOM_LOCK:
        room=ROOMS.get(code)
        if not room:return jsonify(ok=False,error="Кімнату не знайдено."),404
        check_timer(room)
        if room["status"]!="playing" or room["players"][room["current"]]["id"]!=player_id:
            return jsonify(ok=False,error="Зараз не твій хід."),400
        player=get_player(room,player_id);room["history"].append(f"{player['name']} пропустив хід.")
        room["passes"]+=1;room["current"]=(room["current"]+1)%len(room["players"])
        room["turn_started"]=time.time();room["last_activity"]=time.time()
        if room["passes"]>=len(room["players"])*2:
            room["status"]="finished";room["winner"]=max(room["players"],key=lambda p:p["score"])["name"]
        return jsonify(ok=True,state=room_state(room,player_id))

def cleanup_rooms():
    while True:
        time.sleep(600)
        cutoff=time.time()-24*60*60
        with ROOM_LOCK:
            for code in list(ROOMS):
                if ROOMS[code]["last_activity"]<cutoff:del ROOMS[code]

threading.Thread(target=cleanup_rooms,daemon=True).start()

if __name__=="__main__":
    app.run(host="0.0.0.0",port=PORT,debug=False)
