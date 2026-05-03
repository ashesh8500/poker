from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request, Depends
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from typing import Dict, List, Optional
from pydantic import BaseModel
import uuid
import asyncio
import random
import json
from enum import Enum
from datetime import datetime
try:
    from mesh import MeshNode
except Exception:
    MeshNode = None  # type: ignore

from .models import get_db, PlayerDB, GameSession, HandHistory, SessionPlayers
from .models import get_db, PlayerDB, GameSession, HandHistory, SessionPlayers

# Poker card definitions
class Suit(str, Enum):
    CLUBS = "♣"
    DIAMONDS = "♦"
    HEARTS = "♥"
    SPADES = "♠"

class Rank(str, Enum):
    TWO = "2"
    THREE = "3"
    FOUR = "4"
    FIVE = "5"
    SIX = "6"
    SEVEN = "7"
    EIGHT = "8"
    NINE = "9"
    TEN = "10"
    JACK = "J"
    QUEEN = "Q"
    KING = "K"
    ACE = "A"

class Card(BaseModel):
    suit: Suit
    rank: Rank

    def __str__(self):
        return f"{self.rank}{self.suit}"

    @property
    def value(self) -> int:
        """Numerical value for hand evaluation (2-14, Ace high)"""
        values = {
            Rank.TWO: 2, Rank.THREE: 3, Rank.FOUR: 4, Rank.FIVE: 5,
            Rank.SIX: 6, Rank.SEVEN: 7, Rank.EIGHT: 8, Rank.NINE: 9,
            Rank.TEN: 10, Rank.JACK: 11, Rank.QUEEN: 12, Rank.KING: 13,
            Rank.ACE: 14
        }
        return values[self.rank]

class Deck:
    def __init__(self):
        self.cards: List[Card] = []
        self.reset()

    def reset(self):
        """Create a fresh deck of 52 cards"""
        self.cards = []
        for suit in Suit:
            for rank in Rank:
                self.cards.append(Card(suit=suit, rank=rank))
        random.shuffle(self.cards)

    def deal(self, count: int = 1) -> List[Card]:
        """Deal cards from the deck"""
        if len(self.cards) < count:
            raise ValueError("Not enough cards in deck")
        dealt = self.cards[:count]
        self.cards = self.cards[count:]
        return dealt

    def burn(self):
        """Burn a card (remove from top of deck)"""
        if self.cards:
            self.cards.pop(0)

# Poker hand evaluation
class HandRank(str, Enum):
    HIGH_CARD = "High Card"
    PAIR = "Pair"
    TWO_PAIR = "Two Pair"
    THREE_OF_A_KIND = "Three of a Kind"
    STRAIGHT = "Straight"
    FLUSH = "Flush"
    FULL_HOUSE = "Full House"
    FOUR_OF_A_KIND = "Four of a Kind"
    STRAIGHT_FLUSH = "Straight Flush"
    ROYAL_FLUSH = "Royal Flush"

class HandEvaluation:
    def __init__(self, rank: HandRank, value: int, kickers: List[int]):
        self.rank = rank
        self.value = value  # Primary ranking value
        self.kickers = kickers  # Tiebreaker values

    def __lt__(self, other):
        if self.value != other.value:
            return self.value < other.value
        # Compare kickers for tiebreaking
        for i, kicker in enumerate(self.kickers):
            if i >= len(other.kickers):
                return False
            if kicker != other.kickers[i]:
                return kicker < other.kickers[i]
        return False

def evaluate_hand(hole_cards: List[Card], community_cards: List[Card]) -> HandEvaluation:
    """Evaluate the best 5-card poker hand from 7 available cards"""
    all_cards = hole_cards + community_cards
    if len(all_cards) < 5:
        # Not enough cards for evaluation
        return HandEvaluation(HandRank.HIGH_CARD, 0, [])

    # Get all possible 5-card combinations
    from itertools import combinations
    best_hand = HandEvaluation(HandRank.HIGH_CARD, 0, [])

    for combo in combinations(all_cards, 5):
        hand_eval = _evaluate_5card_hand(list(combo))
        if hand_eval > best_hand:
            best_hand = hand_eval

    return best_hand

