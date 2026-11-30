"""Interface Streamlit : choix du niveau 0-3, sources citées, coûts, trace complète, confirmation des actions.
Lancer :  streamlit run app.py
"""
import html
import json
import time
from pathlib import Path

import streamlit as st

from foodassistant import config
from foodassistant.pipeline import FoodAssistant
from foodassistant.tracing import Trace

st.set_page_config(page_title="Food Assistant", page_icon="🍳", layout="wide")

SUGGESTIONS = [
    ("🥕", "Ingrédients d'une recette", "Quels sont les ingrédients de la recette « Bouillon de légumes » ?"),
    ("🍣", "Plat absent", "Donne-moi la recette des sushis."),
    ("🛒", "Liste de courses", "Je veux cuisiner « Bortsch » pour 6 personnes. J'ai déjà viande de bœuf et os à moelle. Prépare ma liste de courses."),
    ("♻️", "Anti-gaspi", "Il me reste des pommes de terre, des oignons et du fromage râpé. Que puis-je cuisiner ?"),
    ("💶", "Calcul de coût", "Combien coûtent 500 ml de lait et 6 oeufs ?"),
]
FLOATING = ["🍅", "🥕", "🧅", "🥔", "🧀", "🥚", "🍋", "🌿", "🍞", "🫑", "🍄", "🥦", "🍎", "🧄"]

# ------------------------------------------------------------------ style
float_spans = "".join(
    f'<span style="left:{(k * 7.3) % 100:.1f}%;animation-duration:{14 + (k * 5) % 11}s;animation-delay:-{(k * 3.7) % 14:.1f}s;'
    f'font-size:{22 + (k * 7) % 18}px">{e}</span>' for k, e in enumerate(FLOATING))

