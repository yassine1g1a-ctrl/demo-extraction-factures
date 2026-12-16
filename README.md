# Extraction de factures PDF : démo

Démo d'automatisation : lire des factures PDF, en extraire les champs, contrôler leur cohérence et envoyer à un humain ce qui est douteux.

**[▶ Voir la démo en vidéo (49 s)](media/demo_controle_factures.mp4)** : dépôt de 20 factures, détection des anomalies, correction et validation dans l'écran de contrôle.

**Toutes les données sont fictives.** Les entreprises, les personnes, les adresses et les SIRET sont inventés (les SIRET respectent le format et la clé de Luhn, mais sont tirés au hasard). Toute ressemblance avec une entreprise réelle serait fortuite. Aucune facture réelle n'est utilisée.

## Le problème

Saisir à la main les factures fournisseurs prend du temps et produit des erreurs. Une extraction automatique pose un autre problème : elle se trompe parfois sans le dire. La démo traite les deux points :

1. extraire les champs (fournisseur, SIRET, numéro, date, lignes, totaux) ;
2. vérifier la cohérence (HT + TVA = TTC, total = somme des lignes, SIRET valide, date plausible, champs présents) ;
3. valider automatiquement ce qui est cohérent, et envoyer le reste dans un écran de contrôle, avec la liste des anomalies.

## Architecture

```
PDF ──> extractors/            ──> validation.py ──> app/ (FastAPI + SQLAlchemy) ──> écran de contrôle
        ├─ RuleExtractor (regex, défaut, sans réseau)   score + statut           ├─ API JSON, export CSV    (Jinja2)
        └─ LLMExtractor  (API Anthropic, si clé)        + anomalies              └─ SQLite ou PostgreSQL
                                                                                    + historique des corrections
```

| Fichier | Rôle |
|---|---|
| `generate_invoices.py` | génère 20 PDF fictifs (5 mises en page) et `data/ground_truth.json` |
| `extractors/` | interface `Extractor.extract(pdf) -> dict`, deux implémentations |
| `validation.py` | contrôles, score de confiance, statut `auto_valide` ou `a_verifier` |
| `app/` | API, base de données, écran de contrôle |
| `evaluate.py` | compare l'extraction à la vérité terrain |
| `tests/` | 56 tests pytest |

Choix de conception :

- Les trois extracteurs renvoient exactement le même dictionnaire, donc la validation, l'API et l'évaluation ne changent pas.
- `LLMExtractor` envoie le texte du PDF (pdfplumber) à l'API Anthropic, avec un outil dont le schéma impose la forme de la sortie. La consigne demande de recopier les valeurs sans les corriger, pour que la validation voie les erreurs du document. Modèle : variable `ANTHROPIC_MODEL` (défaut `claude-sonnet-5-5`).
- `GeminiExtractor` fait la même chose avec l'API Gemini de Google : même schéma (imposé en sortie JSON), même consigne. Le fournisseur de modèle se change par une variable, sans toucher au reste. Modèle : variable `GEMINI_MODEL` (défaut `gemini-3.5-flash-lite`, le seul qui a tenu les 20 factures sur l'offre gratuite le 15/12/2026).
- Le score est une heuristique (1 moins une pénalité par anomalie), pas une probabilité. Le statut ne dépend que de la présence d'anomalies : un seul contrôle qui échoue envoie le document en vérification.
- L'écran de contrôle affiche la première page de la facture et surligne chaque valeur lue à l'endroit où elle est imprimée (`app/reperes.py`, positions des mots via pdfplumber) ; les montants incohérents sont encadrés en rouge et l'écart est calculé.
- Une correction manuelle relance la validation, écrit une ligne d'historique (qui, quand, ancienne et nouvelle valeur) et retire la validation humaine.

## Lancer en local

Python 3.11 ou plus.

```bash
pip install -r requirements-dev.txt
python generate_invoices.py          # régénère data/invoices/ et data/ground_truth.json (déjà fournis)
python evaluate.py                   # tableau de résultats
python -m pytest -q                  # tests
uvicorn app.main:app --reload        # http://127.0.0.1:8000  (SQLite dans ./app.db)
```

Sans variable d'environnement, la démo utilise `RuleExtractor` et SQLite : aucun réseau, aucune clé.

Pour les modes LLM (non mesurés, voir plus bas), copier `.env.example` en `.env` et y mettre une clé (le fichier `.env` est ignoré par git) :

