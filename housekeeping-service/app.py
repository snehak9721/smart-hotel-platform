from flask import Flask, request, jsonify
from flask_cors import CORS
from kafka import KafkaProducer, KafkaConsumer
import json
import os
import logging
import threading

app = Flask(__name__)
CORS(app, resources={r"/*": {"origins": "*"}})

@app.after_request
def after_request(response):
    response.headers.add('Access-Control-Allow-Origin', '*')
    response.headers.add('Access-Control-Allow-Headers', 'Content-Type, Authorization')
    response.headers.add('Access-Control-Allow-Methods', 'GET, POST, PUT, DELETE, OPTIONS')
    return response

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Shared state
room_statuses = {}
room_statuses_lock = threading.Lock()

# Kafka producer
try:
    producer = KafkaProducer(
        bootstrap_servers=[os.environ.get('KAFKA_BROKER', 'kafka:9092')],
        value_serializer=lambda v: json.dumps(v).encode('utf-8')
    )
    logger.info("Housekeeping connected to Kafka")
except Exception as e:
    logger.error(f"Kafka producer connection failed: {e}")
    producer = None


def start_kafka_consumer():
    global room_statuses
    logger.info("Housekeeping Kafka consumer starting...")
    try:
        consumer = KafkaConsumer(
            'room-status-events',
            bootstrap_servers=[os.environ.get('KAFKA_BROKER', 'kafka:9092')],
            value_deserializer=lambda v: json.loads(v.decode('utf-8')),
            auto_offset_reset='latest',
            group_id='housekeeping-group',
        )
        logger.info("Housekeeping Kafka consumer listening...")
        for message in consumer:
            event = message.value
            room_id = str(event.get('room_id', ''))
            status  = event.get('status', '')
            if room_id and status == 'DIRTY':
                with room_statuses_lock:
                    room_statuses[room_id] = 'DIRTY'
                logger.info(f"Room {room_id} marked DIRTY via Kafka")
    except Exception as e:
        logger.error(f"Housekeeping Kafka consumer error: {e}")


_consumer_thread: threading.Thread | None = None

def _start_consumer_if_needed() -> None:
    global _consumer_thread
    if _consumer_thread is not None and _consumer_thread.is_alive():
        return
    _consumer_thread = threading.Thread(
        target=start_kafka_consumer,
        name='housekeeping-kafka-consumer',
    )
    _consumer_thread.start()

_start_consumer_if_needed()


@app.route('/health')
def health():
    return jsonify({"status": "housekeeping service is running"}), 200


@app.route('/housekeeping/update', methods=['POST'])
def update_room_status():
    global room_statuses
    data = request.get_json()

    if not data or 'room_id' not in data or 'status' not in data:
        return jsonify({"error": "room_id and status are required"}), 400

    room_id  = str(data['room_id'])
    status   = data['status']
    staff_id = data.get('staff_id', 'unknown')

    valid_statuses = ['CLEANING', 'CLEAN', 'MAINTENANCE', 'DIRTY', 'AVAILABLE']
    if status not in valid_statuses:
        return jsonify({"error": f"Status must be one of {valid_statuses}"}), 400

    with room_statuses_lock:
        room_statuses[room_id] = status

    logger.info(f"Room {room_id} updated to {status} by {staff_id}")

    if producer:
        # CLEAN and AVAILABLE both signal the reservation service to free the room.
        kafka_status = 'AVAILABLE' if status in ('CLEAN', 'AVAILABLE') else status
        producer.send('room-status-events', value={
            "room_id": room_id,
            "status": kafka_status,
            "staff_id": staff_id,
            "source": "housekeeping",
        })
        producer.flush()

    return jsonify({"message": "Room status updated", "room_id": room_id, "new_status": status}), 200


@app.route('/housekeeping/queue')
def get_queue():
    global room_statuses
    with room_statuses_lock:
        dirty = [
            {"room_id": rid, "status": s}
            for rid, s in room_statuses.items()
            if s == 'DIRTY'
        ]
    return jsonify({"queue": dirty, "count": len(dirty)}), 200


@app.route('/queue', methods=['GET'])
def get_queue_shortcut():
    return get_queue()


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5002, debug=True)