def _evaluate_5card_hand(cards: List[Card]) -> HandEvaluation:
    """Evaluate a 5-card poker hand"""
    if len(cards) != 5:
        raise ValueError("Must evaluate exactly 5 cards")

    # Sort cards by value (Ace high)
    sorted_cards = sorted(cards, key=lambda c: c.value, reverse=True)
    values = [c.value for c in sorted_cards]
    suits = [c.suit for c in sorted_cards]

    # Check for flush
    is_flush = len(set(suits)) == 1

    # Check for straight
    unique_values = list(dict.fromkeys(values))  # Remove duplicates
    is_straight = False
    straight_high = 0

    # Check for normal straight
    if len(unique_values) >= 5:
        for i in range(len(unique_values) - 4):
            if unique_values[i] - unique_values[i + 4] == 4:
                is_straight = True
                straight_high = unique_values[i]
                break

    # Check for wheel straight (A-2-3-4-5)
    if not is_straight and set([14, 2, 3, 4, 5]).issubset(set(values)):
        is_straight = True
        straight_high = 5

    # Royal/Straight Flush
    if is_flush and is_straight:
        if straight_high == 14:  # A-K-Q-J-10
            return HandEvaluation(HandRank.ROYAL_FLUSH, 10, [])
        else:
            return HandEvaluation(HandRank.STRAIGHT_FLUSH, 9, [straight_high])

    # Four of a Kind
    value_counts = {}
    for v in values:
        value_counts[v] = value_counts.get(v, 0) + 1

    for value, count in value_counts.items():
        if count == 4:
            kickers = [v for v in values if v != value]
            return HandEvaluation(HandRank.FOUR_OF_A_KIND, 8, [value] + kickers)

    # Full House
    three_kind = None
    pair = None
    for value, count in value_counts.items():
        if count == 3:
            three_kind = value
        elif count == 2:
            pair = value

    if three_kind is not None and pair is not None:
        return HandEvaluation(HandRank.FULL_HOUSE, 7, [three_kind, pair])

    # Flush
    if is_flush:
        return HandEvaluation(HandRank.FLUSH, 6, values)

    # Straight
    if is_straight:
        return HandEvaluation(HandRank.STRAIGHT, 5, [straight_high])

    # Three of a Kind
    if three_kind is not None:
        kickers = [v for v in values if v != three_kind]
        return HandEvaluation(HandRank.THREE_OF_A_KIND, 4, [three_kind] + kickers)

    # Two Pair
    pairs = [v for v, c in value_counts.items() if c == 2]
    if len(pairs) >= 2:
        pairs.sort(reverse=True)
        kicker = [v for v in values if v not in pairs][0]
        return HandEvaluation(HandRank.TWO_PAIR, 3, pairs + [kicker])

    # Pair
    if len(pairs) == 1:
        pair_value = pairs[0]
        kickers = [v for v in values if v != pair_value]
        return HandEvaluation(HandRank.PAIR, 2, [pair_value] + kickers)

    # High Card
    return HandEvaluation(HandRank.HIGH_CARD, 1, values)

def _resolve_showdown():
    """Automatically determine the winner(s) and award the pot"""
    active_players = [p for p in state.players if not p.folded and p.in_hand and not p.eliminated]

    if len(active_players) == 1:
        # Only one player left
        winner = active_players[0]
        winnings = state.pot
        winner.stack += winnings
        winner.wins += 1
        winner.total_winnings += winnings
        state.pot = 0
        _start_new_hand_internal()
        return

    # Evaluate hands for all active players
    player_hands = []
    for player in active_players:
        if player.hole_cards:
            hand_eval = evaluate_hand(player.hole_cards, state.community_cards)
            player_hands.append((player, hand_eval))

    if not player_hands:
        # No valid hands, restart
        _start_new_hand_internal()
        return

    # Sort by hand strength (best first)
    player_hands.sort(key=lambda x: x[1], reverse=True)

    # Find winners (players with the best hand)
    best_hand = player_hands[0][1]
    winners = [p for p, h in player_hands if h.value == best_hand.value and h.kickers == best_hand.kickers]

    # Award pot to winners
    if winners:
        pot_per_winner = state.pot // len(winners)
        remainder = state.pot % len(winners)

        for i, winner in enumerate(winners):
            share = pot_per_winner + (1 if i < remainder else 0)
            winner.stack += share
            winner.wins += 1
            winner.total_winnings += share

        state.pot = 0

    # Reset for next hand
    for p in state.players:
        p.bet = 0
        p.folded = False

    state.current_bet = 0
    state.waiting_showdown = False

    # Start new hand after a brief delay
    asyncio.create_task(_delayed_new_hand())

async def _delayed_new_hand():
    """Start a new hand after a short delay to show results"""
    await asyncio.sleep(3)  # 3 second delay
    _start_new_hand_internal()

app = FastAPI(title="Local Poker Table (Decentralized Mesh Prototype)")

templates = Jinja2Templates(directory="app/templates")

# In-memory game state
class Player(BaseModel):
    model_config = {"arbitrary_types_allowed": True}

    id: str
    name: str
    stack: int
    bet: int = 0
    folded: bool = False
    seat: int = 0
    in_hand: bool = True
    eliminated: bool = False
    need_to_act: bool = False
    hole_cards: List[Card] = []
    hands_played: int = 0
    wins: int = 0
    total_winnings: int = 0

