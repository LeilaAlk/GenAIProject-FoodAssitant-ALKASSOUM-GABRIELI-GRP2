# Résultats — corpus `corpus`, embedder `st-paraphrase-multilingual-MiniLM-L12-v2`, LLM `gpt-6-luna`

## Niveaux 0 à 3 (même protocole de test)

| Niveau | Recall@5 | MRR | Exactitude | Citation OK | Fidélité | Abstention | Fausse abst. | Clarif./refus | Succès tâches | pass^3 | Tokens/req | Latence (s) | Coût/req ($) | Erreurs |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 0 · LLM seul | — | — | 10 % | — | — | 0 % | 35 % | 100 % | — | — | 241 | 2.10 | 0.00007 | 0 |
| 1 · RAG | 85 % | 0.85 | 75 % | 80 % | 80 % | 100 % | 20 % | 33 % | — | — | 513 | 0.90 | 0.00006 | 0 |
| 2 · Agent outillé | 85 % | 0.75 | 80 % | 85 % | 85 % | 100 % | 15 % | 100 % | 100 % | 100 % | 4498 | 5.10 | 0.00052 | 0 |
| 3 · Extension : RAG hybride | 100 % | 0.95 | 95 % | 100 % | 100 % | 100 % | 0 % | 100 % | 100 % | 100 % | 4300 | 5.23 | 0.00050 | 0 |

Cas : 20 réponse présente, 6 absente, 10 tâches, 6 ambiguës/hors sujet. Détails : `raw_results.jsonl`, traces : `traces.jsonl`.

## Ablation de la recherche (embeddings × découpage × mode) — sans LLM

| Embeddings | Découpage | Recherche | Recall@5 | MRR | Abstient sur absentes | Fausse abstention (réponses présentes) | Abstient sur ambiguës |
|---|---|---|---|---|---|---|---|
| st-paraphrase-multilingual-MiniLM-L12-v2 | whole | dense | 80 % | 0.75 | 100 % | 0 % | 100 % |
| st-paraphrase-multilingual-MiniLM-L12-v2 | whole | bm25 | 100 % | 0.97 | 100 % | 0 % | 100 % |
| st-paraphrase-multilingual-MiniLM-L12-v2 | whole | hybrid | 100 % | 0.91 | 100 % | 0 % | 100 % |
| st-paraphrase-multilingual-MiniLM-L12-v2 | section | dense | 85 % | 0.85 | 100 % | 0 % | 100 % |
| st-paraphrase-multilingual-MiniLM-L12-v2 | section | bm25 | 100 % | 0.97 | 100 % | 0 % | 100 % |
| st-paraphrase-multilingual-MiniLM-L12-v2 | section | hybrid | 100 % | 0.93 | 100 % | 0 % | 100 % |
| st-paraphrase-multilingual-MiniLM-L12-v2 | window | dense | 80 % | 0.74 | 83 % | 0 % | 100 % |
| st-paraphrase-multilingual-MiniLM-L12-v2 | window | bm25 | 100 % | 0.97 | 83 % | 0 % | 100 % |
| st-paraphrase-multilingual-MiniLM-L12-v2 | window | hybrid | 100 % | 0.89 | 83 % | 0 % | 100 % |
| hashing-char-ngrams | whole | dense | 95 % | 0.88 | 100 % | 0 % | 100 % |
| hashing-char-ngrams | whole | bm25 | 100 % | 0.97 | 100 % | 0 % | 100 % |
| hashing-char-ngrams | whole | hybrid | 100 % | 0.93 | 100 % | 0 % | 100 % |
| hashing-char-ngrams | section | dense | 100 % | 0.90 | 100 % | 0 % | 100 % |
| hashing-char-ngrams | section | bm25 | 100 % | 0.97 | 100 % | 0 % | 100 % |
| hashing-char-ngrams | section | hybrid | 100 % | 0.94 | 100 % | 0 % | 100 % |
| hashing-char-ngrams | window | dense | 100 % | 0.97 | 100 % | 0 % | 100 % |
| hashing-char-ngrams | window | bm25 | 100 % | 0.97 | 100 % | 0 % | 100 % |
| hashing-char-ngrams | window | hybrid | 100 % | 0.97 | 100 % | 0 % | 100 % |

