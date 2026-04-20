from flask import Flask, request, jsonify
from flask_cors import CORS
from kafka import KafkaProducer
import json
import os
import logging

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

# Kafka Setup
try:
    producer = KafkaProducer(
        bootstrap_servers=[os.environ.get('KAFKA_BROKER', 'kafka:9092')],
        value_serializer=lambda v: json.dumps(v).encode('utf-8')
    )
    logger.info("Housekeeping connected to Kafka")
except Exception as e:
    logger.error(f"Kafka connection failed: {e}")
    producer = None

# In-memory room storage
room_statuses = {}

@app.route('/health')
def health():
    return jsonify({"status": "housekeeping service is running"}), 200

@app.route('/housekeeping/update', methods=['POST'])
def update_room_status():
    data = request.get_json()

    if not data or 'room_id' not in data or 'status' not in data:
        return jsonify({"error": "room_id and status are required"}), 400

    room_id = data['room_id']
    status = data['status']
    staff_id = data.get('staff_id', 'unknown')

    valid_statuses = ['CLEANING', 'CLEAN', 'MAINTENANCE', 'DIRTY']
    if status not in valid_statuses:
        return jsonify({"error": f"Status must be one of {valid_statuses}"}), 400

    room_statuses[room_id] = status
    logger.info(f"Room {room_id} updated to {status} by {staff_id}")

    if producer:
        event = {
            "room_id": room_id,
            "status": status,
            "staff_id": staff_id,
            "source": "housekeeping"
        }
        producer.send('room-status-events', value=event)
        producer.flush()
        logger.info(f"Kafka event sent for room {room_id}: {status}")

    return jsonify({
        "message": "Room status updated",
        "room_id": room_id,
        "new_status": status
    }), 200

@app.route('/housekeeping/queue')
def get_queue():
    dirty_rooms = [
        {"room_id": room_id, "status": status}
        for room_id, status in room_statuses.items()
        if status == "DIRTY"
    ]
    return jsonify({"queue": dirty_rooms, "count": len(dirty_rooms)}), 200
# Extra route for nginx compatibility
@app.route('/queue', methods=['GET'])
def get_queue_shortcut():
    return get_queue()

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5002, debug=True)