def player_from_db(db_player: PlayerDB) -> Player:
    return Player(
        id=str(db_player.id),
        name=str(db_player.name),
        stack=int(db_player.stack),
        hands_played=int(db_player.hands_played),
        wins=int(db_player.wins),
        total_winnings=int(db_player.total_winnings),
        bet=0,
        folded=False,
        seat=0,
        in_hand=True,
        eliminated=(db_player.stack <= 0),
        need_to_act=False,
        hole_cards=[]
    )

def update_db_player(db, state_player: Player):
    db_player = db.query(PlayerDB).filter(PlayerDB.id == state_player.id).first()
    if db_player:
        db_player.stack = state_player.stack
        db_player.hands_played = state_player.hands_played
        db_player.wins = state_player.wins
        db_player.total_winnings = state_player.total_winnings
        db_player.updated_at = datetime.utcnow()
        db.commit()

class Settings(BaseModel):
    table_name: str = "Poker Table"
    currency: str = "$"
    small_blind: int = 5
    big_blind: int = 10
    min_increment: int = 5
    allow_renames: bool = True

class TableState(BaseModel):
    model_config = {"arbitrary_types_allowed": True}

    players: List[Player] = []
    pot: int = 0
    current_bet: int = 0
    settings: Settings = Settings()
    dealer_seat: int = -1
    current_seat: int = -1
    last_raiser_seat: Optional[int] = None
    waiting_showdown: bool = False
    hand_number: int = 0
    street: str = "preflop"
    community_cards: List[Card] = []
    deck: Optional[Deck] = None
    messages: List[dict] = []

state = TableState(players=[], pot=0, current_bet=0)
current_session_id: Optional[str] = None

_mesh_node = None
_mesh_started = False

def load_initial_state(db):
    global current_session_id, state
    active_session = db.query(GameSession).filter(GameSession.active == True).first()
    if active_session:
        current_session_id = active_session.id
        session_players = db.query(SessionPlayers).filter(SessionPlayers.session_id == current_session_id).all()
        player_ids = [sp.player_id for sp in session_players]
        db_players = db.query(PlayerDB).filter(PlayerDB.id.in_(player_ids)).all()
        state.players = [player_from_db(p) for p in db_players]
        state.pot = active_session.pot or 0
        state.hand_number = active_session.hand_number or 0
        state.dealer_seat = active_session.dealer_seat or 0
        state.settings.small_blind = active_session.small_blind
        state.settings.big_blind = active_session.big_blind
        state.settings.min_increment = active_session.min_increment
    else:
        new_session = GameSession(session_name="Poker Session")
        db.add(new_session)
        db.commit()
        db.refresh(new_session)
        current_session_id = new_session.id
        state.settings = Settings(table_name="Poker Table")

def save_state(db):
    global current_session_id
    if not current_session_id:
        return
    session = db.query(GameSession).filter(GameSession.id == current_session_id).first()
    if session:
        session.pot = state.pot
        session.hand_number = state.hand_number
        session.dealer_seat = state.dealer_seat
        session.small_blind = state.settings.small_blind
        session.big_blind = state.settings.big_blind
        session.min_increment = state.settings.min_increment
        session.active = True

    for p in state.players:
        update_db_player(db, p)

    # Add new players to session if needed
    for p in state.players:
        existing = db.query(SessionPlayers).filter(SessionPlayers.session_id == current_session_id, SessionPlayers.player_id == p.id).first()
        if not existing:
            sp = SessionPlayers(session_id=current_session_id, player_id=p.id)
            db.add(sp)

    db.commit()

def save_hand_history(db, hand_number: int):
    if not current_session_id:
        return
    for p in state.players:
        if p.in_hand:
            hand_entry = HandHistory(
                session_id=current_session_id,
                player_id=p.id,
                hand_number=hand_number,
                seat=p.seat,
                bet=p.bet,
                folded=p.folded,
                winnings=0,  # Update for winners
                hole_cards=json.dumps([str(c) for c in p.hole_cards]) if p.hole_cards else None
            )
            db.add(hand_entry)
    db.commit()


def serialize_state() -> dict:
    # Create a copy without the deck for serialization
    state_dict = state.model_dump()
    state_dict.pop('deck', None)  # Remove deck as it's server-side only
    # Limit messages to last 50 for serialization
    state_dict['messages'] = state_dict['messages'][-50:]
    return state_dict


def _load_state_from_snapshot(snapshot: dict):
    try:
        players = [Player(**p) for p in snapshot.get("players", [])]
        state.players = players
        state.pot = snapshot.get("pot", state.pot)
        state.current_bet = snapshot.get("current_bet", state.current_bet)
        state.dealer_seat = snapshot.get("dealer_seat", state.dealer_seat)
        state.current_seat = snapshot.get("current_seat", state.current_seat)
        state.hand_number = snapshot.get("hand_number", state.hand_number)
        state.street = snapshot.get("street", state.street)
    except Exception:
        pass


