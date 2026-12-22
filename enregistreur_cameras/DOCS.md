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

## Capteur

`sensor.enregistreur_cameras` : nombre de clips à voir, avec l'état de chaque caméra en attribut.