```bash
# Anthropic : ANTHROPIC_API_KEY=... dans .env
python evaluate.py --extractor llm
# Gemini : GEMINI_API_KEY=... dans .env
python evaluate.py --extractor gemini
```

Dans ces modes, le texte des PDF est envoyé au fournisseur du modèle. Avec l'offre gratuite de Gemini, Google peut utiliser les requêtes pour améliorer ses produits : n'y passer que des documents fictifs.

## Lancer avec docker-compose (PostgreSQL)

```bash
docker compose up --build            # http://localhost:8000
```

`docker-compose.yml` démarre PostgreSQL 16 et l'application (`DATABASE_URL` pointe sur la base). Les variables de `.env.example` peuvent être mises dans un fichier `.env`.

## API

| Méthode | Route | Effet |
|---|---|---|
| POST | `/documents` | téléverse un PDF (multipart, champ `file`), extrait, valide, enregistre |
| GET | `/documents?statut=a_verifier` | liste |
| GET | `/documents/{id}` | détail, anomalies, historique |
| PATCH | `/documents/{id}` | `{"champ": "total_ttc", "valeur": "1 234,56", "auteur": "..."}` |
| POST | `/documents/{id}/valider` | `{"auteur": "..."}` : validation humaine |
| GET | `/documents/export.csv` | export CSV (séparateur `;`, décimales en points) |
| GET | `/documents/{id}/pdf` | PDF d'origine |

Champs modifiables : `fournisseur`, `siret`, `numero`, `date`, `total_ht`, `tva`, `total_ttc`. Documentation interactive sur `/docs`. L'écran de contrôle est sur `/`.

## Résultats mesurés

Mesuré avec `python evaluate.py` (extracteur `rules`) sur les 20 factures de `data/invoices/` :

| Indicateur | Résultat |
|---|---|
| Champs corrects (8 champs x 20 documents) | 100,0 % (160/160) |
| Documents entièrement corrects | 100,0 % (20/20) |
| Documents validés automatiquement | 90,0 % (18/20) |
| Documents envoyés en contrôle | 10,0 % (2/20) |
| Documents auto-validés avec au moins une erreur | 0,0 % (0/18) |
| Anomalies volontaires bien détectées | 100,0 % (2/2) |
| Factures sans anomalie envoyées en contrôle | 0,0 % (0/18) |

Les deux anomalies volontaires sont `facture_05` (TTC imprimé supérieur de 30 EUR au HT + TVA) et `facture_11` (SIRET dont la clé de Luhn est fausse). Les deux sont détectées et envoyées en contrôle. Les cas difficiles (montants avec espace comme séparateur de milliers, dates en toutes lettres, facture à 8 lignes, TVA non applicable art. 293 B, taux de TVA multiples) sont lus correctement.

**Comment lire ces chiffres.** Ils sont élevés parce que les règles ont été écrites pour ces cinq mises en page, et que les factures viennent du même générateur. Ce n'est pas une mesure de performance sur des factures réelles. Un contrôle complémentaire : le même résultat (160/160, 18 auto-validées, 2 anomalies détectées) sort sur 4 autres graines du générateur (1, 7, 42, 123 via `--seed`) : les valeurs changent, mais les mises en page restent les cinq mêmes. Je n'ai pas de mesure sur des mises en page inconnues.

### Mode Gemini

Mesuré le 15/12/2026 avec `python evaluate.py --extractor gemini` (modèle `gemini-3.5-flash-lite`) sur les 20 factures actuelles (SIRET en `000`) :

| Indicateur | Résultat |
|---|---|
| Date de la mesure | 15/12/2026 |
| Modèle | `gemini-3.5-flash-lite` |
| Champs corrects (8 champs x 20 documents) | 100,0 % (160/160) |
| Documents auto-validés | 90,0 % (18/20) |
| Anomalies volontaires détectées | 100,0 % (2/2) |
| Factures saines envoyées en contrôle | 0,0 % (0/18) |

Une passe précédente avec ce modèle avait donné 159/160 : sur `facture_09.pdf` (franchise de TVA, pas de ligne « Total HT », seulement « Net à payer »), le modèle renvoyait parfois `total_ht` vide. J'ai précisé la consigne du champ `total_ht` dans le schéma (`extractors/llm.py`, commune aux modes Gemini et Anthropic) et la mesure ci-dessus est la passe faite après ce changement. Elle a été faite sur ces mêmes 20 factures, donc le réglage est jugé sur le jeu qui l'a motivé. Les erreurs 503 passagères sont absorbées par les nouveaux essais automatiques ; une passe antérieure a tout de même eu un échec 503 persistant sur `facture_03.pdf`, résolu en relançant.