def apply_remote_action(action: dict):
    atype = action.get("action")
    if atype == "join" and action.get("player"):
        p = action["player"]
        if not any(x.id == p["id"] for x in state.players):
            state.players.append(Player(**p))
    elif atype == "player_action":
        inner = action.get("data", {})
        _apply_player_action(inner)
    elif atype == "state_snapshot" and action.get("state"):
        incoming = action["state"]
        if len(incoming.get("players", [])) > len(state.players):
            _load_state_from_snapshot(incoming)
    elif atype == "chat":
        data = action.get("data", {})
        pid = data.get("playerId")
        message = str(data.get("message", "")).strip()[:200]
        if pid and message:
            p = next((x for x in state.players if x.id == pid), None)
            if p:
                message = message.replace('<', '<').replace('>', '>')
                chat_msg = {
                    "timestamp": datetime.now().isoformat(),
                    "player_name": p.name,
                    "message": message
                }
                state.messages.append(chat_msg)
    asyncio.create_task(broadcast_state())


async def _ensure_mesh_started():
    global _mesh_node, _mesh_started
    if _mesh_started or MeshNode is None:
        return
    _mesh_node = MeshNode(
        apply_action=apply_remote_action,
        get_full_state=serialize_state,
        on_state_received=lambda snap: apply_remote_action({"action": "state_snapshot", "state": snap.get("snapshot", {})}),
        transport_mode="loopback",
    )
    await _mesh_node.start()
    _mesh_started = True


@app.on_event("startup")
async def _startup_event():
    await _ensure_mesh_started()
    db = next(get_db())
    load_initial_state(db)
    db.close()


@app.get("/fingerprint")
async def get_fingerprint():
    if _mesh_node:
        return {"fingerprint": _mesh_node.fingerprint}
    return {"fingerprint": None}

# Connection registries
player_sockets: Dict[str, WebSocket] = {}
admin_sockets: List[WebSocket] = []

async def broadcast_state():
    payload = {"type": "state", "state": serialize_state()}
    dead = []
    for pid, ws in list(player_sockets.items()):
        try:
            await ws.send_json(payload)
        except Exception:
            dead.append(pid)
    for pid in dead:
        player_sockets.pop(pid, None)

    dead_admins = []
    for ws in list(admin_sockets):
        try:
            await ws.send_json(payload)
        except Exception:
            dead_admins.append(ws)
    for ws in dead_admins:
        try:
            admin_sockets.remove(ws)
        except ValueError:
            pass

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    # Serve the new mobile-first player UI
    return templates.TemplateResponse("player.html", {"request": request})

@app.get("/admin", response_class=HTMLResponse)
async def admin(request: Request):
    # Serve the new admin dashboard
    return templates.TemplateResponse("admin_dashboard.html", {"request": request})

def _active_players():
    return [p for p in state.players if not p.folded and p.in_hand and not p.eliminated]

def _player_by_seat(seat: int) -> Optional[Player]:
    for p in state.players:
        if p.seat == seat:
            return p
    return None

def _next_seat(start_seat: int) -> Optional[int]:
    seats = sorted(set(p.seat for p in state.players if p.in_hand and not p.eliminated))
    if not seats:
        return None
    # Find next higher seat, wrap around
    after = [s for s in seats if s > start_seat]
    return (after[0] if after else seats[0])

def _advance_turn():
    if state.waiting_showdown:
        return
    next_seat = _next_seat(state.current_seat)
    # Skip folded players
    while next_seat is not None:
        p = _player_by_seat(next_seat)
        if p and not p.folded and p.in_hand and not p.eliminated and (p.stack >= 0):
            state.current_seat = next_seat
            return
        next_seat = _next_seat(next_seat)

def _first_active_after_dealer() -> Optional[int]:
    start = state.dealer_seat
    return _next_seat(start)

def _start_betting_round(street: str, starting_seat: Optional[int]):
    state.street = street
    state.current_bet = 0
    state.last_raiser_seat = None
    state.waiting_showdown = False

    # Reveal community cards based on street
    if state.deck:
        if street == "flop" and len(state.community_cards) >= 3:
            pass  # Flop already dealt
        elif street == "turn" and len(state.community_cards) == 3:
            state.deck.burn()
            state.community_cards.extend(state.deck.deal(1))  # Add turn
        elif street == "river" and len(state.community_cards) == 4:
            state.deck.burn()
            state.community_cards.extend(state.deck.deal(1))  # Add river

    # Reset per-player bets and need_to_act flags
    for p in state.players:
        if p.in_hand and not p.folded and not p.eliminated:
            p.bet = 0
            p.need_to_act = True
        else:
            p.need_to_act = False
    if starting_seat is not None:
        state.current_seat = starting_seat


