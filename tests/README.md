# Tests de non-régression

Tests unitaires (`unittest`, stdlib — aucune dépendance supplémentaire) couvrant
les corrections de l'audit du 2026-12-13 (`CORRECTIONS.md` à la racine) et,
au-delà, le comportement général de l'application (parsing forge, dépôts,
cas d'usage, entités, API réseau) pour prévenir les régressions.

## Lancer les tests

Depuis la racine du dépôt (dans le devshell Nix ou tout environnement avec
PyGObject/GTK4) :

```sh
make test
# ou
python3 -m unittest discover -s tests -t . -v
```

Un seul fichier :

```sh
python3 -m unittest tests.test_sql_queries -v
```

## Fonctionnement

- `tests/base.py` pointe `PathConf` vers une **copie temporaire** de la base
  livrée (`src/assets/db/flathub_database.db`) : les tests ne touchent jamais
  les données utilisateur. Le singleton `DatabaseApi` imposant une connexion
  unique par processus, tous les modules partagent ce répertoire temporaire.
- Les tests UI n'instancient pas de widgets (pas de display requis) : ils
  appellent les méthodes avec des stubs/mocks et vérifient le comportement
  (threads, marshalling `GLib.idle_add`, ensembles d'ids…).
- Les callbacks GTK sont vérifiés en pompant une vraie `GLib.MainLoop`
  quelques millisecondes (`pump_main_loop`).

## Couverture

| Fichier | Points d'audit |
|---|---|
| `test_sql_queries.py` | 1 (injection SQL), 22 (urlObj dupliqué), 5 (stockage en secondes) |
| `test_asset_names.py` | 2 (path traversal assets forge) |
| `test_import_validation.py` | 12 (validation du fichier d'import) |
| `test_appstream_entity.py` | 5 (should_update ms/s), 6 (branding light/dark) |
| `test_cache_none.py` | 7 (cache absent → None, pas la classe object) |
| `test_database_concurrency.py` | 11 (verrou SQLite, singletons thread-safe) |
| `test_queue_threading.py` | 3 (callbacks queue sur le thread UI), 45 (course pid externe) |
| `test_flatpak_api.py` | 4 (remotes user/system) |
| `test_updates_page.py` | 8 (runtimes conservés dans Updates) |
| `test_parameters_dialog.py` | 9 (sync langue hors thread UI) |
| `test_startup_resilience.py` | 47 (écritures atomiques, loads tolérants, fichiers corrompus), 48 (nettoyage des bundles téléchargés) |
| `test_arabic_font_check.py` | 55 (méthode de détection du shaping arabe) |
| `test_glib_callbacks_static.py` | Fuites mémoire (analyse AST) : callbacks `idle_add`/`timeout_add` qui renvoient une valeur vraie (relancés à l'infini), abonnements à la file en lambda ou sans `unsubscribe_*` correspondant |
| `test_pending_ui_leaks.py` | Fuites mémoire de l'onglet Pending : abonnements libérés à la fermeture, pas d'abonnement par élément, bouton « Clear finished », icônes non suivies avant affichage, actualisation obsolète de l'onglet Installées ignorée |
| `test_app_window_lifecycle.py` | Fenêtre principale (B4, B5, B11, B13) : `should_defer_flatpak_open`, `.flatpak` ouverts au lancement mis en attente (liste ordonnée, tous ouverts) tant que l'init n'est pas finie (`_init_done`), fin de synchro → seul l'onglet Accueil est reconstruit (`_refresh_home_tab`), `do_activate` réutilise la `MainWindow` existante (`present()`, pas de 2ᵉ fenêtre), `_do_export`/`_do_import` : exception → toast d'erreur via `GLib.idle_add(_on_thread_error, …)` sans propagation |
| `test_lot_d_regressions.py` | Lot D (`BUGS_A_CORRIGER.md`) : `classify_line` (progression/action/log), `_dispatch_line` avec `show_output_default` (tout en log, pas de progression) et comportement normal inchangé, désinstallation : `delete_toggle.get_active()` lu avant le démarrage du thread |

### Couverture comportementale (hors points d'audit)

| Fichier | Couvre |
|---|---|
| `test_forge_url_parsing.py` | `parse_forge_url`/`get_forge_api` : GitHub/GitLab (groupes imbriqués)/Codeberg/Gitea/Forgejo, sous-pages, `.git`, SSH, casse, ports, URL invalides |
| `test_forge_releases.py` | Sélection de release (prereleases/drafts, `newer_tags`), préférence d'architecture + alias, résumé tronqué, liens uploads GitLab, `download_asset` (vide/erreur réseau), pagination |
| `test_forge_release_cache.py` | TTL, normalisation des clés, cache négatif, horloge reculée, fichier corrompu, reset, écriture atomique |
| `test_forge_update_service.py` | Liste des mises à jour forge (version identique/skippée/plus récente installée, non installée, URL invalide), cache une fois par jour |
| `test_system_api_files.py` | Téléchargement gardé (Content-Length, nettoyage `.part`), extraction zip sans zip-slip, copy/chmod, `get_file_list` |
| `test_flatpak_api_parsing.py` | Keyfile parser, historique `remote-info`, détection de processus externes (natif/Flatpak), lecture d'en-tête de bundle GVariant, scope, pin/unpin downgrade, pkexec system, conflits de bundle |
| `test_appstream_repository.py` | Insert/update brut, screenshots/branding/vérification, multi-dépôts (dédup, casse, suppression précise), ordre alphabétique, filtre d'architecture, priorité de recherche |
| `test_local_pinned_repos.py` | CRUD apps locales/pins, persistance inter-instances, `skipped_version`, dédup par URL |
| `test_use_cases.py` | Liste de mises à jour, sync apps locales, export (dépôt connu/forge/inconnu), add/edit/delete remote (rollbacks, protection flathub), recherche API (filtre architecture, pas de réinsertion des lignes masquées), application de recettes |
| `test_home_sync_uc.py` | Décisions de sync (ms legacy), résilience de `load()` (une liste en échec, tout en échec, listes vides), backoff des échecs OCI |
| `test_entities_misc.py` | Réglages (langues/thème/arch/roundtrip), flags de permissions (socket/device/share/env/install), recettes/bundles, entité courte (dépôts legacy, branding), petites entités |
| `test_oci_api.py` | Parsing XML appstream, data-URI base64, sélection multi-arch, assemblage de l'enrichissement, erreurs réseau |
| `test_flathub_api.py` | Tolérance aux erreurs des méthodes gardées, JSON malformé, injection de la locale, POST de recherche |
| `test_build_update_plan.py` | B3 : `build_update_plan` (aucun épinglé → global, épinglés → individuel sans les épinglés, pin sans item → global) et `should_unpin_after_update` (rc 0 / ≠ 0, épinglé ou non) |
| `test_updates_pinning.py` | B3 sur `UpdatesPage` : « Update all » n'appelle pas l'update global si une app est épinglée (mise à jour individuelle des non épinglées), retrait du pin après update volontaire réussi seulement, compteur `Update ({n})` = cases cochées |
| `test_downgrade_pin.py` | B8 : `get_downgrade_call` sans effet de bord, `apply_pin_after_downgrade` (pin / unpin selon history[0]), `invalidate_history_cache`, invalidation par `update_version_by_id_and_commit`, flux appelants (`appstream_page`, `installed_list_shared`) : pin seulement si code retour 0 |

### Synchro du catalogue / base de données (bugs lot A)

| Fichier | Couvre |
|---|---|
| `test_sync_existing_ids.py` | B1 : synchro avec filtre d'architecture actif (app x86-only déjà en base, id de casse différente, doublons du flux, chemin `process_for_other_repos`) ; `get_existing_id_list` (filtre d'arch ignoré, NOCASE, liste vide, >500 ids) ; B9 `get_id_and_lastupdate_list_by_id_list` |
| `test_appstream_summary_merge.py` | B2 : `update_from_raw_object_with_id` conserve tailles/architectures absentes du `raw_obj` (et les met à jour si présentes), `merge_summary_into_appstream`, fusion `/summary` dans la boucle apps-of-the-week |
| `test_database_reset_instance.py` | B6 : `DatabaseApi.reset_instance()` (connexion fermée, nouvelle lecture après remplacement du fichier, singleton restauré) et appel dans `main.py` avant la copie de la base |
| `test_remote_ls_scope.py` | B7 : `get_remote_app_list` transmet la portée (`--user` par défaut) et `--app` ; `_get_remote_scope` et passage de la portée du dépôt par le cas d'usage |
