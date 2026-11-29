"""
Penugasan Individu - Dashboard Node-RED untuk Kontrol Relay dan Monitoring Suhu
NIM: 2410010149

Fungsi:
  1. Mengirim data suhu (DHT22 / simulasi) setiap 3 detik
  2. Menerima perintah relay "ON"/"OFF"  -> mengendalikan GPIO 26
  3. Menerima nilai PWM 0-255            -> mengatur kecerahan LED di GPIO 2
  4. Mengirim feedback status relay dan PWM ke broker

Mode perangkat:
  - Raspberry Pi : pakai RPi.GPIO (GPIO sungguhan) bila tersedia
  - Windows/PC   : otomatis mode SIMULASI (GPIO hanya dicetak di terminal)

Kompatibel dengan paho-mqtt 1.x dan 2.x.   Instalasi: pip install paho-mqtt
"""

import random
import threading
import time

import paho.mqtt.client as mqtt

# ================= KONFIGURASI =================
NIM = "2410010149"

MQTT_BROKER = "localhost"
MQTT_PORT = 1883
MQTT_CLIENT_ID = f"PythonDevice-{NIM}"

TOPIC_SUHU = f"iot/{NIM}/sensor/suhu"
TOPIC_RELAY = f"iot/{NIM}/aktuator/relay"
TOPIC_PWM = f"iot/{NIM}/aktuator/pwm"
TOPIC_STATUS_RELAY = f"iot/{NIM}/status/relay"   # feedback
TOPIC_STATUS_PWM = f"iot/{NIM}/status/pwm"       # feedback

INTERVAL_PUBLISH = 3        # detik (sesuai instruksi tugas)

PIN_RELAY = 26              # GPIO 26 -> relay
PIN_PWM = 2                 # GPIO 2  -> LED (PWM)
PWM_FREQ = 1000             # Hz

# Ubah ke True hanya jika memakai DHT22 asli di Raspberry Pi
# (pip install adafruit-circuitpython-dht)
USE_REAL_DHT = False
DHT_PIN_NAME = "D4"         # GPIO4

# ================= GPIO (otomatis simulasi jika tidak ada) =================
try:
    import RPi.GPIO as GPIO  # hanya ada di Raspberry Pi
    GPIO_ASLI = True
except (ImportError, RuntimeError):
    GPIO = None
    GPIO_ASLI = False

pwm_obj = None
relay_state = "OFF"
pwm_value = 0


def setup_gpio():
    global pwm_obj
    if GPIO_ASLI:
        GPIO.setmode(GPIO.BCM)
        GPIO.setup(PIN_RELAY, GPIO.OUT, initial=GPIO.LOW)
        GPIO.setup(PIN_PWM, GPIO.OUT)
        pwm_obj = GPIO.PWM(PIN_PWM, PWM_FREQ)
        pwm_obj.start(0)
        print("[GPIO] Mode: GPIO sungguhan (RPi.GPIO)")
    else:
        print("[GPIO] Mode: SIMULASI (GPIO hanya ditampilkan di terminal)")


def set_relay(state):
    """state: 'ON' atau 'OFF'."""
    global relay_state
    relay_state = state
    if GPIO_ASLI:
        GPIO.output(PIN_RELAY, GPIO.HIGH if state == "ON" else GPIO.LOW)
    print(f"[RELAY] GPIO {PIN_RELAY} -> {state}")


def set_pwm(value):
    """value: 0-255 -> duty cycle 0-100%."""
    global pwm_value
    pwm_value = value
    duty = round(value / 255 * 100, 1)
    if GPIO_ASLI and pwm_obj is not None:
        pwm_obj.ChangeDutyCycle(duty)
    print(f"[PWM] GPIO {PIN_PWM} -> nilai {value}/255 (duty {duty}%)")


def cleanup_gpio():
    if GPIO_ASLI:
        if pwm_obj is not None:
            pwm_obj.stop()
        GPIO.cleanup()