def _start_new_hand_internal():
    # advance dealer
    seats = sorted(set(p.seat for p in state.players if not p.eliminated))
    if not seats:
        state.dealer_seat = -1
        return
    if state.dealer_seat == -1:
        state.dealer_seat = seats[0]
    else:
        state.dealer_seat = _next_seat(state.dealer_seat) or seats[0]

    # reset per-hand
    state.pot = 0
    state.current_bet = 0
    state.last_raiser_seat = None
    state.waiting_showdown = False
    state.hand_number += 1
    state.community_cards = []
    state.deck = Deck()  # Create fresh shuffled deck

    for p in state.players:
        p.bet = 0
        p.folded = False
        p.in_hand = (p.stack > 0 and not p.eliminated)
        p.hole_cards = []  # Clear hole cards
        if p.stack <= 0:
            p.in_hand = False
            p.eliminated = True
        if p.in_hand:
            p.hands_played += 1

    # Deal hole cards to active players
    actives = [p for p in state.players if p.in_hand]
    if len(actives) < 2:
        return

    # Deal first card to each player
    for p in actives:
        p.hole_cards = state.deck.deal(2)

    # Burn card and deal flop (will be revealed after preflop)
    state.deck.burn()
    state.community_cards = state.deck.deal(3)  # Flop

    # post blinds if at least 2 players in hand
    sb_seat = _next_seat(state.dealer_seat)
    bb_seat = _next_seat(sb_seat) if sb_seat is not None else None
    sbp = _player_by_seat(sb_seat) if sb_seat is not None else None
    bbp = _player_by_seat(bb_seat) if bb_seat is not None else None
    if sbp:
        sb = min(state.settings.small_blind, sbp.stack)
        sbp.stack -= sb
        sbp.bet += sb
        state.pot += sb
    if bbp:
        bb = min(state.settings.big_blind, bbp.stack)
        bbp.stack -= bb
        bbp.bet += bb
        state.pot += bb
        state.current_bet = max(state.current_bet, bbp.bet)
        state.last_raiser_seat = bbp.seat
    # first to act is next after big blind
    first_to_act = _next_seat(bbp.seat if bbp else state.dealer_seat)
    # Initialize betting round as preflop
    _start_betting_round("preflop", first_to_act)


