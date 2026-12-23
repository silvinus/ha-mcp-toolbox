"""Publishes the state of the sync, the sorting PC and the NAS as Home Assistant entities (MQTT discovery)."""
import asyncio
import json
import logging
import re
import time
from datetime import datetime, timezone

try:
    import paho.mqtt.client as mqtt
except ImportError:  # tests
    mqtt = None

log = logging.getLogger("phototheque.sensors")
PREFIX = "phototheque"
LIBRARY = {"identifiers": [PREFIX], "name": "Photothèque", "manufacturer": "silvinus", "model": "Home Assistant app"}
NAS = {"identifiers": [f"{PREFIX}_nas"], "name": "NAS", "manufacturer": "D-Link", "via_device": PREFIX}
GB = 1e9
EVENTS = ["nouvelles", "copie", "tri", "trie", "probleme"]


def _time(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat() if seconds else None


def _share(part, total):
    return round(100 * part / total, 1) if total else None


def _percent(done, total):
    return round(100 * done / total) if total else None


def _agent(state):
    """What the sorting PC says of its work, for the dashboard."""
    on, report = state["pc"], state.get("agent") or {}
    cloud, events = report.get("cloud", {}), report.get("events", [])
    busy = on and cloud.get("busy")
    step = re.search(r"(\d+)/(\d+)", state["pc_job"] or "") if on else None
    copy = "PC éteint" if not on else f"Copie : {cloud.get('done', 0)}/{cloud.get('total', 0)}" if busy else "À jour" if cloud.get("checked") else "Jamais lu"
    if on and not busy and cloud.get("failed"):
        copy = f"{cloud['failed']} à revoir"
    diary = [{"le": _time(e["id"] / 1000), "type": e["kind"], "titre": e["title"], "message": e["message"]} for e in reversed(events[-15:])]
    return [
        (LIBRARY, "sensor", "agent_progression", "Avancement du tri", step and _percent(int(step[1]), int(step[2])), {"unit": "%", "icon": "mdi:progress-clock"}),
        (LIBRARY, "sensor", "onedrive", "Copie de OneDrive", copy, {"icon": "mdi:cloud-sync"}),
        (LIBRARY, "sensor", "onedrive_progression", "Avancement de la copie", _percent(cloud.get("done", 0), cloud.get("total", 0)) if busy else None, {"unit": "%", "icon": "mdi:progress-download"}),
        (LIBRARY, "sensor", "onedrive_vu", "OneDrive lu le", _time(cloud.get("checked")), {"device_class": "timestamp"}),
        (LIBRARY, "sensor", "agent_journal", "Journal de l'agent", events[-1]["title"] if events else "Vide",
         {"icon": "mdi:notebook-outline", "attributes": {"journal": diary, "problemes": report.get("problems", [])}}),
        (LIBRARY, "event", "agent_evenement", "Événement de l'agent", None, {"event_types": EVENTS, "icon": "mdi:bell-outline"}),
    ]


def entities(state, nas):
    """(device, component, key, name, value, extra configuration). `nas` is the last status read, maybe empty."""
    def number(key):
        return nas.get(key)

    total, free, memory = number("space_total"), number("space_free"), number("mem_total")
    healthy = {"PASSED": "OFF"}.get(nas.get("smart_health"), "ON") if nas.get("smart_health") else None
    if healthy == "OFF" and any(number(k) for k in ("smart_5", "smart_197", "smart_198")):
        healthy = "ON"  # damaged sectors: the disk still says PASSED until it is almost dead
    live = {"live": True}  # meaningless once the NAS is off
    diagnostic = {"entity_category": "diagnostic"}
    return [
        (LIBRARY, "binary_sensor", "a_jour", "Synchronisation", "OFF" if state["up_to_date"] else "ON", {"device_class": "problem"}),
        (LIBRARY, "sensor", "a_envoyer", "En attente du NAS", state["to_send"], {"unit": "photos", "icon": "mdi:nas"}),
        (LIBRARY, "sensor", "a_trier", "En attente de tri", state["to_sort"], {"unit": "photos", "icon": "mdi:image-search"}),
        (LIBRARY, "sensor", "sur_le_pi", "Gardées sur le Pi", state["local"], {"unit": "photos", "icon": "mdi:raspberry-pi"}),
        (LIBRARY, "sensor", "attente", "Attente la plus longue", round(max(time.time() - state["oldest"], 0) / 86400, 1) if state.get("oldest") else 0,
         {"unit": "d", "device_class": "duration", "icon": "mdi:timer-sand"}),
        (LIBRARY, "sensor", "total", "Photos et vidéos", state["total"], {"unit": "photos", "icon": "mdi:image-multiple"}),
        (LIBRARY, "binary_sensor", "agent", "Agent de tri", "ON" if state["pc"] else "OFF", {"device_class": "connectivity"}),
        (LIBRARY, "sensor", "agent_tache", "Tâche de l'agent", (state["pc_job"] or "Au repos") if state["pc"] else "PC éteint", {"icon": "mdi:cog-sync"}),
        *_agent(state),
        (LIBRARY, "sensor", "agent_vu", "Agent vu le", _time(state["pc_seen"]), {"device_class": "timestamp"}),
        (LIBRARY, "sensor", "dernier_tri", "Dernier tri", _time(state["sorted_at"]), {"device_class": "timestamp"}),
        (LIBRARY, "sensor", "derniere_liste", "Dernière lecture du NAS", _time(state["listed_at"]), {"device_class": "timestamp"}),
        (LIBRARY, "sensor", "probleme", "Problème", (state["nas_error"] or "Aucun")[:250], {"icon": "mdi:alert-circle-outline"}),
        (NAS, "binary_sensor", "nas", "Allumé", "ON" if state["nas"] else "OFF", {"device_class": "connectivity"}),
        (NAS, "sensor", "nas_vu", "Vu le", _time(state["nas_seen"]), {"device_class": "timestamp"}),
        (NAS, "sensor", "nas_libre", "Espace libre", free and round(free / GB), {"unit": "GB", "device_class": "data_size", "state_class": "measurement"}),
        (NAS, "sensor", "nas_total", "Taille du disque", total and round(total / GB), {"unit": "GB", "device_class": "data_size", **diagnostic}),
        (NAS, "sensor", "nas_utilise", "Espace utilisé", total and _share(total - free, total), {"unit": "%", "icon": "mdi:harddisk", "state_class": "measurement"}),
        (NAS, "binary_sensor", "nas_disque", "Santé du disque", healthy, {"device_class": "problem"}),
        (NAS, "sensor", "nas_temperature", "Température du disque", number("smart_194"), {"unit": "°C", "device_class": "temperature", "state_class": "measurement", **live}),
        (NAS, "sensor", "nas_secteurs", "Secteurs réalloués", number("smart_5"), {"icon": "mdi:alert-octagon-outline", **diagnostic}),
        (NAS, "sensor", "nas_instables", "Secteurs instables", number("smart_197"), {"icon": "mdi:alert-octagon-outline", **diagnostic}),
        (NAS, "sensor", "nas_illisibles", "Secteurs illisibles", number("smart_198"), {"icon": "mdi:alert-octagon-outline", **diagnostic}),
        (NAS, "sensor", "nas_heures", "Heures de marche du disque", number("smart_9"), {"unit": "h", "device_class": "duration", **diagnostic}),
        (NAS, "sensor", "nas_demarrages", "Démarrages du disque", number("smart_4"), {"icon": "mdi:restart", **diagnostic}),
        (NAS, "sensor", "nas_modele", "Modèle du disque", nas.get("disk_model"), {"icon": "mdi:harddisk", **diagnostic}),
        (NAS, "sensor", "nas_depuis", "Démarré le", _time(nas.get("booted")), {"device_class": "timestamp", **live}),
        (NAS, "sensor", "nas_charge", "Charge", number("load"), {"icon": "mdi:gauge", "state_class": "measurement", **live}),
        (NAS, "sensor", "nas_memoire", "Mémoire utilisée", memory and _share(memory - number("mem_free"), memory), {"unit": "%", "icon": "mdi:memory", "state_class": "measurement", **live}),
        (NAS, "sensor", "nas_ventilateur", "Ventilateur", nas.get("fan"), {"icon": "mdi:fan", **live}),
        (NAS, "sensor", "nas_horloge", "Décalage de l'horloge", nas.get("drift_min"), {"unit": "min", "icon": "mdi:clock-alert-outline", **diagnostic, **live}),
    ]


class Publisher:
    def __init__(self, credentials):
        self.credentials, self.client, self.announced = credentials, None, False

    async def connect(self):
        found = await self.credentials()
        if not found or mqtt is None:
            return False
        # Alpine still ships version 1 of the library, which has no such argument.
        version = (mqtt.CallbackAPIVersion.VERSION2,) if hasattr(mqtt, "CallbackAPIVersion") else ()
        client = mqtt.Client(*version, client_id=PREFIX)
        if found.get("username"):
            client.username_pw_set(found["username"], found.get("password"))
        client.will_set(f"{PREFIX}/status", "offline", retain=True)

        def connected(c, *_):
            self.announced = False  # the broker may have lost everything
            c.publish(f"{PREFIX}/status", "online", retain=True)
        client.on_connect = connected
        client.connect_async(found["host"], int(found["port"]))
        client.loop_start()
        self.client = client
        return True

    async def publish(self, state, nas):
        if self.client is None and not await self.connect():
            return
        for _ in range(50):  # version 1 drops what is sent before the connection is up
            if self.client.is_connected():
                break
            await asyncio.sleep(0.1)
        else:
            raise ConnectionError("le serveur MQTT ne répond pas")
        announce, self.announced = not self.announced, True
        send = self.client.publish
        send(f"{PREFIX}/nas/status", "online" if state["nas"] else "offline", retain=True)
        for device, component, key, name, value, extra in entities(state, nas):
            topic = f"{PREFIX}/{key}/state"
            extra = dict(extra)
            attributes = extra.pop("attributes", None)
            if announce:
                topics = [f"{PREFIX}/status"] + ([f"{PREFIX}/nas/status"] if extra.pop("live", False) else [])
                object_id = key if key.startswith("nas") else f"{PREFIX}_{key}"
                config = {
                    "name": name, "unique_id": f"{PREFIX}_{key}", "default_entity_id": f"{component}.{object_id}", "state_topic": topic,
                    "availability": [{"topic": t} for t in topics], "availability_mode": "all", "device": device}
                if "unit" in extra:
                    extra["unit_of_measurement"] = extra.pop("unit")
                if attributes is not None:
                    extra["json_attributes_topic"] = f"{PREFIX}/{key}/attributes"
                send(f"homeassistant/{component}/{PREFIX}/{key}/config", json.dumps({**config, **extra}), retain=True)
            if component == "event":
                continue  # something that happens, not a state: see fire()
            if attributes is not None:
                send(f"{PREFIX}/{key}/attributes", json.dumps(attributes, ensure_ascii=False), retain=True)
            send(topic, "None" if value is None else str(value), retain=True)  # "None" is shown as unknown

    def fire(self, event):
        """Not retained: a restart must not announce old news again."""
        self.client.publish(f"{PREFIX}/agent_evenement/state", json.dumps(
            {"event_type": event["kind"], "titre": event["title"], "message": event["message"]}, ensure_ascii=False), qos=1)

    def close(self):
        if self.client:
            self.client.publish(f"{PREFIX}/status", "offline", retain=True).wait_for_publish(2)
            self.client.loop_stop()