Ces 20 factures fictives viennent d'un même générateur : ce résultat n'est pas une mesure sur des factures réelles.

**Mode LLM (Anthropic) : non mesuré.** Aucune clé d'API Anthropic n'était disponible pour cette démo. `LLMExtractor` est couvert par des tests avec un faux client (requête construite, sortie normalisée), mais n'a jamais appelé l'API réelle ici. Aucun chiffre ne peut être donné pour lui.

## Limites connues

- **Mises en page inconnues.** Les règles reposent sur des libellés (`Total HT`, `Net à payer`, `Émise le`...). Une facture en anglais ou avec d'autres libellés donne des champs vides, ce qui l'envoie en contrôle (testé sur deux exemples). C'est le cas où le mode LLM devrait aider, sans mesure à l'appui.
- **Erreurs plausibles non détectées.** La validation ne repère pas un champ faux mais cohérent. Exemple observé : sur un texte où le fournisseur est écrit « Vendeur : Dupont Frères (SARL) », `RuleExtractor` renvoie un nom mal découpé, et rien ne le signale. Le numéro de facture et le nom du fournisseur ne sont contrôlés que s'ils sont absents.
- **PDF scannés.** Pas d'OCR : un PDF sans couche texte est refusé (mode LLM) ou donne des champs vides (mode règles).
- **SIRET.** Contrôle du format et de Luhn uniquement. Il ne vérifie pas que l'entreprise existe, et il rejette à tort les établissements de La Poste (exception à la clé de Luhn).
- **TVA par taux** : seul le montant total de TVA est lu, pas le détail par taux ; le contrôle de la TVA par ligne n'existe pas.
- **Lignes non modifiables** dans l'écran de contrôle et l'API.
- **Pas d'authentification** : le champ `auteur` est déclaratif. Ne pas exposer l'application telle quelle sur Internet.
- **Extraction synchrone** dans la requête de téléversement ; le mode LLM ajoute la latence de l'API. Pas de file de tâches.
- **Pas de migrations** (`create_all` au démarrage) et une seule page par PDF testée.
- **PostgreSQL et docker-compose non exécutés** lors de la rédaction (pas de Docker disponible dans l'environnement de développement) : la syntaxe du fichier compose a été vérifiée, pas le démarrage des conteneurs. Les tests utilisent SQLite.
- **Données du mode LLM** : le texte des factures part chez un tiers. À n'utiliser qu'avec des documents autorisés, pas avec des factures réelles sans accord.

## Script de la vidéo de 2 minutes

Préparation : `python generate_invoices.py`, `uvicorn app.main:app`, navigateur sur `http://127.0.0.1:8000`, base vide (supprimer `app.db`). Dossier `data/invoices/` ouvert dans l'explorateur.

1. **0:00 - 0:15, le problème.** Montrer une facture PDF (`facture_04.pdf` : 8 lignes, montants avec espaces). Dire en une phrase : saisir ces champs à la main est lent, et une extraction automatique doit signaler ses doutes.
2. **0:15 - 0:35, téléversement.** Sur la page d'accueil, téléverser `facture_01.pdf` : la fiche s'ouvre avec les champs extraits et le statut « auto-validé ».
3. **0:35 - 1:05, le cas douteux.** Téléverser `facture_05.pdf`. Montrer le statut « à vérifier », les champs `total_ht`, `tva`, `total_ttc` en rouge et le message « HT + TVA = ... mais TTC = ... ». Comparer avec le PDF affiché à gauche.
4. **1:05 - 1:25, correction.** Corriger `total_ttc` dans le formulaire, saisir son nom, valider. Montrer que l'anomalie disparaît, puis l'historique (qui, quand, ancienne et nouvelle valeur). Cliquer sur « Valider ce document ».
5. **1:25 - 1:40, autre anomalie.** Téléverser `facture_11.pdf` : le SIRET est signalé comme invalide. Rappeler que les données sont fictives.
6. **1:40 - 1:50, export et API.** Cliquer sur « Export CSV », puis ouvrir `/docs` et montrer les routes.
7. **1:50 - 2:00, chiffres et limites.** Terminal : `python evaluate.py`. Lire les chiffres du tableau et préciser qu'ils portent sur 20 factures fictives de cinq mises en page connues, que le mode LLM n'est pas mesuré, et que les mises en page inconnues finissent en contrôle.

## Licence

MIT, voir `LICENSE`.