def _apply_player_action(msg: dict):
    """Apply a player betting action (check/call/bet/fold) without websocket.

    Used by mesh gossip to replicate remote actions. Logic mirrors the code
    inside the ws_player handler. Does not broadcast state; caller handles it.
    """
    action = msg.get("action")
    if action not in ("check", "call", "bet", "fold"):
        return
    pid = msg.get("playerId")
    if not pid:
        return
    p = next((x for x in state.players if x.id == pid), None)
    if not p or p.folded or not p.in_hand or p.eliminated:
        return
    if p.seat != state.current_seat or state.waiting_showdown:
        return
    if action == "check":
        if max(0, state.current_bet - p.bet) == 0:
            p.need_to_act = False
        else:
            return
    elif action == "call":
        to_call = max(0, state.current_bet - p.bet)
        pay = min(to_call, p.stack)
        p.stack -= pay
        p.bet += pay
        state.pot += pay
        p.need_to_act = False
    elif action == "bet":
        raw_amount = int(msg.get("amount", 0))
        inc = max(state.settings.min_increment, 1)
        amount = 0
        if raw_amount > 0:
            amount = ((raw_amount + inc - 1) // inc) * inc
        to_call = max(0, state.current_bet - p.bet)
        total = to_call + amount
        if total <= 0:
            return
        pay = min(total, p.stack)
        p.stack -= pay
        p.bet += pay
        state.pot += pay
        if p.bet > state.current_bet:
            state.current_bet = p.bet
            state.last_raiser_seat = p.seat
            for op in state.players:
                if op is not p and op.in_hand and not op.folded and not op.eliminated:
                    op.need_to_act = True
        p.need_to_act = False
    elif action == "fold":
        p.folded = True
        p.need_to_act = False

    actives = _active_players()
    if len(actives) == 1:
        winner = actives[0]
        winnings = state.pot
        winner.stack += winnings
        winner.wins += 1
        winner.total_winnings += winnings
        state.pot = 0
        _start_new_hand_internal()
    else:
        if all((ap.need_to_act is False) for ap in actives):
            if state.street in ("preflop", "flop", "turn"):
                next_street_order = {"preflop": "flop", "flop": "turn", "turn": "river"}
                next_street = next_street_order[state.street]
                starting_seat = _first_active_after_dealer()
                _start_betting_round(next_street, starting_seat)
            else:
                # River complete - determine winner automatically
                _resolve_showdown()
        _advance_turn()

@app.websocket("/ws")
async def ws_player(websocket: WebSocket):
    await websocket.accept()
    player_id: Optional[str] = None
    try:
        await websocket.send_json({"type": "state", "state": serialize_state()})
        while True:
            msg = await websocket.receive_json()
            action = msg.get("action")

            # Reconnect (optional optimization)
            if msg.get("type") == "reconnect":
                pid = msg.get("playerId")
                player = next((x for x in state.players if x.id == pid), None)
                if player:
                    player_id = pid
                    player_sockets[pid] = websocket
                    await websocket.send_json({
                        "type": "joined",
                        "player": player.model_dump(),
                        "state": serialize_state()
                    })
                else:
                    await websocket.send_json({"type": "error", "message": "Rejoin failed, please join again."})
                continue

            if action == "join":
                name = str(msg.get("name", "")).strip()[:24]
                cash = int(msg.get("cash", 0))
                if not name or cash < 0:
                    await websocket.send_json({"type": "error", "message": "Invalid name or cash"})
                    continue
                # Prevent duplicate names
                if any(p.name.lower() == name.lower() for p in state.players):
                    await websocket.send_json({"type": "error", "message": "Name already taken"})
                    continue
                player_id = str(uuid.uuid4())
                next_seat = (max([pl.seat for pl in state.players], default=-1) + 1)
                p = Player(id=player_id, name=name, stack=cash, seat=next_seat, in_hand=False)
                state.players.append(p)
                if state.dealer_seat == -1:
                    state.dealer_seat = p.seat
                player_sockets[player_id] = websocket
                await websocket.send_json({
                    "type": "joined",
                    "player": p.model_dump(),
                    "state": serialize_state()
                })
                await broadcast_state()
                # Persist
                db = next(get_db())
                save_state(db)
                db.close()
                if _mesh_node:
                    await _mesh_node.broadcast_action({
                        "action": "join",
                        "player": p.model_dump(),
                    })

            elif action == "chat":
                pid = msg.get("playerId")
                message = str(msg.get("message", "")).strip()[:200]
                if not pid or not message:
                    await websocket.send_json({"type": "error", "message": "Invalid chat message"})
                    continue
                p = next((x for x in state.players if x.id == pid), None)
                if not p:
                    continue
                # Sanitize message (basic)
                message = message.replace('<', '<').replace('>', '>')
                chat_msg = {
                    "timestamp": datetime.now().isoformat(),
                    "player_name": p.name,
                    "message": message
                }
                state.messages.append(chat_msg)
                # Broadcast chat update
                chat_payload = {"type": "chat", "message": chat_msg}
                dead = []
                for ws_id, ws in list(player_sockets.items()):
                    try:
                        await ws.send_json(chat_payload)
                    except Exception:
                        dead.append(ws_id)
                for ws in list(admin_sockets):
                    try:
                        await ws.send_json(chat_payload)
                    except Exception:
                        pass
                for d in dead:
                    player_sockets.pop(d, None)
                if _mesh_node:
                    await _mesh_node.broadcast_action({
                        "action": "chat",
                        "data": {
                            "playerId": pid,
                            "message": message
                        }
                    })

            elif action in ("check", "call", "bet", "fold"):
                pid = msg.get("playerId")
                if not pid:
                    continue
                p = next((x for x in state.players if x.id == pid), None)
                if not p or p.folded or not p.in_hand or p.eliminated:
                    continue
                # Enforce turn
                if p.seat != state.current_seat or state.waiting_showdown:
                    continue
                if action == "check":
                    # Allow check if there is nothing to call
                    if max(0, state.current_bet - p.bet) == 0:
                        p.need_to_act = False
                    else:
                        continue
                elif action == "call":
                    to_call = max(0, state.current_bet - p.bet)
                    pay = min(to_call, p.stack)
                    p.stack -= pay
                    p.bet += pay
                    state.pot += pay
                    p.need_to_act = False
                elif action == "bet":
                    raw_amount = int(msg.get("amount", 0))
                    inc = max(state.settings.min_increment, 1)
                    # Round up to the next increment if positive
                    amount = 0
                    if raw_amount > 0:
                        amount = ((raw_amount + inc - 1) // inc) * inc
                    to_call = max(0, state.current_bet - p.bet)
                    total = to_call + amount
                    if total <= 0:
                        # Nothing to do
                        continue
                    pay = min(total, p.stack)
                    p.stack -= pay
                    p.bet += pay
                    state.pot += pay
                    # Update current bet only if player's new bet exceeds it (i.e., a valid raise or all-in raise)
                    if p.bet > state.current_bet:
                        state.current_bet = p.bet
                        state.last_raiser_seat = p.seat
                        # Others now need to act
                        for op in state.players:
                            if op is not p and op.in_hand and not op.folded and not op.eliminated:
                                op.need_to_act = True
                    p.need_to_act = False
                elif action == "fold":
                    p.folded = True
                    p.need_to_act = False
                
                # Evaluate end-of-hand or advance
                actives = _active_players()
                if len(actives) == 1:
                    winner = actives[0]
                    winner.stack += state.pot
                    state.pot = 0
                    _start_new_hand_internal()
                else:
                    # If no one needs to act, the betting round is complete
                    if all((ap.need_to_act is False) for ap in actives):
                        if state.street in ("preflop", "flop", "turn"):
                            # Advance to next street
                            next_street_order = {"preflop": "flop", "flop": "turn", "turn": "river"}
                            next_street = next_street_order[state.street]
                            # Postflop betting starts left of dealer
                            starting_seat = _first_active_after_dealer()
                            _start_betting_round(next_street, starting_seat)
                        else:
                            # River complete; now waiting for showdown
                            state.waiting_showdown = True
                    _advance_turn()
                await broadcast_state()
                if _mesh_node and pid:
                    await _mesh_node.broadcast_action({
                        "action": "player_action",
                        "data": {
                            "action": action,
                            "playerId": pid,
                            "amount": msg.get("amount"),
                        },
                    })

    except WebSocketDisconnect:
        pass
    finally:
        if player_id:
            player_sockets.pop(player_id, None)

@app.websocket("/admin/ws")
async def ws_admin(websocket: WebSocket):
    await websocket.accept()
    admin_sockets.append(websocket)
    try:
    await websocket.send_json({"type": "state", "state": serialize_state()})
        while True:
            msg = await websocket.receive_json()
            action = msg.get("action")
            if action == "reset":
                state.players = []
                state.pot = 0
                state.current_bet = 0
                state.dealer_seat = -1
                state.current_seat = -1
                state.last_raiser_seat = None
                state.waiting_showdown = False
                state.hand_number = 0
                await broadcast_state()
                if _mesh_node:
                    await _mesh_node.broadcast_action({"action": "state_snapshot", "state": serialize_state()})
            elif action == "new_hand":
                _start_new_hand_internal()
                await broadcast_state()
                if _mesh_node:
                    await _mesh_node.broadcast_action({"action": "state_snapshot", "state": serialize_state()})
            elif action == "force_next_street":
                # Admin can force advance if needed
                if state.street in ("preflop", "flop", "turn"):
                    next_street_order = {"preflop": "flop", "flop": "turn", "turn": "river"}
                    starting_seat = _first_active_after_dealer()
                    _start_betting_round(next_street_order[state.street], starting_seat)
                    await broadcast_state()
                    if _mesh_node:
                        await _mesh_node.broadcast_action({"action": "state_snapshot", "state": serialize_state()})
            elif action == "adjust_stack":
                pid = msg.get("playerId")
                delta = int(msg.get("delta", 0))
                p = next((x for x in state.players if x.id == pid), None)
                if p:
                    p.stack = max(0, p.stack + delta)
                    await broadcast_state()
                    if _mesh_node:
                        await _mesh_node.broadcast_action({"action": "state_snapshot", "state": serialize_state()})
            elif action == "kick":
                pid = msg.get("playerId")
                state.players = [x for x in state.players if x.id != pid]
                try:
                    ws = player_sockets.pop(pid, None)
                    if ws:
                        await ws.close()
                except Exception:
                    pass
                await broadcast_state()
                if _mesh_node:
                    await _mesh_node.broadcast_action({"action": "state_snapshot", "state": serialize_state()})
            elif action == "award":
                names: List[str] = msg.get("winners", [])
                shares = msg.get("shares")
                winners = [p for p in state.players if p.name in names and not p.folded]
                if winners and state.pot > 0:
                    if shares and len(shares) == len(winners):
                        total_share = sum(shares)
                        for p, sh in zip(winners, shares):
                            p.stack += int(state.pot * (sh / total_share))
                    else:
                        per = state.pot // len(winners)
                        rem = state.pot % len(winners)
                        for i, p in enumerate(winners):
                            p.stack += per + (1 if i < rem else 0)
                    state.pot = 0
                    for p in state.players:
                        p.bet = 0
                        p.folded = False
                    state.current_bet = 0
                    state.waiting_showdown = False
                    _start_new_hand_internal()
                    await broadcast_state()
                    if _mesh_node:
                        await _mesh_node.broadcast_action({"action": "state_snapshot", "state": serialize_state()})
            elif action == "chat":
                message = str(msg.get("message", "")).strip()[:200]
                if not message:
                    continue
                chat_msg = {
                    "timestamp": datetime.now().isoformat(),
                    "player_name": "Admin",
                    "message": message
                }
                state.messages.append(chat_msg)
                payload = {"type": "chat", "message": chat_msg}
                stale_players: List[str] = []
                for pid, player_ws in list(player_sockets.items()):
                    try:
                        await player_ws.send_json(payload)
                    except Exception:
                        stale_players.append(pid)
                for pid in stale_players:
                    player_sockets.pop(pid, None)
                stale_admins: List[WebSocket] = []
                for admin_ws in list(admin_sockets):
                    try:
                        await admin_ws.send_json(payload)
                    except Exception:
                        stale_admins.append(admin_ws)
                for admin_ws in stale_admins:
                    try:
                        admin_sockets.remove(admin_ws)
                    except ValueError:
                        pass
            elif action == "update_settings":
                s = msg.get("settings", {})
                if isinstance(s, dict):
                    state.settings.table_name = str(s.get("table_name", state.settings.table_name))[:40]
                    cur = str(s.get("currency", state.settings.currency)).strip()
                    state.settings.currency = cur[:3] if cur else state.settings.currency
                    for key in ["small_blind", "big_blind", "min_increment"]:
                        if key in s:
                            try:
                                val = int(s[key])
                                setattr(state.settings, key, max(1, val))
                            except Exception:
                                pass
                    if "allow_renames" in s:
                        state.settings.allow_renames = bool(s["allow_renames"])
                    await broadcast_state()
                    if _mesh_node:
                        await _mesh_node.broadcast_action({"action": "state_snapshot", "state": serialize_state()})
            elif action == "add_player":
                name = str(msg.get("name", "")).strip()[:24]
                cash = int(msg.get("cash", 0))
                if name and cash >= 0 and not any(p.name.lower() == name.lower() for p in state.players):
                    pid = str(uuid.uuid4())
                    next_seat = (max([pl.seat for pl in state.players], default=-1) + 1)
                    p = Player(id=pid, name=name, stack=cash, seat=next_seat, in_hand=False)
                    state.players.append(p)
                    await broadcast_state()
                    if _mesh_node:
                        await _mesh_node.broadcast_action({"action": "state_snapshot", "state": serialize_state()})
            elif action == "rename_player":
                pid = msg.get("playerId")
                new_name = str(msg.get("name", "")).strip()[:24]
                if state.settings.allow_renames and new_name and not any(p.name.lower() == new_name.lower() for p in state.players):
                    p = next((x for x in state.players if x.id == pid), None)
                    if p:
                        p.name = new_name
                        await broadcast_state()
                        if _mesh_node:
                            await _mesh_node.broadcast_action({"action": "state_snapshot", "state": serialize_state()})
            elif action == "set_stack":
                pid = msg.get("playerId")
                stack = int(msg.get("stack", -1))
                p = next((x for x in state.players if x.id == pid), None)
                if p and stack >= 0:
                    p.stack = stack
                    await broadcast_state()
                    if _mesh_node:
                        await _mesh_node.broadcast_action({"action": "state_snapshot", "state": serialize_state()})
            elif action == "set_pot":
                pot = int(msg.get("pot", -1))
                if pot >= 0:
                    state.pot = pot
                    await broadcast_state()
                    if _mesh_node:
                        await _mesh_node.broadcast_action({"action": "state_snapshot", "state": serialize_state()})
            elif action == "change_seat":
                player_id = msg.get("playerId")
                new_seat = int(msg.get("seat", -1))
                if player_id and new_seat >= 0:
                    player = next((p for p in state.players if p.id == player_id), None)
                    if player:
                        # Check if seat is occupied
                        occupant = next((p for p in state.players if p.seat == new_seat and p.id != player_id), None)
                        if occupant:
                            # Swap seats
                            occupant.seat = player.seat
                        player.seat = new_seat
                        await broadcast_state()
                        if _mesh_node:
                            await _mesh_node.broadcast_action({"action": "state_snapshot", "state": serialize_state()})
            elif action == "reorder_seats":
                # Reassign seats based on provided order
                seat_assignments = msg.get("seats", [])
                if seat_assignments:
                    for assignment in seat_assignments:
                        player_id = assignment.get("playerId")
                        new_seat = assignment.get("seat")
                        player = next((p for p in state.players if p.id == player_id), None)
                        if player and new_seat is not None:
                            player.seat = new_seat
                    await broadcast_state()
                    if _mesh_node:
                        await _mesh_node.broadcast_action({"action": "state_snapshot", "state": serialize_state()})
    except WebSocketDisconnect:
        pass
    finally:
        try:
            admin_sockets.remove(websocket)
        except ValueError:
            pass

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
