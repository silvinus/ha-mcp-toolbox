# Photothèque

Dépose des photos depuis Home Assistant, les range sur le NAS, les fait trier par un PC, et les affiche sur téléphone, PC et TV.

## Qui fait quoi

- **Le NAS est la référence.** Ses dossiers sont relus à son allumage, puis toutes les heures.
- **Le Pi reçoit et garde.** Une photo déposée reste sur le Pi tant que le NAS n'en a pas une copie relue et identique **et** que le PC ne l'a pas triée. L'ordre d'allumage n'a pas d'importance.
- **Le PC trie** (visages, lieux, doublons), sans service en ligne. Son agent interroge le Pi chaque minute : aucun port n'est ouvert sur le PC. Il garde aussi une copie de chaque photo.
- L'app n'efface et ne remplace jamais rien sur le NAS. Si beaucoup de photos en disparaissent d'un coup, elle le signale et ignore la liste.

Les fichiers sont dans `/share/phototheque` : images d'affichage, résultat du tri, photos en attente. Ce dossier n'est pas à mettre dans les sauvegardes, il se reconstruit depuis le NAS et le PC.

## Nommer et trier depuis le téléphone

Les onglets *Personnes*, *À trier* et *Albums* permettent de nommer les visages, de répondre aux questions du tri et de renommer un album. Le résultat s'affiche tout de suite. Le Pi garde les réponses jusqu'à ce que le PC les ait appliquées, une seule fois chacune, même si la liaison coupe. Une demande impossible revient avec son explication. Rien n'est renommé ni effacé sur le NAS.

## Chercher en français

L'onglet *Recherche* compare la phrase à la description chiffrée que le PC a faite de chaque photo. Les prénoms connus, les mois et les années servent de filtres exacts. Le calcul se fait sur le Pi, dans un programme à part, démarré à la première recherche et arrêté après 5 minutes. Il faut 1,2 Go de mémoire disponible pour chercher avec des mots, 600 Mo pour les photos semblables ; un prénom, un mois ou une année seuls marchent toujours.

## À la voix

Publier `{"player": "media_player.salon", "text": "Zélie à la plage"}` sur `phototheque/tv/commande` montre le résultat sur l'écran. Le texte peut aussi parler de souvenirs, de favoris, d'un film (« le film 2026 »), d'un quiz, ou de quelqu'un « qui grandit ». La phrase à répondre est publiée sur `phototheque/tv/reponse`. Une automatisation avec un déclencheur de conversation suffit pour l'assistant vocal.

## Cadre photo

Un Nest Hub n'affiche que des albums Google Photos. L'app en tient un, « Cadre photo » : à partir du 4 de chaque mois, elle y met jusqu'à 30 photos du mois passé et retire les précédentes. Le premier envoi se fait à la main, dans *Ajouter* > *Cadre photo*, où l'on peut aussi écarter une photo.

- Le PC note les photos quand il les trie, le Pi fait le reste. Une photo pas encore triée ne peut pas être choisie.
- Les copies envoyées sont réduites (1280 pixels), sans position, date ni appareil.
- L'app demande à Google le droit d'ajouter des photos et de modifier ce qu'elle a ajouté. Elle ne voit pas le reste du compte.
- **Google ne permet à aucune app d'effacer une photo.** Celles qui sortent de l'album restent dans le compte (environ 5 à 10 Mo par mois) : elles s'appellent `cadre-…` et s'effacent à la main.

Pour relier : dans un projet Google Cloud, activer *Photos Library API*, publier l'écran d'accord, créer un identifiant OAuth de type *Application de bureau*, puis mettre l'identifiant et le code secret dans la configuration de l'app.

## Carte

Le fond de carte vient d'OpenStreetMap : leurs serveurs voient les zones affichées. Les photos et leurs positions restent sur le Pi.

## Film de l'année

La demande attend que le PC soit allumé. Il choisit les photos et les vidéos, ajoute la musique, puis envoie le film sur le Pi, qui le garde pour le téléphone et la TV. Les favoris sont pris en priorité.

## Dans l'onglet Média