st.markdown(f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Nunito:wght@400;600;800&display=swap');
html, body, [class*="css"], .stMarkdown, .stChatMessage, button, input, textarea {{ font-family: 'Nunito', sans-serif; }}
.stApp {{ background: radial-gradient(circle at 10% 0%, #fff4e6 0%, #fffaf3 45%, #f4fbf1 100%); }}

/* légumes qui flottent en arrière-plan */
.fa-float {{ position: fixed; inset: 0; pointer-events: none; z-index: 0; overflow: hidden; }}
.fa-float span {{ position: absolute; bottom: -60px; opacity: .16; animation: fa-rise linear infinite; }}
@keyframes fa-rise {{ 0% {{ transform: translateY(0) rotate(0deg); }} 100% {{ transform: translateY(-115vh) rotate(360deg); }} }}
[data-testid="stMain"] .block-container {{ position: relative; z-index: 1; }}

/* bandeau d'accueil */
.fa-hero {{ border-radius: 22px; padding: 22px 28px; color: #fff; margin-bottom: 14px;
  background: #ff7a59; box-shadow: 0 10px 30px rgba(255, 122, 89, .30); display: flex; align-items: center; gap: 22px; }}
.fa-pot {{ font-size: 58px; position: relative; animation: fa-bounce 2.4s ease-in-out infinite; }}
.fa-pot .steam {{ position: absolute; top: -18px; font-size: 22px; opacity: 0; animation: fa-steam 2.6s ease-in infinite; }}
.fa-pot .s1 {{ left: 8px; }} .fa-pot .s2 {{ left: 26px; animation-delay: .9s; }} .fa-pot .s3 {{ left: 44px; animation-delay: 1.7s; }}
@keyframes fa-bounce {{ 0%,100% {{ transform: translateY(0) rotate(-3deg); }} 50% {{ transform: translateY(-6px) rotate(3deg); }} }}
@keyframes fa-steam {{ 0% {{ transform: translateY(0) scale(.6); opacity: 0; }} 30% {{ opacity: .9; }} 100% {{ transform: translateY(-34px) scale(1.3); opacity: 0; }} }}
.fa-hero h1 {{ font-size: 2.1rem; font-weight: 800; margin: 0; color: #fff; padding: 0; }}
.fa-hero p {{ margin: 4px 0 0; opacity: .95; font-size: 1.05rem; }}
.fa-level {{ margin-left: auto; background: rgba(255,255,255,.2); border: 1px solid rgba(255,255,255,.5); border-radius: 999px;
  padding: 8px 16px; font-weight: 700; white-space: nowrap; backdrop-filter: blur(4px); }}

/* boutons de suggestion */
div[class*="st-key-sugg"] button {{ border-radius: 999px; border: 1.5px solid #f3c79b; background: #fff; transition: all .2s ease; }}
div[class*="st-key-sugg"] button:hover {{ transform: translateY(-3px); border-color: #e8590c; box-shadow: 0 6px 14px rgba(232,89,12,.18); }}

/* messages */
[data-testid="stChatMessage"] {{ background: rgba(255,255,255,.85); border-radius: 18px; border: 1px solid #f6e3cf;
  box-shadow: 0 4px 14px rgba(0,0,0,.04); animation: fa-in .45s ease-out; }}
@keyframes fa-in {{ from {{ opacity: 0; transform: translateY(10px); }} to {{ opacity: 1; transform: none; }} }}

/* pastilles : sources et métriques */
.fa-chip {{ display: inline-block; margin: 3px 6px 3px 0; padding: 3px 12px; border-radius: 999px; font-size: .85rem;
  background: #fff4e6; border: 1px solid #ffd8a8; color: #a14400 !important; text-decoration: none !important; }}
.fa-chip:hover {{ background: #ffe8cc; }}
.fa-stats {{ display: flex; flex-wrap: wrap; gap: 8px; margin: 10px 0 4px; }}
.fa-stat {{ background: #f8f9fa; border: 1px solid #e9ecef; border-radius: 12px; padding: 6px 12px; font-size: .85rem; }}
.fa-stat b {{ font-size: 1rem; }}
.fa-tag {{ display: inline-block; font-size: .78rem; font-weight: 700; padding: 2px 10px; border-radius: 999px; margin-bottom: 6px; }}
.fa-abst {{ background: #fff3bf; border-left: 5px solid #f59f00; padding: 10px 14px; border-radius: 10px; margin-top: 8px; }}

/* trace en frise */
.fa-step {{ display: flex; gap: 10px; align-items: flex-start; padding: 6px 0 6px 14px; border-left: 3px solid #ffd8a8; margin-left: 10px; position: relative; }}
.fa-step::before {{ content: ""; position: absolute; left: -7px; top: 12px; width: 11px; height: 11px; border-radius: 50%; background: #e8590c; }}
.fa-step .ic {{ font-size: 1.1rem; }} .fa-step small {{ color: #868e96; }}

/* action à confirmer */
.fa-confirm {{ border: 2px solid #e8590c; border-radius: 18px; padding: 16px 20px; background: #fffaf5; animation: fa-pulse 1.8s infinite; margin-bottom: 10px; }}
@keyframes fa-pulse {{ 0% {{ box-shadow: 0 0 0 0 rgba(232,89,12,.45); }} 70% {{ box-shadow: 0 0 0 14px rgba(232,89,12,0); }} 100% {{ box-shadow: 0 0 0 0 rgba(232,89,12,0); }} }}
.fa-cart {{ display: inline-block; animation: fa-cart 1.6s ease-in-out infinite; }}
@keyframes fa-cart {{ 0%,100% {{ transform: translateX(0); }} 50% {{ transform: translateX(8px); }} }}

/* chargement : la poêle qui grésille */
.fa-cooking {{ display: flex; align-items: center; gap: 14px; padding: 14px 18px; border-radius: 16px; background: #fff; border: 1px dashed #f3c79b; }}
.fa-cooking .pan {{ font-size: 40px; animation: fa-toss 1s ease-in-out infinite; transform-origin: 70% 70%; }}
@keyframes fa-toss {{ 0%,100% {{ transform: rotate(0deg); }} 30% {{ transform: rotate(-18deg) translateY(-4px); }} 60% {{ transform: rotate(8deg); }} }}
.fa-dots span {{ animation: fa-blink 1.2s infinite; font-weight: 800; }} .fa-dots span:nth-child(2) {{ animation-delay: .2s; }} .fa-dots span:nth-child(3) {{ animation-delay: .4s; }}
@keyframes fa-blink {{ 0%,100% {{ opacity: .2; }} 50% {{ opacity: 1; }} }}

section[data-testid="stSidebar"] {{ background: linear-gradient(180deg, #fff4e6, #f4fbf1); }}
</style>
<div class="fa-float">{float_spans}</div>
""", unsafe_allow_html=True)


@st.cache_resource(show_spinner="Chargement du corpus et des index…")
def load():
    return FoodAssistant()


fa = load()
S = st.session_state
S.setdefault("history", [])
S.setdefault("pending", None)
S.setdefault("out_dir", str(config.OUTPUTS_DIR / f"session_{int(time.time())}"))

# ------------------------------------------------------------------ barre latérale
with st.sidebar:
    st.markdown("## 🍳 Food Assistant")
    level = st.radio("Niveau", [0, 1, 2, 3], index=2, format_func=lambda l: f"{l} · {config.LEVEL_NAMES[l]}",
                     help="Chaque niveau reste disponible : on compare leurs réponses, leurs coûts et leurs échecs.")
    st.markdown("#### 🧺 Ma cuisine")
    pantry = st.text_input("Garde-manger", "", placeholder="ex. oeufs, farine, lait")
    allergies = st.multiselect("Allergies", ["gluten", "lait", "oeufs", "poisson", "moutarde", "fruits à coque"])
    st.divider()
    st.caption(f"🤖 LLM : `{fa.llm.name}`  \n🧭 Embeddings : `{fa.embedder.name}`  \n📖 Corpus : `{fa.kb.corpus_dir.name}` "
               f"({len(fa.kb.recipes)} recettes, {len(fa.kb.foods)} fiches)")
    if st.button("🧽 Nouvelle conversation", width="stretch"):
        S.history, S.pending = [], None
        S.out_dir = str(config.OUTPUTS_DIR / f"session_{int(time.time())}")
        st.rerun()

# ------------------------------------------------------------------ bandeau
st.markdown(f"""
<div class="fa-hero">
  <div class="fa-pot">🍲<span class="steam s1">💨</span><span class="steam s2">💨</span><span class="steam s3">💨</span></div>
  <div><h1>Food Assistant</h1><p>Le chef anti-gaspi qui lit les recettes, agit avec ses outils… et se mesure.</p></div>
  <div class="fa-level">Niveau {level} · {config.LEVEL_NAMES[level]}</div>
</div>""", unsafe_allow_html=True)


def make_env():
    return fa.new_env(S.out_dir, [p.strip() for p in pantry.split(",") if p.strip()], allergies, level)


def source_url(doc_id: str):
    kind, _, i = doc_id.partition(":")
    d = (fa.kb.recipes if kind == "recipe" else fa.kb.foods).get(i, {})
    return d.get("url"), d.get("title") or d.get("name") or doc_id


TRACE_ICONS = {"llm": "🧠", "tool": "🔧", "retrieval": "🔎", "confirmation_requested": "✋", "confirmation": "🟢", "final": "✅"}


def step_line(e: dict) -> str:
    t = e.get("type")
    if t == "llm":
        return (f"Appel au modèle n°{e.get('step')} <small>· {e.get('tokens_in', 0)} + {e.get('tokens_out', 0)} tokens · "
                f"{e.get('duration_ms', 0)} ms{' · cache' if e.get('cached') else ''}</small>")
    if t == "tool":
        args = html.escape(json.dumps(e.get("args", {}), ensure_ascii=False))[:160]
        return f"Outil <b>{html.escape(str(e.get('tool')))}</b> {'✔️' if e.get('ok') else '❌'} <small>· {args} · {e.get('duration_ms', 0)} ms</small>"
    if t == "retrieval":
        return (f"Recherche <b>{e.get('mode')}</b> <small>· {len(e.get('docs', []))} documents"
                f"{' · abstention décidée par le code' if e.get('abstain') else ''}</small>")
    if t == "confirmation_requested":
        return f"Confirmation demandée pour <b>{html.escape(str(e.get('tool')))}</b>"
    if t == "confirmation":
        return f"Réponse de l'utilisateur : <b>{'acceptée' if e.get('approved') else 'refusée'}</b>"
    if t == "final":
        return "Réponse finale"
    return html.escape(str(t))


TAG_COLORS = {0: "#e7f5ff;color:#1864ab", 1: "#ebfbee;color:#2b8a3e", 2: "#fff4e6;color:#d9480f", 3: "#f3f0ff;color:#5f3dc4"}


def show(ans, container):
    with container:
        st.markdown(f'<span class="fa-tag" style="background:{TAG_COLORS[ans.level]}">Niveau {ans.level} · '
                    f'{config.LEVEL_NAMES[ans.level]}</span>', unsafe_allow_html=True)
        text = ans.text.replace("[[ABSTENTION]]", "").replace("[[CLARIFICATION]]", "❓").replace("[[REFUS]]", "🙅").strip()
        st.markdown(text or ans.text)
        if ans.abstained:
            st.markdown('<div class="fa-abst">🤷 <b>Abstention</b> : les documents ne contiennent pas la réponse, '
                        "l'assistant préfère ne rien inventer.</div>", unsafe_allow_html=True)
        if ans.citations:
            chips = []
            for c in ans.citations:
                url, title = source_url(c)
                label = f"📄 {html.escape(title)}"
                chips.append(f'<a class="fa-chip" href="{html.escape(url)}" target="_blank">{label}</a>' if url
                             else f'<span class="fa-chip">{label}</span>')
            st.markdown("<b>Sources</b><br>" + "".join(chips), unsafe_allow_html=True)
        cost = ""
        if fa.s.price_in_per_m or fa.s.price_out_per_m:
            usd = (ans.tokens_in * fa.s.price_in_per_m + ans.tokens_out * fa.s.price_out_per_m) / 1e6
            cost = f'<div class="fa-stat">💶 Coût <b>{usd:.5f} $</b></div>'
        st.markdown(f"""<div class="fa-stats">
            <div class="fa-stat">🔢 Tokens <b>{ans.tokens_in + ans.tokens_out}</b></div>
            <div class="fa-stat">⏱️ Latence <b>{ans.latency_s:.1f} s</b></div>
            <div class="fa-stat">🧠 Étapes LLM <b>{ans.steps}</b></div>
            <div class="fa-stat">🔧 Outils <b>{len(ans.tools_called)}</b></div>{cost}</div>""", unsafe_allow_html=True)
        with st.expander(f"🧭 Trace de l'exécution ({len(ans.trace)} étapes)"):
            st.markdown("".join(f'<div class="fa-step"><span class="ic">{TRACE_ICONS.get(e.get("type"), "•")}</span><span>{step_line(e)}</span></div>'
                                for e in ans.trace), unsafe_allow_html=True)
            st.caption("JSONL brut (aussi enregistré dans traces/app_traces.jsonl)")
            st.code("\n".join(json.dumps(e, ensure_ascii=False, default=str) for e in ans.trace), language="json")


def cooking(placeholder, label="Le chef réfléchit"):
    placeholder.markdown(f'<div class="fa-cooking"><span class="pan">🍳</span><span>{label}'
                         '<span class="fa-dots"><span>.</span><span>.</span><span>.</span></span></span></div>', unsafe_allow_html=True)


def save_trace(ans):
    Path(config.TRACES_DIR).mkdir(exist_ok=True)
    with open(config.TRACES_DIR / "app_traces.jsonl", "a", encoding="utf-8") as f:
        for e in ans.trace:
            f.write(json.dumps(e, ensure_ascii=False, default=str) + "\n")


# ------------------------------------------------------------------ suggestions (accueil)
clicked = None
if not S.history and not S.pending:
    st.markdown("##### 👩‍🍳 Essayez par exemple")
    cols = st.columns(len(SUGGESTIONS))
    for k, (icon, label, question) in enumerate(SUGGESTIONS):
        if cols[k].button(f"{icon} {label}", key=f"sugg{k}", width="stretch", help=question):
            clicked = question

# ------------------------------------------------------------------ historique
for h in S.history:
    with st.chat_message(h["role"], avatar="🧑‍🍳" if h["role"] == "user" else "🍲"):
        if h["role"] == "user":
            st.markdown(h["text"])
        else:
            show(h["ans"], st.container())

# ------------------------------------------------------------------ action en attente de confirmation
if S.pending:
    p = S.pending
    with st.chat_message("assistant", avatar="🛒"):
        prev = p["ans"].pending["preview"]
        st.markdown(f"""<div class="fa-confirm">
          <h4 style="margin:0 0 6px"><span class="fa-cart">🛒</span> Action à confirmer : <code>{html.escape(p['ans'].pending['tool'])}</code></h4>
          <div>Elle n'est <b>pas</b> exécutée tant que vous n'avez pas validé.</div>
          <div style="margin-top:8px">🍽️ <b>{html.escape(', '.join(prev['recipes']))}</b> · 👥 <b>{prev['servings']} personnes</b> ·
          💶 estimation <b>{prev['total_estimate_eur']} €</b></div></div>""", unsafe_allow_html=True)
        st.dataframe([{"Article": i["name"], "Quantité": f"{i['quantity']:g} {i['unit']}", "Coût estimé (€)": i["est_cost_eur"]}
                      for i in prev["items"]], width="stretch", hide_index=True)
        if prev.get("already_have_skipped"):
            st.caption("✅ Déjà en stock (non listé) : " + ", ".join(prev["already_have_skipped"]))
        c1, c2 = st.columns(2)
        ok = c1.button("✅ Confirmer l'envoi", type="primary", width="stretch")
        no = c2.button("❌ Annuler", width="stretch")
        if ok or no:
            tr = Trace(p["level"], "(reprise après confirmation)")
            ph = st.empty()
            cooking(ph, "Envoi de la liste" if ok else "Annulation")
            try:
                ans = fa.resume(p["level"], p["ans"].state, ok, p["env"], tr)
            except Exception as e:      # l'action a déjà été exécutée (ou refusée) : on ne la repropose pas
                S.pending = None
                ph.empty()
                st.error(f"Appel au modèle impossible après la confirmation : {e}. "
                         f"{'La liste a bien été envoyée (voir ' + S.out_dir + ').' if ok else 'Rien n’a été envoyé.'}")
                st.stop()
            ph.empty()
            save_trace(ans)
            S.pending = None
            if ans.status == "pending_confirmation":
                S.pending = {"ans": ans, "env": p["env"], "level": p["level"]}
            S.history.append({"role": "assistant", "level": p["level"], "ans": ans})
            S.toast = ("🛒 Liste de courses envoyée !", True) if ok else ("❌ Action annulée : rien n'a été envoyé.", False)
            st.rerun()

if S.get("toast"):
    msg, celebrate = S.pop("toast")
    st.toast(msg)
    if celebrate:
        st.balloons()

# ------------------------------------------------------------------ saisie
q = st.chat_input("Ex. : Il me reste des pommes de terre et du fromage râpé, que cuisiner ?", disabled=S.pending is not None) or clicked
if q:
    S.history.append({"role": "user", "text": q})
    with st.chat_message("user", avatar="🧑‍🍳"):
        st.markdown(q)
    env = make_env()
    ph = st.empty()
    cooking(ph, {0: "Le chef réfléchit de mémoire", 1: "Le chef feuillette ses recettes", 2: "Le chef sort ses ustensiles",
                 3: "Le chef fouille partout"}[level])
    try:
        ans = fa.ask(level, q, env, confirm=None)     # confirm=None → l'agent s'arrête et demande validation
    except Exception as e:                        # clé / modèle / réseau : message lisible plutôt qu'une pile Python
        S.history.pop()
        ph.empty()
        st.error(f"Appel au modèle impossible : {e}")
        st.stop()
    ph.empty()
    save_trace(ans)
    if ans.status == "pending_confirmation":
        S.pending = {"ans": ans, "env": env, "level": level}
    S.history.append({"role": "assistant", "level": level, "ans": ans})
    st.rerun()
