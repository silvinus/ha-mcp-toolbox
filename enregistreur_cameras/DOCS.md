# Enregistreur caméras

Copie le flux des caméras de Home Assistant, sans réencodage, donc avec très peu de processeur. Aucun mot de passe à saisir : l'app demande le flux à Home Assistant.

- **Boucle** : les `ring_minutes` dernières minutes de chaque caméra, effacées au fur et à mesure.
- **Alerte** : un clip de `before_minutes` avant à `after_minutes` après, et une photo, gardés `keep_days` jours.
- **Rejet** : le clip part dans « Rejetés », puis il est effacé au bout de 24 h.

Les fichiers sont dans `/share/enregistreur_cameras`.

## Déclencher un clip

Une automatisation envoie l'événement `enregistreur_cameras_alerte` :

```yaml
- event: enregistreur_cameras_alerte
  event_data:
    camera: camera.salon
    id: "{{ now().strftime('%Y%m%d-%H%M%S') }}-salon"
```

`id` : lettres minuscules, chiffres et tirets, 64 caractères au plus.

## Rejeter depuis la notification

Ajouter à la notification mobile une action `CAMREC_REJETER_<id>`.

## Détecter le mouvement sur l'image

Avec `detect: true` sur une caméra, l'app compare une petite image par seconde et publie `binary_sensor.enregistreur_mouvement_<caméra>`. Quand presque toute l'image change d'un coup (lumière, vision de nuit, caméra qui tourne), elle ignore les 5 secondes qui suivent. Un changement de lumière limité à une partie de l'image peut encore déclencher.

## Capteur

`sensor.enregistreur_cameras` : nombre de clips à voir, avec l'état de chaque caméra en attribut.
