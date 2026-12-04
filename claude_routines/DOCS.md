# Claude routines

Lance Claude Code en mode non interactif (`claude -p`) à heure fixe, sur le Pi : les routines tournent même quand le PC est éteint. Une seule routine à la fois ; chaque passage laisse un journal.

## Mise en route

1. Sur un PC où Claude Code est connecté à ton compte : `claude setup-token`, puis colle le jeton dans l'option `claude_oauth_token`.
2. Démarre l'app : elle crée `routines/routines.json` (vide) dans son dossier de config, visible depuis HA sous `/addon_configs/<slug>_claude_routines/`.
3. Écris tes routines (ci-dessous) puis ouvre le panneau « Claude routines » : bouton « Lancer maintenant » pour tester.

## Fichiers (dossier de config de l'app, `/config` dans le conteneur)

| Fichier | Rôle |
|---------|------|
| `routines/routines.json` | Liste des routines et planning, relu chaque minute |
| `routines/<nom>/SKILL.md` | Consigne de la routine (un front matter YAML éventuel est ignoré) |
| `routines/CONTEXT.md` | Facultatif : ajouté en tête de chaque consigne (outils, chemins, conventions) |
| `routines/mcp.json` | Facultatif : serveurs MCP, au format `--mcp-config` de Claude Code |
| `logs/<nom>-<date>.log` | Un journal par passage (40 gardés par routine) |

Rien de tout cela n'est dans l'image : le dépôt reste public, les consignes et les jetons restent sur le Pi.

### routines.json

```json
{
  "routines": [
    { "name": "bilan", "cron": "0 8 * * 1" },
    { "name": "suite", "cron": "*/5 8-22 * * *",
      "if_state": { "entity": "input_select.etat", "in": ["validé", "à refaire"] } }
  ]
}
```

| Clé | Défaut | Rôle |
|-----|--------|------|
| `name` | — | Nom (lettres, chiffres, `-`, `_`, `.`) |
| `cron` | aucun (manuelle) | 5 champs, heure locale (`timezone`) |
| `prompt` | `<name>/SKILL.md` | Consigne, relative à `routines/` |
| `enabled` | `true` | |
| `if_state` | — | Lance seulement si l'état de `entity` est dans `in` (ou égal à `equals`, ou hors de `not_in`). Vérifié par l'app sans appeler Claude : idéal pour une routine qui attend une réponse. |
| `timeout_minutes` | option `default_timeout_minutes` | Au-delà, la routine est arrêtée |
| `model` | option `model` | |
| `allowed_tools` / `extra_tools` | voir plus bas | Remplace / complète la liste des outils permis |
| `cwd` | `/config` | Dossier de travail |
| `notify_on_success` | `false` | Notifier aussi en cas de succès |

## Outils permis

Par défaut : `Read`, `Write`, `Edit`, `Glob`, `Grep`, `Bash(ha:*)`, `Bash(jq:*)`, `Bash(date:*)`, plus `mcp__<serveur>` pour chaque serveur de `mcp.json`. Tout le reste est refusé (pas de question possible en mode `-p`).

La commande `ha` parle à Home Assistant (API core via le Supervisor) :

```
ha state <entity_id>
ha call <domaine.service> '<json>'
ha call -r <domaine.service> '<json>'      # avec la réponse du service
ha items <todo.liste> [needs_action|completed]
ha notify '<json>'                          # notify.<option notify_service>
ha get <chemin api>
```

## Options

| Option | Rôle |
|--------|------|
| `claude_oauth_token` | Jeton de `claude setup-token` (abonnement Claude) |
| `timezone` | Fuseau du planning, `Europe/Paris` par défaut |
| `model` | Modèle par défaut (vide : celui de Claude Code) |
| `notify_service` | Service `notify.*` (sans le préfixe) prévenu quand une routine échoue, et utilisé par `ha notify` |
| `default_timeout_minutes` | Durée maximale d'une routine |

## Panneau et API (ingress, admin seulement)

- `GET api/status`, `POST api/run/<nom>`, `POST api/stop/<nom>`, `GET api/logs/<nom>`, `GET api/log/<fichier>`
- `GET|PUT|DELETE api/files/<chemin>` : lire ou écrire un fichier du dossier de config (5 Mo max), pratique pour déposer les consignes depuis un PC.

L'app publie aussi `sensor.claude_routines` (routine en cours, prochain passage et dernier résultat de chacune).