# ================= CALLBACK MQTT =================
def on_connect(client, userdata, flags, rc, properties=None):
    if rc == 0:
        print("[MQTT] Terhubung ke broker")
        client.subscribe([(TOPIC_RELAY, 0), (TOPIC_PWM, 0)])
        print(f"[MQTT] Subscribe: {TOPIC_RELAY}")
        print(f"[MQTT] Subscribe: {TOPIC_PWM}")
        # Kirim status awal agar dashboard sinkron
        client.publish(TOPIC_STATUS_RELAY, relay_state)
        client.publish(TOPIC_STATUS_PWM, str(pwm_value))
    else:
        print(f"[MQTT] Gagal terhubung, kode: {rc}")


def on_message(client, userdata, msg):
    payload = msg.payload.decode("utf-8", errors="ignore").strip()
    print(f"[MQTT] Pesan masuk [{msg.topic}]: {payload}")

    if msg.topic == TOPIC_RELAY:
        cmd = payload.upper()
        if cmd in ("ON", "1"):
            set_relay("ON")
        elif cmd in ("OFF", "0"):
            set_relay("OFF")
        else:
            print(f"[RELAY] Perintah tidak dikenal: {payload}")
            return
        client.publish(TOPIC_STATUS_RELAY, relay_state)

    elif msg.topic == TOPIC_PWM:
        try:
            value = int(float(payload))
        except ValueError:
            print(f"[PWM] Nilai tidak valid: {payload}")
            return
        value = max(0, min(255, value))  # batasi 0-255
        set_pwm(value)
        client.publish(TOPIC_STATUS_PWM, str(pwm_value))


def on_disconnect(client, userdata, *args, **kwargs):
    print("[MQTT] Terputus dari broker. Mencoba reconnect otomatis...")


# ================= SENSOR =================
_dht_device = None


def baca_suhu():
    """Mengembalikan suhu (float, °C) atau None jika gagal dibaca."""
    global _dht_device
    if USE_REAL_DHT:
        try:
            if _dht_device is None:
                import board
                import adafruit_dht
                _dht_device = adafruit_dht.DHT22(getattr(board, DHT_PIN_NAME))
            return round(float(_dht_device.temperature), 2)
        except Exception as e:
            print(f"[SENSOR] Gagal membaca DHT22: {e}")
            return None
    # Simulasi suhu sekitar 27 °C
    return round(27.0 + random.uniform(-1.5, 1.5), 2)


def publish_loop(client):
    while True:
        try:
            suhu = baca_suhu()
            if suhu is not None:
                client.publish(TOPIC_SUHU, str(suhu))
                print(f"[SENSOR] Publish suhu: {TOPIC_SUHU} -> {suhu} °C")
        except Exception as e:
            print(f"[SENSOR] Error pada publish_loop: {e}")
        time.sleep(INTERVAL_PUBLISH)


# ================= MAIN =================
def buat_client():
    if hasattr(mqtt, "CallbackAPIVersion"):  # paho-mqtt >= 2.0
        return mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=MQTT_CLIENT_ID,
            protocol=mqtt.MQTTv311,
        )
    return mqtt.Client(client_id=MQTT_CLIENT_ID, protocol=mqtt.MQTTv311)


def main():
    setup_gpio()

    client = buat_client()
    client.on_connect = on_connect
    client.on_message = on_message
    client.on_disconnect = on_disconnect
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    print(f"[MQTT] Menghubungkan ke {MQTT_BROKER}:{MQTT_PORT}...")
    try:
        client.connect(MQTT_BROKER, MQTT_PORT, keepalive=60)
    except Exception as e:
        print(f"[MQTT] Tidak bisa terhubung: {e}")
        print("       Pastikan Mosquitto sudah berjalan di port 1883.")
        cleanup_gpio()
        return

    client.loop_start()
    time.sleep(1)

    threading.Thread(target=publish_loop, args=(client,), daemon=True).start()

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n[MAIN] Menghentikan program...")
    finally:
        client.loop_stop()
        client.disconnect()
        cleanup_gpio()


if __name__ == "__main__":
    main()
