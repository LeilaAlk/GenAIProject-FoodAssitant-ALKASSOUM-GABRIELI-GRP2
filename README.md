# Food Assistant

Assistant de cuisine anti-gaspi construit par niveaux, chacun mesuré sur **le même protocole de test** :

| Niveau | Ce que c'est | Code |
|---|---|---|
| 0 · LLM seul | prompt soigné, ni documents ni outils (la référence à battre) | `pipeline.py::_level0` |
| 1 · RAG | chunking, embeddings, recherche dense, **citations**, **abstention** déterministe | `pipeline.py::_level1`, `retrieval.py` |
| 2 · Agent outillé | 6 outils (schémas JSON), boucle bornée, **confirmation** des actions, règles métier en code | `agent.py`, `tools.py` |
| 3 · Extension | recherche **hybride BM25 + dense (RRF)**, mesurée contre le niveau 2 | `retrieval.py` (`mode="hybrid"`) |

Sources du corpus : **Wikibooks Cookbook** (recettes) + **Open Food Facts** (fiches produits) + table de prix créée par nous (`data/ingredients.csv`).
lien de notre vidéo: youtube.com/watch?v=w2boq12Kc-c&feature=youtu.be
## Démarrage rapide (30 s, hors-ligne, sans clé)
```bash
pip install -r requirements.txt
python -m pytest -q                 # 30 tests : règles métier, garde-fous, abstention, client LLM, parseur Wikibooks
python eval.py --mock               # vérifie la plomberie (LLM factice : scores sans valeur)
streamlit run app.py
```
Le dépôt contient un **corpus de démonstration** (`data/seed/`, 28 recettes écrites pour le test + 14 fiches indicatives). **Pour le rendu, construisez le vrai corpus (étape 2).**

## Conformité à l'énoncé
| Exigence | Où |
|---|---|
| 4 niveaux disponibles dans l'interface **et** dans `eval.py` | `app.py` (sélecteur), `eval.py --levels` |
| Même protocole de test | `tests.jsonl` + `eval.py` |
| Découpage et embeddings justifiés | ablation `eval.py` (MiniLM multilingue vs n-grammes × whole/section/window × dense/bm25/hybrid) |
| Réponse qui cite ses sources, abstention | `_level1` (porte `should_abstain` + citations vérifiées par code) |
| ≥ 3 outils JSON dont 1 qui agit, boucle bornée, erreurs renvoyées au modèle | `tools.py` (6 outils), `agent.py` |
| Outils classés par effet, confirmation, règles métier **par du code** | `Tool.effect`, `Agent._loop`, règle allergènes dans `generate_shopping_list` |
| ≥ 1 composant sans framework | boucle d'agent + validateur de schéma, aucun framework |
| Traces JSONL (étapes, outils, arguments, tokens, durée) | `tracing.py` → `results/latest/traces.jsonl`, `traces/app_traces.jsonl` |
| ≥ 40 cas (20/5/10/5) | `scripts/generate_tests.py` (20/6/10/6, s'arrête en erreur si un minimum n'est pas atteint) |
| Recall@k, MRR, exactitude, abstention, succès tâches, **pass^3**, tokens, latence | `eval.py` |
| Aucune clé dans le dépôt, `.env.example`, `requirements.txt` | oui (`.env` dans `.gitignore`) |
| Une commande reproduit le tableau | `python eval.py` |

## Réglages du modèle (`.env`)
`gpt-6-luna` est un modèle à raisonnement. Le client (`foodassistant/llm.py`) s'adapte seul s'il refuse `max_tokens`, `temperature` ou `reasoning_effort`, **retient** l'adaptation pour les appels suivants (la latence mesurée n'est pas faussée), réessaie sur 429/5xx avec attente progressive, et relance avec un budget doublé si une réponse revient vide parce que le raisonnement a consommé tout le budget.
- `LLM_REASONING_EFFORT=low` : coût et latence réduits ; gardez la même valeur pour tous les niveaux (le cache en tient compte).
- `AGENT_MAX_TOKENS=40000` : budget d'une requête agent (les tokens de raisonnement comptent ; 12 000 coupait les tâches multi-étapes).
- `LLM_PRICE_IN_PER_M=0.10`, `LLM_PRICE_OUT_PER_M=0.50` : prix gpt-6-luna en $ par million de tokens → colonne « Coût/req ($) ».

## Protocole de test
- **doc** (20) : réponse dans les documents → exactitude par règles (mots/chiffres attendus, insensible aux accents ; un nombre attendu doit apparaître seul, « 2 » ne valide pas « 250 »), source gold citée, fidélité (toutes les sources citées font partie des documents récupérés), Recall@5/MRR.
- **absent** (6) : l'abstention est attendue (marqueur `[[ABSTENTION]]` ou formules « je ne sais pas… »).
- **task** (10) : **état final vérifié par du code** (liste écrite ou non, contenu, exclusions, allergènes, coût recalculé, outils appelés). Le cas 4 refuse la confirmation : rien ne doit être écrit. **pass^3** : 3 essais, les 3 doivent réussir.
- **ambiguous** (6) : question de précision ou refus, et aucune action exécutée.

## Limites assumées 
- Exactitude par règles (pas de juge LLM calibré) : robuste mais stricte sur la formulation.
- Prix indicatifs (table maison) ; les prix OFF ne sont pas fiables.
- La règle allergènes ne voit que les ingrédients reconnus par `data/ingredients.csv` : un ingrédient non résolu (ex. « pâte feuilletée ») n'est pas contrôlé. D'où l'importance de compléter les alias listés dans `corpus_report.md`.
- `.cache/` n'est pas versionné : sans lui, `python eval.py` rappelle l'API (clé nécessaire). Pour un rejeu à l'identique sans clé, on peut joindre `.cache/llm/` à l'archive.
- Le scraping Wikibooks (`build_corpus.py`) dépend de la structure des pages : vérifiez `corpus_report.md`.
- Niveaux 2-3 : la qualité dépend fortement du modèle (JSON, suivi des consignes).