Le module `custom_components/phototheque` ajoute « Photothèque » à l'onglet Média de Home Assistant : Souvenirs, Personnes, Albums, Dates et Lieux, à envoyer sur une TV ou un écran, même NAS éteint. Il lit les images gardées par l'app et n'écrit rien. Les vidéos restent dans l'app.

Installation : copier le dossier dans `/config/custom_components`, redémarrer Home Assistant, puis ajouter l'intégration « Photothèque ». Seuls les administrateurs voient les photos, sauf si l'option « Visible par tous les comptes » est cochée.

## Réglages

| Option | Rôle |
|---|---|
| `nas_host`, `nas_user` | Adresse du NAS et compte SSH |
| `pc_token` | Jeton partagé avec l'agent du PC, 32 caractères au moins |
| `lan_url` | Adresse de l'app sur le réseau local, pour la TV : `http://<ip du Pi>:8098` |
| `drop_folder` | Dossier du NAS qui reçoit les photos déposées |

## Allumer le NAS seulement quand il sert

`binary_sensor.phototheque_travail_nas` est allumé quand le PC est là et que le NAS a quelque chose à faire ; `sensor.phototheque_travail_nas_detail` dit quoi. Une automatisation peut allumer le NAS, attendre que le capteur s'éteigne, puis demander l'arrêt propre. `sensor.nas_controle` donne la date du dernier contrôle, son résultat est dans ses attributs.

## Accès au NAS

1. Copier `nas/photos-gate` sur le NAS et le rendre exécutable.
2. Dans l'app, onglet *Ajouter*, afficher la clé publique.
3. L'ajouter à `~/.ssh/authorized_keys` du NAS, limitée à ce programme :

```
command="/chemin/photos-gate /chemin/Photos",no-pty,no-port-forwarding,no-X11-forwarding,no-agent-forwarding ssh-rsa AAAA…
```

Avec cette clé, on peut seulement lister, lire, ajouter une photo et lire l'état du NAS.

### Éteindre le NAS (facultatif)

Pour un NAS D-Link modifié avec fun_plug, avec l'option « redémarrage après panne de courant » activée et une prise connectée pour lui seul : copier `nas/dlink-park` sur le NAS, le rendre exécutable, vérifier avec `dlink-park --check`, puis écrire `photos-gate /chemin/Photos --off=/chemin/dlink-park` dans `authorized_keys`. Publier ensuite sur `phototheque/nas/eteindre`. L'app répond sur `phototheque/nas/arret` :

- `pret` : disques libérés, couper la prise dans les minutes qui suivent. Le NAS redémarre quand elle est rallumée. Sans coupure sous 10 minutes, il s'éteint normalement.
- `eteint` : il s'est éteint de lui-même. Seul son bouton le rallumera.
- `echec : …` : ne pas toucher à la prise.

`nas/dlink-off` fait l'arrêt normal, sans rallumage à distance. Les deux scripts sont écrits pour un DNS-320B : les partitions et la puce sont vérifiées, pas devinées.

## Entités

Deux appareils créés par MQTT : **Photothèque** (synchronisation, photos en attente, agent de tri, son avancement et son journal) et **NAS** (disponibilité, espace, santé et température du disque, charge, mémoire, ventilateur).

`event.phototheque_agent_evenement` se déclenche à chaque étape de l'agent, avec un `titre` et un `message` : `nouvelles`, `copie`, `tri`, `trie`, `probleme`. Pratique pour une notification.

`sensor.phototheque_souvenirs` compte les photos prises le même jour les autres années (attributs `titre`, `message`, `annees`), et `image.phototheque_souvenir` en montre une. Pour les voir sur une TV : action `mqtt.publish`, sujet `phototheque/tv/souvenirs`, contenu `media_player.<écran>`.

## Copie de sécurité du tri

Le PC envoie sa base (noms, réponses, albums, animaux) une fois par jour. Le Pi la vérifie, puis garde les 7 dernières et une par semaine pendant un mois, dans `/share/phototheque/backup`. Elle contient les empreintes des visages : ce dossier ne doit pas partir vers un service en ligne.

## Test

`dev/test_phototheque_plus.py` vérifie la voix, le quiz, la carte, les favoris, les films et les photos similaires sur une petite bibliothèque inventée.

`python dev/test_phototheque.py <dossier vide> <photos d'exemple> <agent.py> <python de l'agent>`
