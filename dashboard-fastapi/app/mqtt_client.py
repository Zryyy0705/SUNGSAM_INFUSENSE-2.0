"""Klien MQTT: subscribe data/status/eskalasi/debug, publish cmd (non-retain). Reconnect otomatis dengan backoff."""
import logging
import paho.mqtt.client as mqtt
from . import config
from .state import store

log = logging.getLogger("infusense.mqtt")
P = config.TOPIC_PREFIX


def _on_connect(c, u, flags, rc, props=None):
    ok = (rc == 0) if isinstance(rc, int) else not rc.is_failure
    store.broker_connected = ok
    if ok:
        c.subscribe([(f"{P}/infus/bed/+/data", 0), (f"{P}/infus/bed/+/status", 0), (f"{P}/infus/eskalasi", 0),
                     (f"{P}/infus/bed/+/debug", 0)])
        log.info("MQTT terhubung")
    store._notify()


def _on_disconnect(c, u, flags, rc=None, props=None):
    store.broker_connected = False
    store._notify()


def _on_message(c, u, m):
    try:
        raw = m.payload.decode("utf-8", errors="replace")
        parts = m.topic.split("/")
        if m.topic == f"{P}/infus/eskalasi":
            store.on_eskalasi(raw, m.topic); return
        # {P}/infus/bed/{n}/{kind}
        if len(parts) >= 5 and parts[-3] == "bed":
            try:
                n = int(parts[-2])
            except ValueError:
                store._diag("Nomor bed bukan angka", m.topic); return
            if parts[-1] == "data":
                store.on_data(n, raw, m.topic)
            elif parts[-1] == "status":
                store.on_status(n, raw, m.topic)
            elif parts[-1] == "debug":
                store.on_debug(n, raw, m.topic)
    except Exception as e:  # satu pesan rusak tidak boleh menghentikan dashboard
        log.exception("error memproses pesan")
        store._diag(f"Exception: {e}", m.topic)


def start():
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=config.MQTT_CLIENT_ID, clean_session=True)
    c.on_connect, c.on_disconnect, c.on_message = _on_connect, _on_disconnect, _on_message
    c.reconnect_delay_set(min_delay=1, max_delay=30)
    store.publish = lambda topic, payload: c.publish(topic, payload, qos=0, retain=False)
    c.connect_async(config.MQTT_BROKER, config.MQTT_PORT, keepalive=30)
    c.loop_start()
    return c
