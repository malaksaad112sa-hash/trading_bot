"""Persistent paper-only execution engine. No authenticated exchange or order API."""
import json, os, time
from datetime import datetime, timezone
from .config import SETTINGS
from .adaptive_strategy import evaluate

STATE_PATH=os.getenv("TRADENURO_STATE_PATH","tradenuro_paper_state.json")
FEE_RATE=0.001

def load_state():
    if os.path.exists(STATE_PATH):
        with open(STATE_PATH,encoding="utf-8") as f:
            return json.load(f)
    return {"cash":SETTINGS.starting_cash_usdt,"position":None,
            "day":datetime.now(timezone.utc).date().isoformat(),
            "day_start_equity":SETTINGS.starting_cash_usdt,"locked":False,
            "trades":0,"realized_pnl":0.0,"last_candle_time":None}

def save_state(state):
    temp=STATE_PATH+".tmp"
    with open(temp,"w",encoding="utf-8") as f:
        json.dump(state,f,indent=2)
    os.replace(temp,STATE_PATH)

def equity(state,price):
    p=state["position"]
    return state["cash"]+(p["qty"]*price if p else 0.0)

def process_candle(state,candles):
    """Process one newly closed candle; stop is checked before target conservatively."""
    last=candles[-1]
    if state.get("last_candle_time")==last[0]:
        return {"event":"DUPLICATE_CANDLE_IGNORED"}
    state["last_candle_time"]=last[0]
    price,low,high=last[4],last[3],last[2]
    day=datetime.fromtimestamp(last[0]/1000,tz=timezone.utc).date().isoformat()
    if day!=state["day"]:
        state["day"]=day
        state["day_start_equity"]=equity(state,price)
        state["locked"]=False
    if equity(state,price)<=state["day_start_equity"]*(1-SETTINGS.max_daily_loss):
        state["locked"]=True
    p=state["position"]
    if p:
        exit_price=None
        reason=None
        if low<=p["stop"]:
            exit_price=p["stop"]; reason="stop_loss"
        elif high>=p["target"]:
            exit_price=p["target"]; reason="take_profit"
        else:
            decision=evaluate(candles)
            if decision["action"]=="EXIT":
                exit_price=price; reason=decision["reason"]
        if exit_price is not None:
            gross=(exit_price-p["entry"])*p["qty"]
            fee=exit_price*p["qty"]*FEE_RATE
            state["cash"]+=exit_price*p["qty"]-fee
            state["realized_pnl"]+=gross-fee-p["entry"]*p["qty"]*FEE_RATE
            state["position"]=None
            return {"event":"EXIT","reason":reason,"price":exit_price,"net_pnl":gross-fee-p["entry"]*p["qty"]*FEE_RATE}
    if state["position"] is None and not state["locked"]:
        decision=evaluate(candles)
        if decision["action"]=="BUY":
            entry=price
            stop=entry-2*decision["atr"]
            risk_cash=state["cash"]*SETTINGS.risk_per_trade
            qty_by_risk=risk_cash/(entry-stop)
            qty_by_cap=(state["cash"]*SETTINGS.max_position_fraction)/entry
            qty=min(qty_by_risk,qty_by_cap)
            cost=qty*entry*(1+FEE_RATE)
            if qty>0 and cost<=state["cash"]:
                state["cash"]-=cost
                state["position"]={"entry":entry,"qty":qty,"stop":stop,
                                   "target":entry+2*(entry-stop),
                                   "opened_at":last[0]}
                state["trades"]+=1
                return {"event":"BUY","price":entry,"qty":qty,"stop":stop,
                        "target":entry+2*(entry-stop)}
    return {"event":"LOCKED" if state["locked"] else "HOLD"}

def run_once():
    from .market_data import fetch_candles
    candles=fetch_candles()
    state=load_state()
    event=process_candle(state,candles)
    save_state(state)
    print(json.dumps({"event":event,"cash":round(state["cash"],4),
                      "equity":round(equity(state,candles[-1][4]),4),
                      "realized_pnl":round(state["realized_pnl"],4),
                      "trades":state["trades"],"daily_lock":state["locked"]}))
    return event

if __name__=="__main__":
    SETTINGS.validate()
    print("TradeNuro adaptive PAPER engine. Live orders are not implemented.")
    while True:
        try:
            run_once()
        except Exception as exc:
            print(f"SAFE ERROR: {exc}")
        time.sleep(60)
